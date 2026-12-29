"""Atomic, idempotent publisher for Kyushu Surfer KS site review improvements (2026-12-29).

Safely applies PR #57 improvements from kyushu-surfer-ks onto https://kyushu.rss7.net/
without overwriting live local-blog, surf-magazine, or video clip sections:
1. Shared assets: assets/base.css, assets/kyushu.css, assets/app.js,
   assets/ks-header-share-20261220.css, surf-magazine/magazine.css
2. 29 core public HTML pages (/, /spots/<slug>/ x13, /guide/, /guide/<slug>/ x13, /blog/):
   - Structured data JSON-LD (BreadcrumbList, plus WebSite on /) and og:site_name
   - Collapsible <details class="notice notice-fold"> on home and spot pages
   - First-view quick-jump tabs (<nav class="ks-quick-jump">) on spot pages
   - Tap-to-load facades for Windy and Google Maps embeds on spot pages
   - Footer aria-current="page" and Kyushu facility typo fixes on guide pages
   - Preserves <!--ks-surf-magazine--> and <!--ks-local-blog-cards--> byte-for-byte
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import html as html_lib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ASSETS_DIR = HERE / "assets"

BASE_URL = "https://kyushu.rss7.net"
SITE_NAME = "九州サーファーKS"
FTP_HOST = "ftp.lolipop.jp"
FTP_ROOT = "/kyushu"

SPOTS: tuple[tuple[str, str], ...] = (
    ("kizakihama", "木崎浜"),
    ("okuragahama", "お倉ヶ浜"),
    ("keya", "芥屋"),
    ("aoshima", "青島"),
    ("eguchihama", "江口浜"),
    ("koigaura", "恋ヶ浦"),
    ("kanegahama", "金ヶ浜"),
    ("hitotsuba", "一ツ葉"),
    ("hatsu", "波津漁港"),
    ("ikuragahama", "伊倉ヶ浜"),
    ("mitoma", "三苫"),
    ("tategami", "立神"),
    ("umegahama", "梅ヶ浜"),
)
SPOT_NAMES = dict(SPOTS)

HTML_TARGETS = frozenset(
    ["index.html", "guide/index.html", "blog/index.html"]
    + [f"spots/{s}/index.html" for s, _ in SPOTS]
    + [f"guide/{s}/index.html" for s, _ in SPOTS]
)
STATIC_ASSET_MAP = {
    "assets/base.css": ASSETS_DIR / "base.css",
    "assets/kyushu.css": ASSETS_DIR / "kyushu.css",
    "assets/app.js": ASSETS_DIR / "app.js",
    "surf-magazine/magazine.css": ASSETS_DIR / "magazine.css",
}
HEADER_CSS_PATH = "assets/ks-header-share-20261220.css"
ALLOWED = HTML_TARGETS | frozenset(STATIC_ASSET_MAP) | frozenset({HEADER_CSS_PATH})

MAG_BLOCK_RE = re.compile(r"<!--ks-surf-magazine-->.*?<!--/ks-surf-magazine-->", re.S)
BLOG_BLOCK_RE = re.compile(r"<!--ks-local-blog-cards-->.*?<!--/ks-local-blog-cards-->", re.S)
META_DESC_RE = re.compile(r'<meta\s+name="description"\s+content="([^"]*)"[^>]*>', re.I)
NOTICE_DIV_RE = re.compile(r'<div class="notice">(.*?)</div>', re.S)
HERO_SECTION_RE = re.compile(r'(<section class="hero">.*?</section>)', re.S)
WINDY_IFRAME_RE = re.compile(
    r'<iframe\b[^>]*\bsrc="https://embed\.windy\.com/embed2\.html\?[^"]*"[^>]*></iframe>',
    re.S,
)
MAP_FRAME_RE = re.compile(
    r'<div class="ks-access-frame"><iframe\b([^>]*)\bsrc="(https://www\.google\.com/maps\?[^"]*output=embed[^"]*)"([^>]*)></iframe>',
    re.S,
)
TITLE_ATTR_RE = re.compile(r'\btitle="([^"]*)"')
JSONLD_RE = re.compile(r'<script\s+type="application/ld\+json">.*?</script>', re.S | re.I)
ASSET_BUST_VERSION = "20261229b"
ASSET_HREF_RE = re.compile(
    r'(href|src)="((?:\.\./|/)*assets/(?:base\.css|kyushu\.css|app\.js|ks-header-share-20261220\.css))(?:\?v=[^"]*)?"'
)

QUICK_JUMP_HTML = (
    '<nav class="ks-quick-jump" aria-label="ページ内ショートカット">'
    '<a href="#hourly">波・風・潮位</a>'
    '<a href="#daily">10日間予報</a>'
    '<a href="#windy">Windy</a>'
    '<a href="#map">アクセス</a>'
    '<a href="#guide">サーフガイド</a>'
    "</nav>"
)
WINDY_FACADE_HTML = (
    '<div class="ks-embed-facade" data-windy-facade>'
    '<button type="button" class="ks-embed-load" data-load-windy>Windyの風・波マップを読み込む</button>'
    "</div>"
)


class Stop(RuntimeError):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise Stop(msg)


def _jsonld_script(obj: dict) -> str:
    payload = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return f'<script type="application/ld+json">{payload}</script>'


def _url_path(rel_path: str) -> str:
    return "/" if rel_path == "index.html" else "/" + rel_path.removesuffix("index.html")


def _breadcrumbs_for(rel_path: str) -> list[tuple[str, str]]:
    url_path = _url_path(rel_path)
    items: list[tuple[str, str]] = [("九州の波情報", "/")]
    if rel_path == "index.html":
        return items
    if rel_path == "blog/index.html":
        items.append(("九州サーファーの予報ブログ", "/blog/"))
        return items
    if rel_path == "guide/index.html":
        items.append(("九州サーフガイド", "/guide/"))
        return items
    if rel_path.startswith("spots/"):
        slug = rel_path.split("/")[1]
        items.append((f"{SPOT_NAMES[slug]}の波情報", url_path))
        return items
    if rel_path.startswith("guide/"):
        slug = rel_path.split("/")[1]
        items.append(("九州サーフガイド", "/guide/"))
        items.append((f"{SPOT_NAMES[slug]} サーフガイド", url_path))
        return items
    return items


def patch_header_css(raw: bytes) -> bytes:
    text = raw.decode("utf-8")
    text = text.replace(
        ".ks-header-actions .menu nav{position:fixed;top:68px;",
        ".ks-header-actions .menu nav{position:fixed;top:var(--header-h,88px);",
    )
    text = text.replace(
        ".ks-header-actions .ks-menu-row{display:flex;align-items:center;gap:8px;min-height:50px;",
        ".ks-header-actions .ks-menu-row{display:flex;align-items:center;gap:10px;min-height:52px;",
    )
    text = text.replace(
        ".ks-header-actions .ks-menu-spot{flex:1;min-width:0;display:flex;align-items:center;min-height:40px;",
        ".ks-header-actions .ks-menu-spot{flex:1;min-width:0;display:flex;align-items:center;min-height:44px;",
    )
    text = text.replace(
        ".ks-header-actions .ks-menu-guide{display:inline-flex;align-items:center;justify-content:center;min-width:62px;min-height:32px;padding:0 10px;",
        ".ks-header-actions .ks-menu-guide{display:inline-flex;align-items:center;justify-content:center;min-width:62px;min-height:44px;padding:0 12px;",
    )
    text = text.replace(
        "@media(max-width:520px){.ks-header-actions{gap:4px}}",
        "@media(max-width:520px){.ks-header-actions{gap:8px}}",
    )
    return text.encode("utf-8")


def patch_html(rel_path: str, raw: bytes) -> bytes:
    text = raw.decode("utf-8")
    mag_before = MAG_BLOCK_RE.findall(text)
    blog_before = BLOG_BLOCK_RE.findall(text)
    check("</head>" in text, f"Missing </head> in {rel_path}")

    out = ASSET_HREF_RE.sub(rf'\1="\2?v={ASSET_BUST_VERSION}"', text)

    # 1. Ensure og:site_name and JSON-LD structured data in <head> without duplicates.
    desc_match = META_DESC_RE.search(out)
    desc = html_lib.unescape(desc_match.group(1)) if desc_match else ""
    head_additions = []
    if 'property="og:site_name"' not in out:
        head_additions.append(f'<meta property="og:site_name" content="{SITE_NAME}">')
    if not JSONLD_RE.search(out):
        crumbs = [
            {"@type": "ListItem", "position": i, "name": name, "item": BASE_URL + p}
            for i, (name, p) in enumerate(_breadcrumbs_for(rel_path), start=1)
        ]
        if rel_path == "index.html":
            head_additions.append(
                _jsonld_script(
                    {
                        "@context": "https://schema.org",
                        "@type": "WebSite",
                        "name": SITE_NAME,
                        "url": BASE_URL + "/",
                        "description": desc,
                        "inLanguage": "ja",
                    }
                )
            )
        head_additions.append(
            _jsonld_script(
                {
                    "@context": "https://schema.org",
                    "@type": "BreadcrumbList",
                    "itemListElement": crumbs,
                }
            )
        )
    if head_additions:
        out = out.replace("</head>", "".join(head_additions) + "</head>", 1)

    # 2. Fold long .notice into <details class="notice notice-fold"> on home and spot pages.
    if rel_path == "index.html" or rel_path.startswith("spots/"):
        out = NOTICE_DIV_RE.sub(
            lambda m: '<details class="notice notice-fold"><summary>予報の見方・更新ルール</summary><p>'
            + m.group(1)
            + "</p></details>",
            out,
            count=1,
        )

    # 3. Spot pages: quick-jump tabs + tap-to-load Windy & Google Maps facades.
    if rel_path.startswith("spots/"):
        if 'class="ks-quick-jump"' not in out and HERO_SECTION_RE.search(out):
            out = HERO_SECTION_RE.sub(lambda m: m.group(1) + QUICK_JUMP_HTML, out, count=1)
        out = WINDY_IFRAME_RE.sub(WINDY_FACADE_HTML, out, count=1)

        def _replace_map(m: re.Match[str]) -> str:
            attrs = m.group(1) + " " + m.group(3)
            src = m.group(2)
            tm = TITLE_ATTR_RE.search(attrs)
            title = tm.group(1) if tm else "Googleマップ航空写真"
            return (
                f'<div class="ks-access-frame" data-map-embed="{src}" data-map-title="{title}">'
                '<button type="button" class="ks-embed-load" data-load-map>Googleマップ航空写真を読み込む</button>'
            )

        out = MAP_FRAME_RE.sub(_replace_map, out, count=1)

    # 4. Guide pages: fix Kyushu typos and ensure footer aria-current="page".
    if rel_path.startswith("guide/"):
        out = out.replace("玄海みなとんの里", "玄海みなとん里").replace("マリンウエイブ", "マリンウエーブ")
        if rel_path != "guide/index.html":
            slug = rel_path.split("/")[1]
            out = out.replace(
                f'<a href="../../guide/{slug}/">{SPOT_NAMES[slug]}</a>',
                f'<a href="../../guide/{slug}/" aria-current="page">{SPOT_NAMES[slug]}</a>',
            )
            out = out.replace(
                f'<a href="/guide/{slug}/">{SPOT_NAMES[slug]}</a>',
                f'<a href="/guide/{slug}/" aria-current="page">{SPOT_NAMES[slug]}</a>',
            )

    # 5. Safety invariants: never alter embedded magazine or local-blog blocks, never add noindex.
    check(MAG_BLOCK_RE.findall(out) == mag_before, f"Surf magazine block changed in {rel_path}")
    check(BLOG_BLOCK_RE.findall(out) == blog_before, f"Local blog block changed in {rel_path}")
    check('application/ld+json' in out, f"Missing JSON-LD after patch in {rel_path}")
    if rel_path == "blog/index.html":
        check("noindex" not in out.lower(), "Unexpected noindex in blog/index.html")
    return out.encode("utf-8")


def _url_for(path: str) -> str:
    if path in STATIC_ASSET_MAP or path == HEADER_CSS_PATH:
        return f"{BASE_URL}/{path}"
    return BASE_URL + _url_path(path)


def fetch_https(path: str, cache_bust: str) -> bytes:
    url = f"{_url_for(path)}?v={cache_bust}"
    req = urllib.request.Request(url, headers={"User-Agent": "kyushu-review-20261229/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            check(resp.status == 200, f"HTTPS {resp.status} for {url}")
            return resp.read()
    except urllib.error.HTTPError as e:
        raise Stop(f"HTTPS error {e.code} for {url}") from e


def snapshot(paths: frozenset[str], cache_bust: str | None = None) -> dict[str, bytes]:
    cb = cache_bust or str(int(time.time() * 1000))
    ordered = sorted(paths)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(ordered, pool.map(lambda p: fetch_https(p, cb), ordered)))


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
    stage_name = f".{posix.name}.{uuid4().hex}.ksr-tmp"
    ftp.storbinary("STOR " + stage_name, io.BytesIO(data))
    buf = io.BytesIO()
    ftp.retrbinary("RETR " + stage_name, buf.write)
    check(buf.getvalue() == data, f"Staged byte mismatch: {path}")
    ftp.rename(stage_name, posix.name)
    check(ftp_read(ftp, path) == data, f"Post-rename byte mismatch: {path}")


def build_plan(before: dict[str, bytes]) -> tuple[dict[str, bytes], list[str]]:
    after: dict[str, bytes] = {}
    for rel_path, local_file in STATIC_ASSET_MAP.items():
        data = local_file.read_bytes()
        check(len(data) > 0, f"Empty asset: {rel_path}")
        after[rel_path] = data
    after[HEADER_CSS_PATH] = patch_header_css(before[HEADER_CSS_PATH])
    for rel_path in sorted(HTML_TARGETS):
        patched = patch_html(rel_path, before[rel_path])
        # Verify idempotence on every page.
        check(patch_html(rel_path, patched) == patched, f"Non-idempotent patch for {rel_path}")
        after[rel_path] = patched
    changed = [p for p in sorted(ALLOWED) if after[p] != before[p]]
    return after, changed


def run(mode: str) -> int:
    before = snapshot(ALLOWED)
    after, changed = build_plan(before)
    if mode == "plan":
        print(f"PLAN OK: {len(ALLOWED)} live files checked read-only; {len(changed)} would change:")
        for p in changed:
            print(f"  - {p} ({len(before[p])} -> {len(after[p])} bytes)")
        return 0

    check(mode == "publish", f"Unknown mode: {mode}")
    if not changed:
        print(f"NO-OP: all {len(ALLOWED)} files already up to date.")
        return 0

    backup_dir = Path(os.environ.get("KSR_BACKUP_DIR", "ksr-backup"))
    backup_dir.mkdir(parents=True, exist_ok=True)
    with connect_ftps() as ftp:
        for p in changed:
            ftp_bytes = ftp_read(ftp, p)
            check(ftp_bytes == before[p], f"FTPS and HTTPS disagree on {p}")
            out_file = backup_dir / p
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(ftp_bytes)
        for p in changed:
            ftp_store_atomic(ftp, p, after[p])

    verify_cb = f"{int(time.time() * 1000)}-{uuid4().hex[:6]}"
    live_after = snapshot(ALLOWED, cache_bust=verify_cb)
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
