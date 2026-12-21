from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import ssl
import sys
import urllib.error
import urllib.request
from uuid import uuid4
from social_links import add_social

HERE = Path(__file__).resolve().parent
BASE_URL = "https://kyushu.rss7.net"
FTP_HOST = "ftp.lolipop.jp"
FTP_ROOT = "/kyushu"

SPOTS = (
    "kizakihama", "okuragahama", "keya", "aoshima", "eguchihama", "koigaura",
    "kanegahama", "hitotsuba", "hatsu", "ikuragahama", "mitoma", "tategami", "umegahama",
)
BASE_TARGETS = frozenset(
    ["index.html", "guide/index.html"]
    + [f"spots/{s}/index.html" for s in SPOTS]
    + [f"guide/{s}/index.html" for s in SPOTS]
    + [f"{p}/index.html" for p in ("about", "privacy", "contact", "contact/thanks", "app")]
)
class Stop(RuntimeError):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise Stop(msg)


def fetch_https(path: str, allow_missing: bool = False) -> bytes | None:
    url = BASE_URL + "/" + ("" if path == "index.html" else path.removesuffix("index.html"))
    if not path.endswith("index.html"):
        url = BASE_URL + "/" + path
    req = urllib.request.Request(url, headers={"User-Agent": "kyushu-social-links/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            check(resp.status == 200, f"HTTPS {resp.status} for {url}")
            return resp.read()
    except urllib.error.HTTPError as e:
        if allow_missing and e.code in (404, 500):
            return None
        raise Stop(f"HTTPS error {e.code} for {url}") from e


def snapshot(paths: frozenset[str], allow_missing: bool = False) -> dict[str, bytes | None]:
    ordered = sorted(paths)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(ordered, pool.map(lambda p: fetch_https(p, allow_missing=allow_missing), ordered)))


def connect_ftps() -> ftplib.FTP_TLS:
    check(os.environ.get("CONFIRM_KYUSHU") == "kyushu.rss7.net", "Unexpected CONFIRM_KYUSHU")
    user = os.environ.get("KYUSHU_FTP_USER", "")
    pw = os.environ.get("KYUSHU_FTP_PASSWORD", "")
    check(bool(user and pw), "Kyushu FTPS credentials are missing.")
    ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30)
    ftp.connect(FTP_HOST, 21)
    ftp.login(user, pw)
    ftp.prot_p()
    return ftp


def ftp_cwd(ftp: ftplib.FTP_TLS, rel_dir: str) -> None:
    full = FTP_ROOT + ("/" + rel_dir if rel_dir and rel_dir != "." else "")
    ftp.cwd(full)


def ftp_read(ftp: ftplib.FTP_TLS, path: str) -> bytes | None:
    posix = PurePosixPath(path)
    ftp_cwd(ftp, str(posix.parent))
    buf = io.BytesIO()
    try:
        ftp.retrbinary("RETR " + posix.name, buf.write)
        return buf.getvalue()
    except ftplib.error_perm:
        return None


def ftp_store_atomic(ftp: ftplib.FTP_TLS, path: str, data: bytes) -> None:
    check(allowed_target(path), f"Refusing write outside allowlist: {path}")
    posix = PurePosixPath(path)
    ftp_cwd(ftp, str(posix.parent))
    stage_name = f".{posix.name}.{uuid4().hex}.kssocial-tmp"
    ftp.storbinary("STOR " + stage_name, io.BytesIO(data))
    buf = io.BytesIO()
    ftp.retrbinary("RETR " + stage_name, buf.write)
    check(buf.getvalue() == data, f"Staged byte mismatch: {path}")
    ftp.rename(stage_name, posix.name)
    check(ftp_read(ftp, path) == data, f"Post-rename byte mismatch: {path}")


BLOGS = ("local-blog", "surf-magazine")
BLOG_ARTICLE = re.compile(r"(?:local-blog|surf-magazine)/[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9]+(?:-[a-z0-9]+)*/index\.html")
FIXED_TARGETS = BASE_TARGETS | {"blog/index.html", *(f"{b}/index.html" for b in BLOGS)}


def allowed_target(path: str) -> bool:
    return path in FIXED_TARGETS or BLOG_ARTICLE.fullmatch(path) is not None


def live_targets() -> frozenset[str]:
    targets = set(FIXED_TARGETS)
    for blog in BLOGS:
        feed = fetch_https(f"{blog}/posts.json")
        doc = json.loads(feed)
        posts = doc.get("posts") if isinstance(doc, dict) else doc
        check(isinstance(posts, list) and 0 < len(posts) <= 1000, f"Invalid {blog} public posts")
        for post in posts:
            url = post.get("url")
            check(isinstance(url, str) and url.startswith(f"/{blog}/") and url.endswith("/"), f"Invalid {blog} article URL")
            target = url[1:] + "index.html"
            check(allowed_target(target) and target not in targets, f"Unexpected article route: {target}")
            targets.add(target)
    return frozenset(targets)


def run(mode: str) -> int:
    targets = live_targets()
    before = snapshot(targets)
    after = {p: add_social(before[p], home=p == "index.html") for p in sorted(targets)}
    changed = [p for p in sorted(targets) if after[p] != before[p]]
    if mode == "plan":
        print(f"PLAN OK: {len(targets)} live Kyushu pages; {len(changed)} would receive social links.")
        return 0
    check(mode == "publish", f"Unknown mode: {mode}")
    if not changed:
        print(f"NO-OP: {len(targets)} pages already up to date.")
        return 0
    backup_dir = Path(os.environ["KS_SOCIAL_BACKUP_DIR"])
    with connect_ftps() as ftp:
        for p in changed:
            check(ftp_read(ftp, p) == before[p], f"FTPS and HTTPS disagree on {p}")
            out_file = backup_dir / p
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(before[p])
        for p in changed:
            check(ftp_read(ftp, p) == before[p], f"Page changed during publication: {p}")
            ftp_store_atomic(ftp, p, after[p])
    check(snapshot(targets) == after, "Live HTTPS verification mismatch")
    print(f"PUBLISH OK: {len(changed)} updates; verified {len(targets)} pages.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("plan", "publish"))
    args = parser.parse_args()
    return run(args.mode)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Stop as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
