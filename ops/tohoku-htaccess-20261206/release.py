"""Tohoku-only: place the reviewed server rules /tohoku/.htaccess on tohoku.rss7.net (Lolipop), with backup and rollback.

The rules come from oosaka0123-sudo/tohoku-surfer-ks main (scripts/build_site.py, T20 #32, PR #36): HTTP -> HTTPS 301 and
`ErrorDocument 404 /404.html`. They must match the pinned SHA-256 below byte for byte; any other content stops the run.
Nothing outside /tohoku is touched and only tohoku.rss7.net URLs are checked.

    python3 -E release.py test
    python3 -E release.py preflight --site DIR [--log FILE]   read-only: server state, current HTTP behaviour
    python3 -E release.py publish   --site DIR [--log FILE]   backup -> staged upload -> verify -> rollback on failure

Preconditions for publish: /404.html is already live over HTTPS (delivered by tohoku-cms-daily publish/full), and the
server has no .htaccess yet or exactly this one. A different existing .htaccess is never overwritten.
Backup: publish only proceeds when the server has no .htaccess (checked and logged with its SHA-256 if present), so the
state to restore is "no file". Rollback = delete the new file and check the site again; the log records both states.
"""
import argparse
import ftplib
import hashlib
import io
import json
import os
import pathlib
import ssl
import sys
import urllib.error
import urllib.request
import uuid

HOST = "ftp.lolipop.jp"
ROOT = "/tohoku"
ORIGIN = "https://tohoku.rss7.net"
NAME = ".htaccess"
EXPECTED_SHA256 = "6eae98bd6cd03eee14e53b3e35caa69e27a6f253412ed654feeb8ae85bd51ab0"
PAGES = ("/", "/spots/", "/spots/taneichi/", "/404.html", "/sitemap.xml")


class Stop(Exception):
    pass


def require(ok, why):
    if not ok:
        raise Stop(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url):
    """(status, location, body) without following redirects. Only tohoku.rss7.net."""
    require(url.split("/")[2] == "tohoku.rss7.net", "blocked URL " + url)
    sep = "&" if "?" in url else "?"
    request = urllib.request.Request(url + sep + "ts-ht=" + uuid.uuid4().hex, headers={
        "User-Agent": "TohokuHtaccessRelease/1.0", "Cache-Control": "no-cache", "Accept-Encoding": "identity"})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=20) as response:
            return response.status, response.headers.get("Location", ""), response.read(300000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Location", ""), exc.read(300000)


def strip_probe(location):
    return location.split("?ts-ht=")[0].split("&ts-ht=")[0]


def observe(get=fetch):
    """Current public behaviour (used before and after)."""
    missing = f"/no-such-page-ts-{uuid.uuid4().hex[:8]}/"
    out = {}
    for path in PAGES:
        status, _, _ = get(ORIGIN + path)
        out["https " + path] = status
    status, _, body = get(ORIGIN + missing)
    out["https missing"] = status
    out["missing shows 404 page"] = "ページが見つかりません".encode() in body
    status, location, _ = get("http://tohoku.rss7.net/spots/taneichi/?q=1")
    out["http redirect"] = [status, strip_probe(location)]
    return out


def verify_after(state):
    for path in PAGES:
        require(state["https " + path] == 200, f"HTTPS {state['https ' + path]} for {path} after the change")
    require(state["https missing"] == 404 and state["missing shows 404 page"], "missing URL does not return the 404 page")
    require(state["http redirect"] == [301, "https://tohoku.rss7.net/spots/taneichi/?q=1"],
            "HTTP is not redirected to the same HTTPS URL: " + str(state["http redirect"]))


class Server:
    def __init__(self, ftp):
        self.ftp = ftp

    @classmethod
    def connect(cls):
        require(os.environ.get("CONFIRM_TOHOKU") == "tohoku.rss7.net", "missing exact target confirmation")
        user, password = os.environ.get("TOHOKU_FTP_USER"), os.environ.get("TOHOKU_FTP_PASSWORD")
        require(bool(user and password), "FTPS credentials are not configured")
        ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30)
        try:
            ftp.connect(HOST, 21)
            ftp.login(user, password)
            ftp.prot_p()
            ftp.cwd(ROOT)
            require(ftp.pwd().rstrip("/") == ROOT, "wrong FTPS directory")
        except Exception:
            ftp.close()
            raise
        return cls(ftp)

    def close(self):
        try:
            self.ftp.quit()
        except Exception:
            self.ftp.close()

    def read(self, name):
        require(name.startswith(NAME) and "/" not in name, "blocked FTPS name")
        buffer = io.BytesIO()
        try:
            self.ftp.retrbinary("RETR " + name, buffer.write)
        except ftplib.error_perm as exc:
            if str(exc).startswith("550"):
                return None
            raise
        return buffer.getvalue()

    def write(self, name, data):
        require(name.startswith(NAME) and "/" not in name, "blocked FTPS name")
        stage = f"{NAME}.ts-stage-{uuid.uuid4().hex}"
        try:
            self.ftp.storbinary("STOR " + stage, io.BytesIO(data))
            require(self.read(stage) == data, "FTPS staging bytes differ")
            self.ftp.rename(stage, name)
        finally:
            try:
                self.ftp.delete(stage)
            except ftplib.error_perm:
                pass
        require(self.read(name) == data, "FTPS read-back differs for " + name)

    def delete(self, name):
        require(name.startswith(NAME) and "/" not in name, "blocked FTPS name")
        self.ftp.delete(name)


def load_candidate(site):
    data = (pathlib.Path(site) / NAME).read_bytes()
    require(sha(data) == EXPECTED_SHA256, "built .htaccess differs from the reviewed rules; stop")
    return data


def run(mode, candidate, server, get=fetch, say=print):
    current = server.read(NAME)
    log = {"mode": mode, "candidate_sha256": sha(candidate),
           "server_had_htaccess": current is not None, "server_sha256": sha(current) if current is not None else None}
    log["before"] = before = observe(get)
    say("BEFORE: " + json.dumps(before, ensure_ascii=False))
    if current == candidate:
        verify_after(before)
        log["result"] = "already in place and verified"
        return log
    require(current is None, "an unknown .htaccess already exists on the server; it is never overwritten (sha256 "
            + (log["server_sha256"] or "") + ")")
    require(before["https /404.html"] == 200, "deliver /404.html first (tohoku-cms-daily publish/full)")
    if mode == "preflight":
        log["result"] = "preflight only: would upload " + NAME
        return log
    log["backup"] = "none needed (no previous file on the server)"
    try:
        server.write(NAME, candidate)
        log["after"] = after = observe(get)
        say("AFTER: " + json.dumps(after, ensure_ascii=False))
        verify_after(after)
        log["result"] = "published and verified (HTTP->HTTPS 301, missing URL 404, pages 200)"
        return log
    except Exception as exc:
        try:
            if server.read(NAME) is not None:
                server.delete(NAME)
            restored = server.read(NAME) is None
            log["rollback"] = "removed the new file" if restored else "INCOMPLETE"
            log["after_rollback"] = observe(get)
        except Exception as rollback_error:
            log["rollback"] = "INCOMPLETE: " + type(rollback_error).__name__
        log["result"] = "failed: " + str(exc)
        say("ROLLBACK: " + log["rollback"])
        raise Stop(str(exc) if isinstance(exc, Stop) else type(exc).__name__) from exc


def test():
    good = (b"# Tohoku Surfer KS (tohoku.rss7.net = Lolipop /tohoku). Generated by scripts/build_site.py.\n"
            b"RewriteEngine On\nRewriteCond %{HTTPS} !=on\nRewriteRule ^ https://tohoku.rss7.net%{REQUEST_URI} [L,R=301]\n"
            b"ErrorDocument 404 /404.html\n")
    assert sha(good) == EXPECTED_SHA256

    class FakeServer:
        def __init__(self, files):
            self.files, self.ops = dict(files), []

        def read(self, name):
            return self.files.get(name)

        def write(self, name, data):
            self.ops.append("write " + name)
            self.files[name] = data

        def delete(self, name):
            self.ops.append("delete " + name)
            del self.files[name]

    def web(server, works=True, has_404=True):
        def get(url):
            path = "/" + url.split("/", 3)[3].split("?")[0]
            rules = server.files.get(NAME) == good and works
            if url.startswith("http://"):
                return (301, url.replace("http://", "https://"), b"") if rules else (200, "", b"page")
            if path == "/404.html":
                return (200, "", "ページが見つかりません".encode()) if has_404 else (500, "", b"")
            if path.startswith("/no-such-page"):
                return (404, "", "ページが見つかりません".encode()) if rules else (500, "", b"")
            return 200, "", b"page"
        return get

    quiet = lambda *_: None
    # Preflight never writes.
    s = FakeServer({})
    assert run("preflight", good, s, web(s), say=quiet)["result"].startswith("preflight") and s.ops == []
    # Publish: upload, verified.
    s = FakeServer({})
    log = run("publish", good, s, web(s), say=quiet)
    assert log["result"].startswith("published") and s.files == {NAME: good}, log
    # Already in place: no write.
    s = FakeServer({NAME: good})
    assert run("publish", good, s, web(s), say=quiet)["result"].startswith("already") and s.ops == []
    # Unknown existing file: never overwritten.
    s = FakeServer({NAME: b"Options -Indexes\n"})
    try:
        run("publish", good, s, web(s), say=quiet)
        raise AssertionError("unknown .htaccess must stop")
    except Stop:
        assert s.ops == [] and s.files == {NAME: b"Options -Indexes\n"}
    # 404 page not delivered yet: stop before writing.
    s = FakeServer({})
    try:
        run("publish", good, s, web(s, has_404=False), say=quiet)
        raise AssertionError("missing 404.html must stop")
    except Stop:
        assert s.ops == []
    # Server ignores the rules (e.g. a 500 or no redirect): rolled back, server as before.
    s = FakeServer({})
    try:
        run("publish", good, s, web(s, works=False), say=quiet)
        raise AssertionError("failed verification must raise")
    except Stop:
        assert s.files == {} and s.ops == ["write .htaccess", "delete .htaccess"], s.ops
    # Candidate check.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        (pathlib.Path(tmp) / NAME).write_bytes(good)
        assert load_candidate(tmp) == good
        (pathlib.Path(tmp) / NAME).write_bytes(good + b"Options +Indexes\n")
        try:
            load_candidate(tmp)
            raise AssertionError("changed rules must stop")
        except Stop:
            pass
    print("PASS: Tohoku .htaccess release: preflight read-only, publish verified (301/404/200), idempotent, "
          "unknown existing file never overwritten, needs 404.html first, rollback on failed verification, pinned rules")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("test", "preflight", "publish"))
    parser.add_argument("--site")
    parser.add_argument("--log")
    args = parser.parse_args()
    if args.mode == "test":
        test()
        return 0
    log = {"mode": args.mode}
    status = 0
    server = None
    try:
        candidate = load_candidate(args.site)
        server = Server.connect()
        log = run(args.mode, candidate, server)
        print("RESULT: " + log["result"])
    except Exception as exc:
        log.setdefault("result", "failed: " + (str(exc) if isinstance(exc, Stop) else type(exc).__name__))
        print("STOP: " + log["result"], file=sys.stderr)
        status = 1
    finally:
        if server:
            server.close()
        if args.log:
            pathlib.Path(args.log).write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return status


if __name__ == "__main__":
    sys.exit(main())
