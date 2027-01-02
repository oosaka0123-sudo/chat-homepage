"""Tohoku-only delivery of the daily CMS article (tohoku.rss7.net, Lolipop /tohoku).

The site is built from oosaka0123-sudo/tohoku-surfer-ks main (scripts/build_site.py) into a folder; this
script compares it with the files on FTPS and uploads only what changed. Other regional sites are never
touched: the FTPS root is fixed to /tohoku and every URL checked is on tohoku.rss7.net.

    python3 -E deploy.py test
    python3 -E deploy.py preflight --site DIR [--scope auto|full|forecast|contact-static|profile-static] [--log FILE]
    python3 -E deploy.py publish   --site DIR [--scope auto|full|forecast|contact-static|profile-static] [--log FILE]
    python3 -E deploy.py selftest  [--log FILE]
    python3 -E deploy.py digest    --site DIR [--manifest FILE]   # prints the build digest (publish --expect-digest)

Pinning (no change between review and delivery): preflight and publish take --source-sha (the 40-hex Tohoku
commit the build was made from, checked by the workflow) and record it with the build digest in the log.
The build digest is the SHA-256 of a sha256sum-style manifest of every delivered file (sorted, dotfiles
excluded as below). publish --expect-digest HEX refuses to upload anything unless the build is byte for byte
the one reviewed by preflight; the workflow requires it, with the source SHA, for every manual publish.

selftest (manual): proves the real FTPS/HTTPS path without touching any site file. It uploads a new file
          ts-deploy-selftest-<random>.txt (staged name, read-back, rename), checks it over HTTPS, replaces it
          with a second version, restores the first (the rollback path) and checks HTTPS again, then deletes it
          and checks that it is gone.

scope auto (the scheduled run): only index.html, sitemap.xml and articles/** may change, at most 20 files.
          Anything else differing (styles, spot pages, robots.txt ...) stops the run: use a manual full run.
scope forecast (the hourly wave-forecast refresh, tohoku-forecast-refresh.yml): uploads only the files the
          forecast owns, spots/<id>/index.html and data/forecast/<name>.json, at most 40. Other differing files
          (an article not yet delivered by the CMS run, a design change awaiting a manual full run) are skipped
          and listed in the log, so the two scheduled jobs never block each other.
          In scope auto the forecast-owned files are skipped the same way (the CMS build has no forecasts).
scope contact-static (manual only): repairs the five information/contact static files without touching the forecast or article jobs.
scope profile-static (manual only): updates only the existing profile/index.html, with a pinned live baseline.
scope full (manual run by the owner): any built file may change, robots.txt still never changes here.
Dotfiles in the build (.htaccess and other server rules) are skipped: they are delivered by hand only.
Nothing is ever deleted on the server except a file this run created and then rolled back.
Every upload is staged under a temporary name, read back, renamed, then checked over HTTPS byte for byte.
On any failure the previous bytes are restored (new files removed) and the run fails.
"""
import argparse
import datetime as dt
import ftplib
import hashlib
import io
import json
import os
import pathlib
import re
import ssl
import sys
import urllib.error
import urllib.request
import uuid

ORIGIN = "https://tohoku.rss7.net"
HOST = "ftp.lolipop.jp"
ROOT = "/tohoku"
PATH_RE = re.compile(r"(?:[a-z0-9][a-z0-9._-]*/)*[a-z0-9][a-z0-9._-]*")
TYPES = {"html": {"text/html"}, "css": {"text/css"}, "js": {"application/javascript", "text/javascript"},
         "xml": {"application/xml", "text/xml"}, "txt": {"text/plain"}, "json": {"application/json", "application/manifest+json"},
         "webp": {"image/webp"}, "png": {"image/png"}, "svg": {"image/svg+xml"}}
MAX_FILE = 2_000_000
MAX_FILES = 5000  # safety rail; a hash manifest replaces full read-back before ~1,000 files (see docs)
AUTO_LIMIT = 20
FORECAST_LIMIT = 40
FORECAST_RE = re.compile(r"spots/[a-z0-9]+(?:-[a-z0-9]+)*/index\.html|data/forecast/[a-z0-9]+(?:-[a-z0-9]+)*\.json")
NEVER = {"robots.txt"}
PROFILE_STATIC = "profile/index.html"
CONTACT_STATIC = ("ts-contact.js", "about/index.html", "privacy/index.html", "contact/thanks.html", "contact/index.html")


class Stop(Exception):
    pass


def require(ok, why):
    if not ok:
        raise Stop(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_site(folder):
    folder = pathlib.Path(folder)
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise Stop("symlink in build output: " + path.name)
        if not path.is_file():
            continue
        rel = path.relative_to(folder).as_posix()
        if any(part.startswith(".") for part in rel.split("/")):
            continue  # server rules such as .htaccess are never delivered by this workflow
        require(PATH_RE.fullmatch(rel) and ".." not in rel, "unexpected path in build output: " + rel)
        require(rel.rsplit(".", 1)[-1] in TYPES, "unexpected file type in build output: " + rel)
        data = path.read_bytes()
        require(0 < len(data) <= MAX_FILE, "empty or oversized file: " + rel)
        files[rel] = data
    require(0 < len(files) <= MAX_FILES, "build output is empty or too large")
    for must in ("index.html", "robots.txt", "sitemap.xml"):
        require(must in files, "build output lacks " + must)
    require(b"tohoku.rss7.net" in files["sitemap.xml"], "sitemap is not the Tohoku sitemap")
    return files


def site_manifest(files):
    """sha256sum-style lines 'sha256  path', sorted by path, of the files this script would deliver."""
    return "".join(f"{sha(files[rel])}  {rel}\n" for rel in sorted(files))


def site_digest(files):
    """SHA-256 of site_manifest(files): one value that names the exact build."""
    return sha(site_manifest(files).encode())


SHA_RE = re.compile(r"[0-9a-f]{40}")
DIGEST_RE = re.compile(r"[0-9a-f]{64}")


def check_pin(files, expect_digest):
    """Stop unless the build is the reviewed one. Returns the digest."""
    digest = site_digest(files)
    if expect_digest is not None:
        require(DIGEST_RE.fullmatch(expect_digest or ""), "--expect-digest must be 64 lower-case hex characters")
        require(digest == expect_digest, f"build digest {digest} differs from the reviewed {expect_digest}; run preflight again")
    return digest


def in_auto_scope(rel):
    return rel in ("index.html", "sitemap.xml") or rel.startswith("articles/")


def plan(files, remote, scope):
    """remote: {rel: bytes or None}. Returns the list of paths to upload, or raises Stop."""
    changed = [rel for rel in files if remote.get(rel) != files[rel]]
    for rel in changed:
        require(rel not in NEVER, rel + " differs from production; it is never changed by this workflow")
    if scope == "auto":
        changed = [rel for rel in changed if not FORECAST_RE.fullmatch(rel)]  # delivered by the forecast refresh
        outside = [rel for rel in changed if not in_auto_scope(rel)]
        require(not outside, "changes outside the daily scope need a manual full run: " + ", ".join(outside[:10]))
        require(len(changed) <= AUTO_LIMIT, f"{len(changed)} files changed; the daily limit is {AUTO_LIMIT}")
    if scope == "profile-static":
        require(PROFILE_STATIC in files, "profile-static build lacks profile/index.html")
        require(remote.get(PROFILE_STATIC) is not None, "existing production profile is missing")
        return [PROFILE_STATIC] if PROFILE_STATIC in changed else []
    if scope == "contact-static":
        require(set(CONTACT_STATIC).issubset(files), "contact-static build lacks required files")
        return [rel for rel in CONTACT_STATIC if rel in changed]  # JS and completion page before form
    if scope == "forecast":
        changed = [rel for rel in changed if FORECAST_RE.fullmatch(rel)]  # everything else belongs to other runs
        require(len(changed) <= FORECAST_LIMIT, f"{len(changed)} files changed; the forecast limit is {FORECAST_LIMIT}")
    # New article files first, the pages that link to them last.
    order = lambda rel: (rel in ("index.html", "sitemap.xml", "articles/index.html"), rel)
    return sorted(changed, key=order)


def url_of(rel):
    if rel == "index.html":
        return ORIGIN + "/"
    if rel.endswith("/index.html"):
        return ORIGIN + "/" + rel[: -len("index.html")]
    return ORIGIN + "/" + rel


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def https_get(rel):
    url = url_of(rel)
    request = urllib.request.Request(url + "?ts-cms=" + uuid.uuid4().hex, headers={
        "User-Agent": "TohokuCmsDelivery/1.0", "Cache-Control": "no-cache", "Accept-Encoding": "identity"})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=20) as response:
            return response.status, response.headers.get_content_type(), response.read(MAX_FILE + 1)
    except urllib.error.HTTPError as exc:
        return exc.code, "", b""


def check_public(rel, data, get=https_get):
    status, mime, body = get(rel)
    require(status == 200, f"HTTPS {status} for {url_of(rel)}")
    require(mime in TYPES[rel.rsplit('.', 1)[-1]], f"unexpected MIME {mime} for {url_of(rel)}")
    require(body == data, "HTTPS bytes differ for " + url_of(rel))


class Server:
    """Thin FTPS wrapper limited to the /tohoku tree."""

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

    def read(self, rel):
        require(PATH_RE.fullmatch(rel), "blocked FTPS path")
        buffer = io.BytesIO()
        try:
            self.ftp.retrbinary("RETR " + rel, buffer.write)
        except ftplib.error_perm as exc:
            if str(exc).startswith("550"):
                return None
            raise
        return buffer.getvalue()

    def ensure_dirs(self, rel):
        parts = rel.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            folder = "/".join(parts[:i])
            try:
                self.ftp.mkd(folder)
            except ftplib.error_perm as exc:
                if not str(exc).startswith("550") and not str(exc).startswith("521"):
                    raise

    def write(self, rel, data):
        require(PATH_RE.fullmatch(rel), "blocked FTPS path")
        self.ensure_dirs(rel)
        stage = f"{rel}.ts-stage-{uuid.uuid4().hex}"
        try:
            self.ftp.storbinary("STOR " + stage, io.BytesIO(data))
            require(self.read(stage) == data, "FTPS staging bytes differ for " + rel)
            self.ftp.rename(stage, rel)
        finally:
            try:
                self.ftp.delete(stage)
            except ftplib.error_perm:
                pass
        require(self.read(rel) == data, "FTPS read-back differs for " + rel)

    def delete(self, rel):
        require(PATH_RE.fullmatch(rel), "blocked FTPS path")
        self.ftp.delete(rel)


def deliver(files, server, mode, scope, get=https_get, say=print, expect_digest=None, profile_baseline=None):
    """Returns a log dict. Raises Stop (after rollback) on failure. Nothing is read or written on the server
    when expect_digest is given and the build differs from it."""
    digest = check_pin(files, expect_digest)
    remote = {rel: server.read(rel) for rel in files}
    todo = plan(files, remote, scope)
    entry = {"mode": mode, "scope": scope, "site_digest": digest, "changed": [
        {"path": rel, "new": remote[rel] is None, "sha256": sha(files[rel])} for rel in todo]}
    skipped = sorted(rel for rel in files if remote.get(rel) != files[rel] and rel not in todo)
    if scope == "profile-static":
        # Refuse to create or overwrite a profile whose reviewed live bytes changed.
        baseline = sha(remote[PROFILE_STATIC])
        entry["profile_baseline"] = baseline
        check_public(PROFILE_STATIC, remote[PROFILE_STATIC], get)
        if mode == "publish":
            require(DIGEST_RE.fullmatch(profile_baseline or ""), "profile-static publish requires profile_baseline from preflight")
            require(baseline == profile_baseline, "production profile changed since preflight; run preflight again")
        say("Profile baseline SHA-256: " + baseline)
    if skipped:
        entry["skipped_other_job"] = skipped
    say(f"PREFLIGHT: {len(files)} built files, {len(todo)} to upload ({scope} scope).")
    if mode == "preflight" or not todo:
        entry["result"] = "up to date" if not todo else "preflight only"
        return entry
    done = []
    try:
        for rel in todo:
            require(server.read(rel) == remote[rel], "concurrent change on the server: " + rel)
            done.append(rel)
            server.write(rel, files[rel])
        for rel in todo:
            check_public(rel, files[rel], get)
        entry["result"] = "published and verified over HTTPS"
        say(f"PUBLISH OK: {len(todo)} files uploaded and verified byte for byte over HTTPS.")
        return entry
    except Exception as exc:
        failed = []
        for rel in reversed(done):
            try:
                if remote[rel] is None:
                    if server.read(rel) is not None:
                        server.delete(rel)
                else:
                    server.write(rel, remote[rel])
            except Exception:
                failed.append(rel)
        entry["result"] = "failed; rollback " + ("incomplete: " + ", ".join(failed) if failed else "verified on FTPS")
        say("ROLLBACK: " + entry["result"])
        raise Stop(str(exc) if isinstance(exc, Stop) else type(exc).__name__) from exc


def selftest(server, get=https_get, say=print, stamp=""):
    name = f"ts-deploy-selftest-{uuid.uuid4().hex[:12]}.txt"
    first = f"Tohoku CMS delivery self-test {stamp} (1)\n".encode()
    second = f"Tohoku CMS delivery self-test {stamp} (2)\n".encode()
    require(server.read(name) is None, "self-test name already exists")
    steps = []
    try:
        server.write(name, first)
        check_public(name, first, get)
        steps.append("upload+rename+HTTPS")
        server.write(name, second)
        check_public(name, second, get)
        steps.append("replace+HTTPS")
        server.write(name, first)
        check_public(name, first, get)
        steps.append("restore (rollback path)+HTTPS")
    finally:
        if server.read(name) is not None:
            server.delete(name)
    require(server.read(name) is None, "self-test file still on FTPS after delete")
    status, _, _ = get(name)
    require(status != 200, "self-test file still served over HTTPS after delete")
    steps.append(f"delete (HTTPS now {status})")
    say("SELFTEST OK: " + ", ".join(steps))
    return {"mode": "selftest", "result": "ok", "steps": steps}


def test():
    built = {"index.html": b"<html>home tohoku.rss7.net</html>", "robots.txt": b"User-agent: *\nAllow: /",
             "sitemap.xml": b"<urlset>https://tohoku.rss7.net/</urlset>", "styles.css": b"body{}",
             "spots/misawa/index.html": b"<html>spot</html>"}

    class FakeFTP:
        def __init__(self, files, fail_on=None):
            self.files, self.fail_on, self.ops = dict(files), fail_on, []

        def read(self, rel):
            return self.files.get(rel)

        def write(self, rel, data):
            if rel == self.fail_on and data != self.files.get(rel):
                raise ftplib.error_temp("451 simulated")
            self.ops.append("write " + rel)
            self.files[rel] = data

        def delete(self, rel):
            self.ops.append("delete " + rel)
            del self.files[rel]

    def http(ftp):
        def get(rel):
            data = ftp.files.get(rel)
            ext = rel.rsplit(".", 1)[-1]
            return (200, sorted(TYPES[ext])[0], data) if data is not None else (404, "", b"")
        return get

    quiet = lambda *_: None
    # Up to date: nothing written.
    ftp = FakeFTP(built)
    assert deliver(built, ftp, "publish", "auto", http(ftp), quiet)["result"] == "up to date" and ftp.ops == []
    # A new article: article files first, then the pages linking to it.
    new = dict(built, **{"articles/2026-12-07-a/index.html": b"<html>a</html>", "articles/index.html": b"<html>list</html>",
                         "articles/default-cover.webp": b"RIFF....WEBP", "index.html": b"<html>home2 tohoku.rss7.net</html>",
                         "sitemap.xml": b"<urlset>https://tohoku.rss7.net/ a</urlset>"})
    ftp = FakeFTP(built)
    log = deliver(new, ftp, "publish", "auto", http(ftp), quiet)
    assert log["result"].startswith("published"), log
    assert ftp.files == new
    assert [op.split()[1] for op in ftp.ops][-3:] == ["articles/index.html", "index.html", "sitemap.xml"], ftp.ops
    # Preflight never writes.
    ftp = FakeFTP(built)
    deliver(new, ftp, "preflight", "auto", http(ftp), quiet)
    assert ftp.ops == []
    # Outside the daily scope: refused in auto, allowed in full; robots.txt never.
    changed_css = dict(built, **{"styles.css": b"body{color:red}"})
    for scope, ok in (("auto", False), ("full", True)):
        ftp = FakeFTP(built)
        try:
            deliver(changed_css, ftp, "publish", scope, http(ftp), quiet)
            assert ok
        except Stop:
            assert not ok and ftp.ops == []
    ftp = FakeFTP(built)
    try:
        deliver(dict(built, **{"robots.txt": b"User-agent: *\nDisallow: /"}), ftp, "publish", "full", http(ftp), quiet)
        raise AssertionError("robots change must stop")
    except Stop:
        assert ftp.ops == []
    # A contact-only repair must never write forecast, article, home, or unrelated files.
    contact = dict(new, **{rel: ("new " + rel).encode() for rel in CONTACT_STATIC})
    contact["spots/misawa/index.html"] = b"unwanted spot"
    ftp = FakeFTP(built)
    log = deliver(contact, ftp, "preflight", "contact-static", http(ftp), quiet)
    assert [x["path"] for x in log["changed"]] == list(CONTACT_STATIC) and ftp.ops == []
    log = deliver(contact, ftp, "publish", "contact-static", http(ftp), quiet, expect_digest=site_digest(contact))
    assert [x.split()[1] for x in ftp.ops] == list(CONTACT_STATIC)
    assert ftp.files["spots/misawa/index.html"] == built["spots/misawa/index.html"] and ftp.files["index.html"] == built["index.html"]
    assert "index.html" in log["skipped_other_job"]
    assert all(rel not in ftp.files for rel in contact if rel.startswith("articles/"))
    try:
        plan(built, built, "contact-static")
        raise AssertionError("missing contact files must stop")
    except Stop:
        pass
    # Profile-only delivery must never write home, articles, CSS, forecast or assets.
    old = dict(built, **{PROFILE_STATIC: b"<html>old profile</html>", "profile/cafe.webp": b"old photo"})
    profile = dict(new, **{PROFILE_STATIC: b"<html>new profile</html>",
                           "profile/cafe.webp": b"new photo", "styles.css": b"body{color:red}",
                           "spots/misawa/index.html": b"unwanted forecast"})
    ftp = FakeFTP(old)
    pre = deliver(profile, ftp, "preflight", "profile-static", http(ftp), quiet)
    assert ftp.ops == [] and [x["path"] for x in pre["changed"]] == [PROFILE_STATIC]
    assert pre["profile_baseline"] == sha(old[PROFILE_STATIC])
    for bad in (None, "0" * 64, "bad"):
        try:
            deliver(profile, ftp, "publish", "profile-static", http(ftp), quiet, profile_baseline=bad)
            raise AssertionError("missing or stale profile baseline must stop")
        except Stop:
            assert ftp.ops == [] and ftp.files == old
    try:
        deliver(profile, ftp, "publish", "profile-static", lambda rel: (200, "text/html", b"stale"), quiet,
                profile_baseline=pre["profile_baseline"])
        raise AssertionError("profile HTTPS baseline mismatch must stop")
    except Stop:
        assert ftp.ops == [] and ftp.files == old
    log = deliver(profile, ftp, "publish", "profile-static", http(ftp), quiet,
                  expect_digest=site_digest(profile), profile_baseline=pre["profile_baseline"])
    assert ftp.ops == ["write " + PROFILE_STATIC]
    assert ftp.files == dict(old, **{PROFILE_STATIC: profile[PROFILE_STATIC]})
    assert {"index.html", "styles.css", "profile/cafe.webp", "spots/misawa/index.html"}.issubset(log["skipped_other_job"])
    for missing_build, missing_live in ((built, old), (profile, built)):
        ftp = FakeFTP(missing_live)
        try:
            deliver(missing_build, ftp, "preflight", "profile-static", http(ftp), quiet)
            raise AssertionError("missing profile must stop")
        except Stop:
            assert ftp.ops == []
    ftp = FakeFTP(old)
    def stale_after_write(rel):
        return (200, "text/html", b"stale") if ftp.ops else http(ftp)(rel)
    try:
        deliver(profile, ftp, "publish", "profile-static", stale_after_write, quiet,
                profile_baseline=pre["profile_baseline"])
        raise AssertionError("profile verify failure must restore old bytes")
    except Stop:
        assert ftp.files == old and ftp.ops == ["write " + PROFILE_STATIC] * 2
    # Daily limit.
    many = dict(built, **{f"articles/a{i}/index.html": b"x" for i in range(AUTO_LIMIT + 1)})
    ftp = FakeFTP(built)
    try:
        deliver(many, ftp, "publish", "auto", http(ftp), quiet)
        raise AssertionError("limit must stop")
    except Stop:
        assert ftp.ops == []
    # Forecast scope: only spot pages and data/forecast/*.json are uploaded; other differences are skipped.
    spots = dict(built, **{"spots/misawa/index.html": b"<html>spot with forecast</html>",
                           "data/forecast/misawa.json": b"{}", "data/forecast/snapshot.json": b"{}"})
    ftp = FakeFTP(built)
    assert deliver(spots, ftp, "publish", "forecast", http(ftp), quiet)["result"].startswith("published") and ftp.files == spots
    mixed = dict(new, **{"spots/misawa/index.html": b"<html>spot with forecast</html>", "styles.css": b"body{color:red}"})
    ftp = FakeFTP(built)
    log = deliver(mixed, ftp, "publish", "forecast", http(ftp), quiet)
    assert sorted(op.split()[1] for op in ftp.ops) == ["spots/misawa/index.html"], ftp.ops
    assert "articles/index.html" in log["skipped_other_job"] and "styles.css" in log["skipped_other_job"]
    for odd in ("spots/misawa/extra.html", "data/forecast/../x.json", "data/forecast/sub/x.json"):
        ftp = FakeFTP(built)
        log = deliver(dict(built, **{odd: b"x"}), ftp, "publish", "forecast", http(ftp), quiet)
        assert ftp.ops == [] and log["result"] == "up to date", odd
    many_spots = dict(built, **{f"spots/s{i}/index.html": b"x" for i in range(FORECAST_LIMIT + 1)})
    ftp = FakeFTP(built)
    try:
        deliver(many_spots, ftp, "publish", "forecast", http(ftp), quiet)
        raise AssertionError("forecast limit must stop")
    except Stop:
        assert ftp.ops == []
    # The CMS run (auto) leaves forecast-owned files alone instead of stopping.
    on_server = dict(built, **{"spots/misawa/index.html": b"<html>spot with forecast</html>", "data/forecast/misawa.json": b"{}"})
    ftp = FakeFTP(on_server)
    log = deliver(dict(new, **{"data/forecast/misawa.json": b"{}"}), ftp, "publish", "auto", http(ftp), quiet)
    assert ftp.files["spots/misawa/index.html"] == b"<html>spot with forecast</html>"
    assert log["skipped_other_job"] == ["spots/misawa/index.html"] and log["result"].startswith("published")
    # Upload failure: earlier uploads are rolled back, new files removed, old bytes restored.
    ftp = FakeFTP(built, fail_on="index.html")
    try:
        deliver(new, ftp, "publish", "auto", http(ftp), quiet)
        raise AssertionError("failure must raise")
    except Stop:
        assert ftp.files == built, sorted(ftp.files)
    # HTTPS mismatch after upload: rolled back too.
    ftp = FakeFTP(built)
    try:
        deliver(new, ftp, "publish", "auto", lambda rel: (200, "text/html", b"stale"), quiet)
        raise AssertionError("HTTPS mismatch must raise")
    except Stop:
        assert ftp.files == built
    # Build output checks.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        for rel, data in new.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(data)
        assert load_site(root) == new
        (root / ".htaccess").write_bytes(b"RewriteEngine On")
        assert load_site(root) == new, "dotfiles are skipped, never delivered"
        (root / "Bad Name.html").write_bytes(b"x")
        try:
            load_site(root)
            raise AssertionError("unexpected path must stop")
        except Stop:
            pass
    assert url_of("index.html") == ORIGIN + "/" and url_of("articles/x/index.html") == ORIGIN + "/articles/x/"
    # Self-test leaves the server exactly as it was, and fails closed when HTTPS does not follow.
    ftp = FakeFTP(built)
    log = selftest(ftp, http(ftp), quiet)
    assert log["result"] == "ok" and ftp.files == built and len(log["steps"]) == 4
    ftp = FakeFTP(built)
    try:
        selftest(ftp, lambda rel: (200, "text/plain", b"stale"), quiet)
        raise AssertionError("HTTPS mismatch must fail the self-test")
    except Stop:
        assert ftp.files == built
    # Pinning: the digest names the exact build; a different build is refused before the server is touched.
    digest = site_digest(built)
    assert re.fullmatch(r"[0-9a-f]{64}", digest) and site_digest(dict(reversed(list(built.items())))) == digest
    assert site_digest(dict(built, **{"index.html": b"<html>other tohoku.rss7.net</html>"})) != digest
    assert site_digest(dict(built, **{"extra.html": b"x"})) != digest
    class NoServer:
        def read(self, rel):
            raise AssertionError("the server must not be touched when the digest differs")
    for bad in ("0" * 64, "XYZ", ""):
        try:
            deliver(built, NoServer(), "publish", "full", say=quiet, expect_digest=bad)
            raise AssertionError("a different or malformed digest must stop the publish")
        except Stop:
            pass
    ftp = FakeFTP({"robots.txt": built["robots.txt"]})
    log = deliver(built, ftp, "publish", "full", http(ftp), quiet, expect_digest=digest)
    assert log["site_digest"] == digest and log["result"].startswith("published")
    print("PASS: Tohoku CMS delivery: build digest pin (reviewed build only, server untouched otherwise), up-to-date no-op, ordered upload, preflight read-only, daily scope and limit, forecast scope (own files only, others skipped both ways) and limit, "
          "profile-only scope with pinned live baseline, robots never changed, rollback on FTPS and HTTPS failure, build output checks (dotfiles skipped), self-test restores the server")


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("mode", choices=("test", "preflight", "publish", "selftest", "digest"))
    cli.add_argument("--site", type=pathlib.Path)
    cli.add_argument("--scope", choices=("auto", "full", "forecast", "contact-static", "profile-static"), default="auto")
    cli.add_argument("--log", type=pathlib.Path)
    cli.add_argument("--source-sha", help="Tohoku commit the build was made from (40 hex), recorded in the log")
    cli.add_argument("--expect-digest", help="publish/preflight: refuse unless the build digest equals this")
    cli.add_argument("--profile-baseline", help="profile-static publish: reviewed production profile SHA-256 from preflight")
    cli.add_argument("--manifest", type=pathlib.Path, help="digest: also write the manifest (sha256sum format) here")
    args = cli.parse_args()
    if args.scope == "profile-static" and args.mode == "selftest":
        cli.error("profile-static accepts preflight or publish only")
    if args.mode == "test":
        test()
        return
    if args.site is None and args.mode != "selftest":
        cli.error("--site is required")
    source = args.source_sha if args.source_sha is not None else os.environ.get("TOHOKU_SHA", "")
    if args.source_sha is not None and not SHA_RE.fullmatch(args.source_sha):
        cli.error("--source-sha must be a full 40-character lower-case commit id")
    if args.mode == "digest":
        files = load_site(args.site)
        if args.manifest:
            args.manifest.write_text(site_manifest(files), encoding="utf-8")
        print(site_digest(files))
        return
    entry = {"at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
             "tohoku_commit": source, "source_sha": source}
    code = 0
    server = None
    try:
        if args.mode == "selftest":
            server = Server.connect()
            entry.update(selftest(server, stamp=entry["at"]))
        else:
            files = load_site(args.site)
            entry["site_digest"] = check_pin(files, args.expect_digest)  # before any connection
            server = Server.connect()
            entry.update(deliver(files, server, args.mode, args.scope, expect_digest=args.expect_digest,
                                 profile_baseline=args.profile_baseline))
    except Exception as exc:
        # Keep raw FTPS exception text (which may echo server details) out of the log.
        entry["error"] = str(exc) if isinstance(exc, Stop) else type(exc).__name__
        print("Stopped:", entry["error"], flush=True)
        code = 1
    finally:
        if server is not None:
            server.close()
        if args.log:
            args.log.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sys.exit(code)


if __name__ == "__main__":
    main()
