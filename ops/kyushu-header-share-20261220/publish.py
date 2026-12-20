"""Additive header share icon button publisher for Kyushu Surfer KS.

Patches ONLY the <header class="site-header"> menu area and adds two versioned
assets under /assets/. Preserves /local-blog/, /blog/, /data/, /surf-magazine/,
existing footer controls, and all unrelated HTML byte-for-byte.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import io
import os
from pathlib import Path, PurePosixPath
import re
import ssl
import sys
import urllib.error
import urllib.request
from uuid import uuid4

HERE = Path(__file__).resolve().parent
BASE_URL = "https://kyushu.rss7.net"
FTP_HOST = "ftp.lolipop.jp"
FTP_ROOT = "/kyushu"

SPOTS = (
    "kizakihama", "okuragahama", "keya", "aoshima", "eguchihama", "koigaura",
    "kanegahama", "hitotsuba", "hatsu", "ikuragahama", "mitoma", "tategami", "umegahama",
)
TARGETS = frozenset(
    ["index.html", "guide/index.html"]
    + [f"spots/{s}/index.html" for s in SPOTS]
    + [f"guide/{s}/index.html" for s in SPOTS]
    + [f"{p}/index.html" for p in ("about", "privacy", "contact", "contact/thanks", "app")]
)
ASSETS = frozenset({
    "assets/ks-header-share-20261220.css",
    "assets/ks-header-share-20261220.js",
})
ALLOWED = TARGETS | ASSETS

HEAD_TAG = (
    b'<link rel="stylesheet" href="/assets/ks-header-share-20261220.css">'
    b'<script type="module" src="/assets/ks-header-share-20261220.js"></script>'
)
SHARE_OPEN = (
    '<div class="ks-header-actions" data-header-share>'
    '<button class="ks-share-icon-btn" type="button" data-header-share-button '
    'aria-label="このページを共有" title="共有">'
    '<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="18" cy="5.5" r="2.2"/><circle cx="6" cy="12" r="2.2"/><circle cx="18" cy="18.5" r="2.2"/>'
    '<line x1="7.9" y1="10.9" x2="16.1" y2="6.6"/><line x1="7.9" y1="13.1" x2="16.1" y2="17.4"/>'
    '</svg></button>'
    '<span class="ks-share-toast" data-header-share-status role="status" aria-live="polite" hidden></span>'
).encode("utf-8")
OLD_MENU_START = '<details class="menu"><summary>☰ メニュー</summary>'.encode("utf-8")
NEW_MENU_START = (
    '<details class="menu"><summary aria-label="メニューを開く" title="メニュー">'
    '<span class="ks-ham" aria-hidden="true"><span></span><span></span><span></span></span></summary>'
).encode("utf-8")
OLD_END = b"</details></header>"
NEW_END = b"</details></div></header>"
WRAP_RE = re.compile(re.escape(SHARE_OPEN) + rb"(.*?)" + re.escape(b"</div></header>"), re.S)


class Stop(RuntimeError):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise Stop(msg)


def patch_html(path: str, raw: bytes) -> bytes:
    check(path in TARGETS, f"Disallowed target path: {path}")
    check(raw.count(b"</head>") == 1 and raw.count(b"</header>") == 1, f"Unexpected HTML structure: {path}")
    if HEAD_TAG in raw and SHARE_OPEN in raw:
        check(raw.count(HEAD_TAG) == 1 and raw.count(SHARE_OPEN) == 1, f"Duplicate header share: {path}")
        return raw
    check(b"ks-header-share-20261220" not in raw and b"data-header-share-button" not in raw,
          f"Conflicting header share control: {path}")
    check(raw.count(OLD_MENU_START) == 1, f"Expected old menu summary once in {path}")
    check(raw.count(OLD_END) == 1, f"Expected </details></header> once in {path}")
    out = raw.replace(b"</head>", HEAD_TAG + b"</head>", 1)
    out = out.replace(OLD_MENU_START, SHARE_OPEN + NEW_MENU_START, 1)
    out = out.replace(OLD_END, NEW_END, 1)
    check(strip_patch(out) == raw, f"Non-reversible patch on {path}")
    return out


def strip_patch(html: bytes) -> bytes:
    out = html.replace(HEAD_TAG, b"", 1)
    out = out.replace(SHARE_OPEN + NEW_MENU_START, OLD_MENU_START, 1)
    out = out.replace(NEW_END, OLD_END, 1)
    return out


def fetch_https(path: str, allow_missing: bool = False) -> bytes | None:
    url = BASE_URL + "/" + ("" if path == "index.html" else path.removesuffix("index.html"))
    if path.endswith((".css", ".js")):
        url = BASE_URL + "/" + path
    req = urllib.request.Request(url, headers={"User-Agent": "kyushu-header-share/1.0"})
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
    check(path in ALLOWED, f"Refusing write outside allowlist: {path}")
    posix = PurePosixPath(path)
    ftp_cwd(ftp, str(posix.parent))
    stage_name = f".{posix.name}.{uuid4().hex}.kshs-tmp"
    ftp.storbinary("STOR " + stage_name, io.BytesIO(data))
    buf = io.BytesIO()
    ftp.retrbinary("RETR " + stage_name, buf.write)
    check(buf.getvalue() == data, f"Staged byte mismatch: {path}")
    ftp.rename(stage_name, posix.name)
    check(ftp_read(ftp, path) == data, f"Post-rename byte mismatch: {path}")


def run(mode: str) -> int:
    new_assets = {p: (HERE / p).read_bytes() for p in sorted(ASSETS)}
    if mode == "plan":
        before = snapshot(TARGETS)
        for p, raw in before.items():
            check(raw is not None, f"Missing live page: {p}")
            patch_html(p, raw)
        print(f"PLAN OK: {len(TARGETS)} live HTML routes and {len(ASSETS)} new assets verified read-only.")
        return 0

    check(mode == "publish", f"Unknown mode: {mode}")
    backup_dir = Path(os.environ.get("KSHS_BACKUP_DIR", "kshs-backup"))
    backup_dir.mkdir(parents=True, exist_ok=True)
    before = snapshot(TARGETS)
    existing_assets = snapshot(ASSETS, allow_missing=True)
    for p, raw in existing_assets.items():
        check(raw in (None, new_assets[p]), f"Versioned asset conflict: {p}")

    after: dict[str, bytes] = dict(new_assets)
    for p in sorted(TARGETS):
        raw = before[p]
        check(raw is not None, f"Missing live page: {p}")
        after[p] = patch_html(p, raw)

    changed = [p for p in sorted(TARGETS) if after[p] != before[p]] + [
        p for p in sorted(ASSETS) if existing_assets[p] != new_assets[p]
    ]
    if not changed:
        print("NO-OP: all 33 routes and 2 assets already up to date.")
        return 0

    with connect_ftps() as ftp:
        for p in sorted(TARGETS):
            if after[p] != before[p]:
                ftp_bytes = ftp_read(ftp, p)
                check(ftp_bytes == before[p], f"FTPS and HTTPS disagree on {p}")
                out_file = backup_dir / p
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_bytes(ftp_bytes)
        for p in sorted(ASSETS):
            if existing_assets[p] != new_assets[p]:
                ftp_store_atomic(ftp, p, new_assets[p])
        for p in sorted(TARGETS):
            if after[p] != before[p]:
                ftp_store_atomic(ftp, p, after[p])

    live_after = snapshot(ALLOWED)
    for p in sorted(ALLOWED):
        check(live_after[p] == after[p], f"Live HTTPS verification mismatch on {p}")
    print(f"PUBLISH OK: updated {len(changed)} files and verified all {len(ALLOWED)} URLs over HTTPS.")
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
