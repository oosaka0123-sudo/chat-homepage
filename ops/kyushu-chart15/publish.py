"""Pinned chart repair release. Only /kyushu/assets/app.js may be changed."""
import ftplib
import hashlib
import io
import os
import ssl
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
HOST = "ftp.lolipop.jp"
FOLDER = "/kyushu/assets"
FILE = "app.js"
URL = "https://kyushu.rss7.net/assets/app.js"
OLD_BLOB = "16013f92222d6a8f922f6f0c8bcd9fee629d9324"
NEW_BLOB = "371d164502d85fbff1510d78f79425f5c5a913a1"

def blob_id(raw):
    return hashlib.sha1(("blob %d\0" % len(raw)).encode() + raw).hexdigest()

def remote_bytes(ftp, name):
    raw = bytearray()
    def receive(chunk):
        if len(raw) + len(chunk) > 2_000_000:
            raise ValueError("oversized remote file")
        raw.extend(chunk)
    ftp.retrbinary("RETR " + name, receive)
    return bytes(raw)

def https_bytes():
    req = Request(URL + "?chart15=" + str(time.time_ns()),
                  headers={"Cache-Control":"no-cache", "Accept-Encoding":"identity"})
    with urlopen(req, timeout=25) as res:
        if res.status != 200 or res.geturl() != req.full_url:
            raise ValueError("unexpected public URL or response")
        raw = res.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("oversized public file")
        return raw

def approved_bytes(old, new, current):
    if blob_id(new) != NEW_BLOB:
        raise ValueError("unapproved release bytes")
    if blob_id(current) not in (OLD_BLOB, NEW_BLOB):
        raise ValueError("unexpected existing bytes; no overwrite")

def publish(old, new):
    if os.environ.get('CONFIRM_KYUSHU') != 'kyushu.rss7.net':
        raise ValueError('target confirmation required')
    public = https_bytes()
    print('Public asset blob: ' + blob_id(public), flush=True)
    approved_bytes(old, new, public)
    print('Public asset approved', flush=True)
    user = os.environ.get("KYUSHU_FTP_USER")
    password = os.environ.get("KYUSHU_FTP_PASSWORD")
    if not user or not password:
        raise ValueError("dedicated Kyushu FTPS credentials missing")
    stage = ".ks-kyushu-chart15-" + hashlib.sha256(new).hexdigest() + ".part"
    with ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=25) as ftp:
        ftp.connect(HOST, 21)
        ftp.login(user, password)
        ftp.prot_p()
        ftp.cwd(FOLDER)
        if ftp.pwd().rstrip("/") != FOLDER:
            raise ValueError("wrong remote folder")
        current = remote_bytes(ftp, FILE)
        print('FTPS asset blob: ' + blob_id(current), flush=True)
        approved_bytes(old, new, current)
        if blob_id(current) == OLD_BLOB:
            names = dict(ftp.mlsd())
            if stage in names:
                if names[stage].get("type") != "file" or not new.startswith(remote_bytes(ftp, stage)):
                    raise ValueError("unexpected staging bytes")
            ftp.storbinary("STOR " + stage, io.BytesIO(new))
            if remote_bytes(ftp, stage) != new:
                raise ValueError("staging verification failed")
            if remote_bytes(ftp, FILE) != current:
                raise ValueError("concurrent asset edit; no overwrite")
            ftp.rename(stage, FILE)
        if remote_bytes(ftp, FILE) != new:
            raise ValueError("remote file verification failed")
    for attempt in range(5):
        if https_bytes() == new:
            print("Verified pinned app.js via FTPS and HTTPS", flush=True)
            return
        if attempt < 4:
            time.sleep(5)
    raise ValueError("public asset hash mismatch")

def main():
    old = None
    new = (ROOT / "app.js").read_bytes()
    approved_bytes(old, new, new)
    if "--check-only" in sys.argv:
        try:
            approved_bytes(old, new, b"unexpected")
        except ValueError:
            pass
        else:
            raise AssertionError("unapproved input accepted")
        approved_bytes(old, new, new)
        print("Pinned asset validation and unknown-file rejection passed")
        return
    publish(old, new)

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Avoid echoing server replies or credentials.
        safe_errors = {
            "unexpected public URL or response", "oversized public file",
            "unapproved release bytes", "unexpected existing bytes; no overwrite",
            "dedicated Kyushu FTPS credentials missing", "wrong remote folder",
            "unexpected staging bytes", "staging verification failed",
            "concurrent asset edit; no overwrite", "remote file verification failed",
            "public asset hash mismatch",
        }
        detail = str(exc) if isinstance(exc, ValueError) and str(exc) in safe_errors else type(exc).__name__
        print("Chart release stopped: " + detail, file=sys.stderr)
        sys.exit(1)
