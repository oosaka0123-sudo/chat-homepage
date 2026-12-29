"""Tohoku-only FTPS delivery for /tohoku/contact PHP backend (tohoku.rss7.net).

Uploads strictly the 5 allowlisted files (.htaccess, common.php, challenge.php, send.php, config.php)
into Lolipop /tohoku/contact with atomic staging, read-back verification, rollback on failure, and
live HTTPS endpoint checks. Never logs config.php contents or touches any other directory.
"""
import argparse
import ftplib
import hashlib
import io
import json
import os
import pathlib
import re
import ssl
import sys
import tempfile
import urllib.error
import urllib.request
import uuid

ORIGIN = "https://tohoku.rss7.net"
HOST = "ftp.lolipop.jp"
ROOT = "/tohoku/contact"
ALLOWED_FILES = (".htaccess", "common.php", "config.php", "challenge.php", "send.php")
MAX_FILE = 64_000
EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


class Stop(Exception):
    pass


def require(ok, why):
    if not ok:
        raise Stop(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build_config_php(to_email, from_email="info@rss7.net"):
    require(bool(EMAIL_RE.fullmatch(to_email or "")), "invalid TOHOKU_CONTACT_TO email")
    require(bool(EMAIL_RE.fullmatch(from_email or "")), "invalid from email")
    # Safe single-quoted PHP literal (emails validated above contain no backslash or single quote unless quoted; escape both).
    esc = lambda s: s.replace("\\", "\\\\").replace("'", "\\'")
    return (
        "<?php\n"
        "declare(strict_types=1);\n"
        "// Generated at deploy time from GitHub Secrets. Never commit.\n"
        "if (!defined('TS_CONTACT_ENTRY')) { http_response_code(404); exit; }\n"
        "return [\n"
        f"    'to' => '{esc(to_email)}',\n"
        f"    'from' => '{esc(from_email)}',\n"
        "];\n"
    ).encode("utf-8")


def load_bundle(src_dir, to_email, from_email="info@rss7.net"):
    src = pathlib.Path(src_dir)
    files = {}
    for name in (".htaccess", "common.php", "challenge.php", "send.php"):
        p = src / name
        require(p.is_file() and not p.is_symlink(), "missing source file: " + name)
        data = p.read_bytes()
        require(0 < len(data) <= MAX_FILE, "invalid file size: " + name)
        files[name] = data
    files["config.php"] = build_config_php(to_email, from_email)
    require(tuple(files.keys()) == (".htaccess", "common.php", "challenge.php", "send.php", "config.php"),
            "unexpected bundle file list")
    return {k: files[k] for k in ALLOWED_FILES}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def https_get(path):
    url = f"{ORIGIN}/contact/{path}?ts-chk={uuid.uuid4().hex}"
    req = urllib.request.Request(url, headers={
        "User-Agent": "TohokuContactDelivery/1.0",
        "Cache-Control": "no-cache",
        "Accept": "application/json",
    })
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=20) as res:
            return res.status, res.headers.get_content_type(), res.read(MAX_FILE)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get_content_type() if exc.headers else "", exc.read(4096)


def verify_public(get=https_get):
    # 1. challenge.php must return 200 JSON with success=true, question, token
    st, mime, body = get("challenge.php")
    require(st == 200, f"challenge.php returned HTTP {st}")
    require(mime == "application/json", f"challenge.php MIME {mime}")
    payload = json.loads(body.decode("utf-8"))
    require(payload.get("success") is True and payload.get("token") and payload.get("question"),
            "challenge.php JSON missing expected keys")

    # 2. send.php must reject GET with 405
    st_s, _m, _b = get("send.php")
    require(st_s == 405, f"send.php GET returned HTTP {st_s}, expected 405")

    # 3. Internal PHP files must NOT be readable over HTTP (403 or 404)
    for hidden in ("config.php", "common.php"):
        st_h, _m, body_h = get(hidden)
        require(st_h in (403, 404), f"{hidden} returned HTTP {st_h}, expected 403/404")
        require(b"@gmail.com" not in body_h and b"TS_CONTACT_ENTRY" not in body_h,
                f"{hidden} leaked internal content")


class Server:
    def __init__(self, ftp):
        self.ftp = ftp

    @classmethod
    def connect(cls):
        require(os.environ.get("CONFIRM_TOHOKU") == "tohoku.rss7.net", "missing target confirmation")
        user, password = os.environ.get("TOHOKU_FTP_USER"), os.environ.get("TOHOKU_FTP_PASSWORD")
        require(bool(user and password), "FTPS credentials missing")
        ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30)
        try:
            ftp.connect(HOST, 21)
            ftp.login(user, password)
            ftp.prot_p()
            ftp.cwd("/tohoku")
            try:
                ftp.mkd("contact")
            except ftplib.error_perm as exc:
                if not str(exc).startswith(("550", "521")):
                    raise
            ftp.cwd(ROOT)
            require(ftp.pwd().rstrip("/") == ROOT, "wrong FTPS directory: " + ftp.pwd())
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
        require(name in ALLOWED_FILES, "blocked FTPS file: " + name)
        buf = io.BytesIO()
        try:
            self.ftp.retrbinary("RETR " + name, buf.write)
        except ftplib.error_perm as exc:
            if str(exc).startswith("550"):
                return None
            raise
        return buf.getvalue()

    def write(self, name, data):
        require(name in ALLOWED_FILES, "blocked FTPS file: " + name)
        stage = f"{name}.ts-stage-{uuid.uuid4().hex}"
        try:
            self.ftp.storbinary("STOR " + stage, io.BytesIO(data))
            require(self.read_raw(stage) == data, "FTPS staging read-back mismatch: " + name)
            self.ftp.rename(stage, name)
        finally:
            try:
                self.ftp.delete(stage)
            except ftplib.error_perm:
                pass
        require(self.read(name) == data, "FTPS final read-back mismatch: " + name)

    def read_raw(self, name):
        buf = io.BytesIO()
        self.ftp.retrbinary("RETR " + name, buf.write)
        return buf.getvalue()

    def delete(self, name):
        require(name in ALLOWED_FILES, "blocked delete: " + name)
        self.ftp.delete(name)


def deliver(files, server, mode, get=https_get):
    remote = {name: server.read(name) for name in ALLOWED_FILES}
    changed = [name for name in ALLOWED_FILES if remote.get(name) != files[name]]
    log = {
        "mode": mode,
        "target": ORIGIN + "/contact/",
        "checked": list(ALLOWED_FILES),
        "changed": changed,
        "uploaded": [],
        "rolled_back": [],
    }
    if mode == "preflight" or not changed:
        return log

    backups = {}
    try:
        # Upload .htaccess and internal helpers first, config.php next, public endpoints last.
        for name in changed:
            backups[name] = remote.get(name)
            server.write(name, files[name])
            log["uploaded"].append(name)
        verify_public(get=get)
        return log
    except Exception:
        for name in reversed(list(backups)):
            old = backups[name]
            try:
                if old is None:
                    server.delete(name)
                else:
                    server.write(name, old)
                log["rolled_back"].append(name)
            except Exception:
                pass
        raise


def run_tests():
    class FakeServer:
        def __init__(self, initial=None):
            self.store = dict(initial or {})
        def read(self, name):
            return self.store.get(name)
        def write(self, name, data):
            self.store[name] = data
        def delete(self, name):
            self.store.pop(name, None)

    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        for name in (".htaccess", "common.php", "challenge.php", "send.php"):
            (d / name).write_text("<?php // " + name + "\n", encoding="utf-8")
        bundle = load_bundle(d, "user@example.com")
        assert list(bundle.keys()) == list(ALLOWED_FILES)
        assert b"TS_CONTACT_ENTRY" in bundle["config.php"]

        # Preflight must not write
        fs = FakeServer()
        pre = deliver(bundle, fs, "preflight")
        assert pre["changed"] == list(ALLOWED_FILES) and fs.store == {}

        # Publish uploads in safe order and passes public verify
        def fake_ok(path):
            if path == "challenge.php":
                return 200, "application/json", b'{"success":true,"question":"1 + 2 = ?","token":"abc"}'
            if path == "send.php":
                return 405, "application/json", b'{"success":false}'
            return 403, "text/html", b"Forbidden"

        pub = deliver(bundle, fs, "publish", get=fake_ok)
        assert pub["uploaded"] == list(ALLOWED_FILES)
        assert set(fs.store) == set(ALLOWED_FILES)

        # Rollback on exposed config.php
        fs2 = FakeServer({".htaccess": b"old"})
        def fake_leak(path):
            if path == "config.php":
                return 200, "text/plain", b"leaked"
            return fake_ok(path)
        try:
            deliver(bundle, fs2, "publish", get=fake_leak)
            raise AssertionError("expected Stop on exposed config.php")
        except Stop:
            assert fs2.store == {".htaccess": b"old"}, f"rollback failed: {fs2.store}"

    print("PASS: tohoku-contact-deploy offline tests (bundle, preflight, publish, verify, rollback)")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("test")
    for mode in ("preflight", "publish"):
        sp = sub.add_parser(mode)
        sp.add_argument("--src", type=pathlib.Path, required=True)
        sp.add_argument("--log", type=pathlib.Path)
    args = p.parse_args()
    if args.cmd == "test":
        run_tests()
        return
    to_email = os.environ.get("TOHOKU_CONTACT_TO", "").strip()
    from_email = os.environ.get("TOHOKU_CONTACT_FROM", "info@rss7.net").strip() or "info@rss7.net"
    files = load_bundle(args.src, to_email, from_email)
    srv = Server.connect()
    try:
        log = deliver(files, srv, args.cmd)
    finally:
        srv.close()
    text = json.dumps(log, ensure_ascii=False, indent=2)
    if args.log:
        args.log.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    try:
        main()
    except Stop as exc:
        print("STOP:", exc, file=sys.stderr)
        sys.exit(1)
