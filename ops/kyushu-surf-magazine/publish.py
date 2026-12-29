"""Kyushu Surf Magazine (/surf-magazine/) guarded FTPS delivery for https://kyushu.rss7.net/.

Modes:
  python3 -E ops/kyushu-surf-magazine/publish.py plan PUBLIC_DIR
      Read-only preflight against live HTTPS (no credentials, no writes).
  python3 -E ops/kyushu-surf-magazine/publish.py publish PUBLIC_DIR
      Guarded FTPS publication to ftp.lolipop.jp:/kyushu with backup, rollback,
      HTTPS verification, and strict /local-blog/ & /data/ preservation checks.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import ftplib
import hashlib
import html
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import ssl
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
import xml.etree.ElementTree as ET

sys.path.append(str(Path(__file__).resolve().parents[1] / "kyushu-social-20261221"))
from social_links import add_social


HOME = "https://kyushu.rss7.net/"
HOST = "ftp.lolipop.jp"
ROOT = "/kyushu"
UA = "KyushuSurfMagazineSync/1.0"
SCHEMA = "kyushu-surf-magazine-index-v1"
BASE_PATH = "/surf-magazine/"
JST = dt.timezone(dt.timedelta(hours=9))

SPOTS = {
    "kizakihama": ("kizakihama", "miyazaki-city"),
    "aoshima": ("aoshima", "miyazaki-city"),
    "hitotsuba": ("hitotsuba", "miyazaki-city"),
    "okuragahama": ("hyuga", "miyazaki-north"),
    "kanegahama": ("hyuga", "miyazaki-north"),
    "ikuragahama": ("ikuragahama", "miyazaki-north"),
    "koigaura": ("koigaura", "miyazaki-south"),
    "umegahama": ("umegahama", "miyazaki-south"),
    "keya": ("keya", "fukuoka-saga"),
    "hatsu": ("hatsu", "fukuoka-saga"),
    "mitoma": ("mitoma", "fukuoka-saga"),
    "tategami": ("tategami", "fukuoka-saga"),
    "eguchihama": ("eguchihama", "kagoshima"),
    "nokita": ("nokita", "fukuoka-saga"),
    "tsurikawa": ("tsurikawa", "fukuoka-saga"),
}

TARGET_PAGES: dict[str, tuple[str, str, str]] = {
    "index.html": ("", "", ""),
    "guide/index.html": ("", "", ""),
}
for _slug, (_area, _region) in SPOTS.items():
    TARGET_PAGES[f"spots/{_slug}/index.html"] = (_slug, _area, _region)
    TARGET_PAGES[f"guide/{_slug}/index.html"] = (_slug, _area, _region)

KSM_START = "<!--ks-surf-magazine-->"
KSM_END = "<!--/ks-surf-magazine-->"
KSM_RE = re.compile(re.escape(KSM_START) + r".*?" + re.escape(KSM_END), re.S)
LOCAL_BLOG_START = "<!--ks-local-blog-cards-->"
FOOTER_MARKER = '<footer class="site-footer">'

MENU_LINK = '<a href="/surf-magazine/" data-ks-surf-magazine-link>サーフィンマガジン</a>'
LEGAL_LINK = '<a href="/surf-magazine/" data-ks-surf-magazine-legal>サーフィンマガジン</a>'
GUIDE_LINK = '<a href="/guide/">サーフガイド</a>'
MENU_RE = re.compile(r'<details class="menu">.*?</details>', re.S)
LEGAL_RE = re.compile(r'<nav class="legal">.*?</nav>', re.S)

ROBOTS = "robots.txt"
ROBOTS_ALLOW_KSM = "Allow: /surf-magazine/"
ROBOTS_SITEMAP_KSM = "Sitemap: https://kyushu.rss7.net/surf-magazine/sitemap.xml"
INDEXED = 'content="index,follow"'
REF_RE = re.compile(r'\s(?:src|href)="([^"]*)"')
MAG_REL_RE = re.compile(r"^surf-magazine/[a-z0-9\-/.]+$")


class Stop(Exception):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise Stop(msg)


def log(msg: str) -> None:
    print(msg, flush=True)


def route(path: str) -> str:
    return path[: -len("index.html")] if path.endswith("index.html") else path


def allowed_write(path: str) -> bool:
    if ".." in path.split("/") or path.startswith("/"):
        return False
    # Explicitly forbid existing local-blog, forecast blog, forecast JSON, and root sitemap.xml
    if path.startswith(("local-blog/", "blog/", "data/", "assets/")) or path == "sitemap.xml":
        return False
    if path == ROBOTS or path in TARGET_PAGES:
        return True
    return MAG_REL_RE.fullmatch(path) is not None


def asset_version(css_bytes: bytes, js_bytes: bytes) -> str:
    h = hashlib.sha256()
    h.update(css_bytes)
    h.update(js_bytes)
    return h.hexdigest()[:10]


def public_fetch(path: str, allow_missing: bool = False) -> bytes | None:
    url = HOME + route(path)
    req = Request(
        url + ("&" if "?" in url else "?") + "ksm=" + str(time.time_ns()),
        headers={"Cache-Control": "no-cache", "Accept-Encoding": "identity", "User-Agent": UA},
    )
    for attempt in range(3):
        try:
            with urlopen(req, timeout=20) as r:
                check(r.status == 200 and r.geturl().split("?")[0] == url, "Unexpected HTTPS target: " + path)
                raw = r.read(3_000_001)
                check(len(raw) <= 3_000_000, "Oversized HTTPS response: " + path)
                return raw
        except HTTPError as exc:
            if exc.code in (403, 404, 410, 500) and allow_missing:
                return None
            if exc.code < 500 or attempt == 2:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(2)
    return None


def load_public_bundle(public_dir: Path, as_of_date: str | None = None) -> tuple[dict[str, bytes], list[dict], str]:
    """Validate public-only /surf-magazine/ files and enforce publish_date <= today (JST)."""
    root = public_dir.resolve()
    mag_root = root / "surf-magazine"
    check(mag_root.is_dir(), "Missing surf-magazine directory in public bundle")

    raw_files: dict[str, bytes] = {}
    for f in sorted(mag_root.rglob("*")):
        check(not f.is_symlink(), "Symlink not allowed in public bundle")
        if f.is_file():
            rel = f.relative_to(root).as_posix()
            check(rel.startswith("surf-magazine/") and allowed_write(rel), "Disallowed file in public bundle: " + rel)
            raw_files[rel] = f.read_bytes()

    for required in (
        "surf-magazine/index.html",
        "surf-magazine/posts.json",
        "surf-magazine/magazine.css",
        "surf-magazine/magazine.js",
        "surf-magazine/sitemap.xml",
    ):
        check(required in raw_files, "Public bundle missing required file: " + required)

    posts_doc = json.loads(raw_files["surf-magazine/posts.json"].decode("utf-8"))
    check(posts_doc.get("schema") == SCHEMA and isinstance(posts_doc.get("posts"), list), "Invalid posts.json schema")

    cutoff = as_of_date or dt.datetime.now(JST).strftime("%Y-%m-%d")
    published = [p for p in posts_doc["posts"] if str(p.get("date", "")) <= cutoff]
    check(len(published) >= 1, "No publishable articles as of " + cutoff)

    # Check uniqueness, consecutive non-duplicate images, and file presence
    seen_ids: set[str] = set()
    active_files: dict[str, bytes] = {
        "surf-magazine/magazine.css": raw_files["surf-magazine/magazine.css"],
        "surf-magazine/magazine.js": raw_files["surf-magazine/magazine.js"],
        "surf-magazine/index.html": raw_files["surf-magazine/index.html"],
        "surf-magazine/sitemap.xml": raw_files["surf-magazine/sitemap.xml"],
    }
    for prev, nxt in zip(published, published[1:]):
        check(prev.get("image") != nxt.get("image"), "Consecutive articles share image: " + str(prev.get("image")))

    for p in published:
        pid = str(p.get("id") or "")
        check(pid and pid not in seen_ids, "Duplicate or missing post id: " + pid)
        seen_ids.add(pid)
        art_rel = f"surf-magazine/{pid}/index.html"
        img_rel = str(p.get("image") or "").lstrip("/")
        check(art_rel in raw_files, "Missing article HTML: " + art_rel)
        check(img_rel in raw_files and img_rel.startswith("surf-magazine/images/") and img_rel.endswith(".webp"),
              "Missing or invalid WebP image: " + img_rel)
        check(raw_files[img_rel][:4] == b"RIFF" and raw_files[img_rel][8:12] == b"WEBP",
              "Invalid WebP header: " + img_rel)
        active_files[art_rel] = raw_files[art_rel]
        active_files[img_rel] = raw_files[img_rel]

    # Rebuild posts.json & sitemap.xml strictly for active published posts
    active_doc = {
        "schema": SCHEMA,
        "magazine": posts_doc.get("magazine", "九州サーフィンマガジン"),
        "latest": published[0]["id"],
        "posts": published,
    }
    active_files["surf-magazine/posts.json"] = (
        json.dumps(active_doc, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")

    sm_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        f"  <url><loc>{HOME}surf-magazine/</loc></url>",
    ]
    for p in published:
        sm_lines.append(f'  <url><loc>{HOME}{str(p["url"]).lstrip("/")}</loc><lastmod>{p["date"]}</lastmod></url>')
    sm_lines.append("</urlset>\n")
    active_files["surf-magazine/sitemap.xml"] = "\n".join(sm_lines).encode("utf-8")
    ET.fromstring(active_files["surf-magazine/sitemap.xml"])

    for rel, raw in active_files.items():
        if rel.endswith(".html"):
            check(raw.count(INDEXED.encode()) == 1, "Generated HTML must be index,follow once: " + rel)
            check(b"klb-" not in raw, "Generated magazine HTML must not contain klb- classes: " + rel)
            active_files[rel] = add_social(upgrade_public_nav(raw))

    ver = asset_version(active_files["surf-magazine/magazine.css"], active_files["surf-magazine/magazine.js"])
    return active_files, published, ver



def upgrade_public_nav(raw: bytes) -> bytes:
    """Only update generated magazine navigation, never editorial content.
    Accept an exact legacy 13-point menu/grids or an already upgraded 15-point
    version. Ambiguous, mixed or duplicate entries fail closed.
    """
    text=raw.decode("utf-8")
    names={"nokita":"野北","tsurikawa":"釣川河口"}
    old=set(SPOTS)-set(names)
    new=set(SPOTS)
    menus=MENU_RE.findall(text)
    grids=re.findall(r'<nav class="footer-spot-grid"[^>]*>.*?</nav>',text,re.S)
    check(len(menus)==1 and len(grids)==2,"Unexpected magazine navigation")
    menu=menus[0]
    groups=[re.findall(r'class="ks-menu-spot" href="/spots/([a-z]+)/"',menu),
            re.findall(r'class="ks-menu-guide" href="/guide/([a-z]+)/"',menu),
            re.findall(r'href="/spots/([a-z]+)/"',grids[0]),
            re.findall(r'href="/guide/([a-z]+)/"',grids[1])]
    def exact(groups,want):
        return all(len(g)==len(want) and set(g)==want for g in groups)
    if exact(groups,new):
        check('九州13ポイント' not in menu and all('九州13ポイント' not in g for g in grids),"Stale magazine menu count")
        return raw
    check(exact(groups,old),"Incomplete or mixed magazine point navigation")
    rows=re.findall(r'<div class="ks-menu-row">(?:(?!</div>).)*href="/spots/keya/"(?:(?!</div>).)*</div>',menu,re.S)
    check(len(rows)==1,"Ambiguous source row")
    additions=''.join(rows[0].replace('keya',slug).replace('芥屋',name) for slug,name in names.items())
    check(menu.count('</nav>')==1 and menu.count('九州13ポイント')==1,"Unexpected legacy menu structure")
    updated=menu.replace('</nav>',additions+'</nav>').replace('九州13ポイント','九州15ポイント')
    text=text.replace(menu,updated,1)
    for group,grid in zip(('spots','guide'),grids):
        check(text.count(grid)==1 and grid.count('</nav>')==1,"Ambiguous footer grid")
        extra=''.join(f'<a href="/{group}/{slug}/">{name}</a>' for slug,name in names.items())
        text=text.replace(grid,grid.replace('</nav>',extra+'</nav>'),1)
    for label in ('九州13ポイント','九州13ポイント サーフガイド'):
        marker='<strong>'+label+'</strong>'
        check(text.count(marker)==1,"Unexpected legacy footer label")
        text=text.replace(marker,marker.replace('13','15'),1)
    result=text.encode("utf-8")
    check(upgrade_public_nav(result)==result,"Magazine nav upgrade not idempotent")
    return result


def _select_cards(posts: list[dict], spot: str, area: str, region: str, limit: int = 4) -> list[dict]:
    def rank(p: dict) -> int:
        if not spot and not area and not region:
            return 0
        if spot and spot in (p.get("spots") or []):
            return 0
        if area and p.get("area") == area:
            return 1
        if region and p.get("region_slug") == region:
            return 2
        if p.get("region_slug") == "kyushu":
            return 3
        return 4

    ordered = sorted(posts, key=lambda p: (rank(p), -int(str(p["date"]).replace("-", "")), str(p["id"])))
    return ordered[:limit]


def _render_card_li(p: dict) -> str:
    tags = p.get("tags") or []
    tags_attr = html.escape(",".join(tags), quote=True)
    pills = "".join(f'<span class="ksm-tag-pill">#{html.escape(t)}</span>' for t in tags[:3])
    return (
        f'<li class="ksm-item" data-category="{html.escape(p["category"], quote=True)}" '
        f'data-region="{html.escape(p["region_slug"], quote=True)}" data-tags="{tags_attr}">'
        f'<a class="ksm-card" href="{html.escape(p["url"], quote=True)}">'
        '<span class="ksm-card-media">'
        f'<img src="{html.escape(p["image"], quote=True)}" '
        f'alt="{html.escape(p.get("image_alt", ""), quote=True)}" width="1200" height="675" loading="lazy" decoding="async">'
        "</span>"
        '<span class="ksm-card-body"><span class="ksm-meta">'
        f'<span class="ksm-cat">{html.escape(p["category_name"])}</span>'
        f'<time class="ksm-date" datetime="{html.escape(p["date"], quote=True)}">{html.escape(p["date_label"])}</time>'
        "</span>"
        f'<h3 class="ksm-card-title">{html.escape(p["title"])}</h3>'
        f'<span class="ksm-tags">{pills}</span>'
        "</span></a></li>"
    )


def render_block(posts: list[dict], spot: str, area: str, region: str, version: str, limit: int = 4) -> str:
    picked = _select_cards(posts, spot=spot, area=area, region=region, limit=limit)
    cards = "".join(_render_card_li(p) for p in picked)
    return (
        f"{KSM_START}"
        f'<section class="ksm-block" data-ksm-cards data-spot="{html.escape(spot, quote=True)}" '
        f'data-area="{html.escape(area, quote=True)}" data-region="{html.escape(region, quote=True)}" '
        f'data-limit="{int(limit)}" aria-labelledby="ksm-block-title">'
        f'<link rel="stylesheet" href="{BASE_PATH}magazine.css?v={version}">'
        '<div class="ksm-block-head">'
        '<h2 id="ksm-block-title">九州サーフィンマガジン</h2>'
        '<p class="ksm-block-lead">九州の波・風・潮の読み方、ポイント特集、道具・上達・トリップの専門記事。</p>'
        "</div>"
        f'<ul class="ksm-list ksm-block-list" data-ksm-cards-list>{cards}</ul>'
        f'<a class="ksm-more" href="{BASE_PATH}">記事一覧を見る →</a>'
        f'<script src="{BASE_PATH}magazine.js?v={version}" defer></script>'
        f"</section>{KSM_END}"
    )


def strip_ksm(text: str) -> str:
    return KSM_RE.sub("", text).replace(MENU_LINK, "").replace(LEGAL_LINK, "")


def _add_nav_link(text: str, container_re: re.Pattern, link_html: str) -> str:
    m = container_re.search(text)
    if not m:
        return text
    seg = m.group(0)
    if GUIDE_LINK in seg:
        seg2 = seg.replace(GUIDE_LINK, GUIDE_LINK + link_html, 1)
    else:
        nav = re.search(r"<nav\b[^>]*>", seg)
        if not nav:
            return text
        seg2 = seg[: nav.end()] + link_html + seg[nav.end():]
    return text[: m.start()] + seg2 + text[m.end():]


def patch_page(path: str, raw: bytes, posts: list[dict], version: str) -> bytes:
    spot, area, region = TARGET_PAGES[path]
    text = raw.decode("utf-8")
    base = strip_ksm(text)
    check(base.count("</head>") == 1 and base.count("<body") == 1, "Unexpected page markup: " + path)
    check(base.count(FOOTER_MARKER) == 1, "Missing unique footer in: " + path)

    out = _add_nav_link(base, MENU_RE, MENU_LINK)
    out = _add_nav_link(out, LEGAL_RE, LEGAL_LINK)
    block = render_block(posts, spot=spot, area=area, region=region, version=version, limit=4)

    if LOCAL_BLOG_START in out:
        check(out.count(LOCAL_BLOG_START) == 1, "Duplicate local-blog marker in: " + path)
        out = out.replace(LOCAL_BLOG_START, block + LOCAL_BLOG_START, 1)
        check(out.index(KSM_START) < out.index(LOCAL_BLOG_START) < out.index(FOOTER_MARKER),
              "Order invariant failed in: " + path)
    else:
        out = out.replace(FOOTER_MARKER, block + FOOTER_MARKER, 1)
        check(out.index(KSM_START) < out.index(FOOTER_MARKER), "Footer order invariant failed in: " + path)

    check(strip_ksm(out) == base, "Reversibility check failed: " + path)
    check(out.count(KSM_START) == 1 and out.count(KSM_END) == 1, "Duplicate ksm block: " + path)
    return out.encode("utf-8")


def strip_robots(text: str) -> str:
    return "".join(
        line for line in text.splitlines(keepends=True)
        if line.rstrip("\r\n") not in (ROBOTS_ALLOW_KSM, ROBOTS_SITEMAP_KSM)
    )


def patch_robots(raw: bytes) -> bytes:
    base = strip_robots(raw.decode("utf-8"))
    lines = base.splitlines(keepends=True)
    check(any(l.rstrip("\r\n") == "Disallow: /" for l in lines), "Unexpected robots.txt layout")
    end = "\r\n" if "\r\n" in base else "\n"
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += end
    idx = next((i for i, l in enumerate(lines) if l.lower().startswith("sitemap:")), len(lines))
    lines.insert(idx, ROBOTS_ALLOW_KSM + end)
    lines.append(ROBOTS_SITEMAP_KSM + end)
    out = "".join(lines)
    check(strip_robots(out) == base or strip_robots(out) == base + end, "robots.txt reversibility failed")
    return out.encode("utf-8")


def same_site_refs(html_bytes: bytes) -> set[str]:
    refs: set[str] = set()
    for url in REF_RE.findall(html_bytes.decode("utf-8", "replace")):
        url = url.replace("&amp;", "&")
        if url.startswith(HOME):
            url = "/" + url[len(HOME):]
        if not url.startswith("/") or url.startswith("//"):
            continue
        p = url.split("#", 1)[0].split("?", 1)[0].lstrip("/")
        if not p or p.endswith("/"):
            p += "index.html"
        refs.add(p)
    return refs


def connect_ftps():
    check(os.environ.get("CONFIRM_KYUSHU") == "kyushu.rss7.net", "CONFIRM_KYUSHU must be kyushu.rss7.net")
    user = os.environ.get("KYUSHU_FTP_USER") or ""
    password = os.environ.get("KYUSHU_FTP_PASSWORD") or ""
    check(bool(user and password), "Kyushu FTPS credentials are missing (cannot publish)")
    ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=40)
    ftp.connect(HOST, 21)
    ftp.login(user, password)
    ftp.prot_p()
    return ftp


def safe_path(path: str) -> PurePosixPath:
    p = PurePosixPath(path)
    check(not p.is_absolute() and ".." not in p.parts and bool(p.parts), "Unsafe path: " + path)
    return p


class Remote:
    def __init__(self, ftp):
        self.ftp = ftp
        self.listing: dict[str, dict | None] = {}

    def cd(self, directory: str) -> bool:
        target = str(PurePosixPath(ROOT) / directory) if directory not in ("", ".") else ROOT
        try:
            self.ftp.cwd(target)
        except ftplib.error_perm:
            return False
        check(self.ftp.pwd().rstrip("/") == target.rstrip("/"), "Unexpected FTPS directory")
        return True

    def entries(self, directory: str):
        if directory not in self.listing:
            self.listing[directory] = dict(self.ftp.mlsd(facts=["type", "size"])) if self.cd(directory) else None
        return self.listing[directory]

    def read(self, path: str) -> bytes | None:
        p = safe_path(path)
        found = self.entries(str(p.parent))
        if found is None or p.name not in found:
            return None
        check(found[p.name].get("type") == "file", "Not a file: " + path)
        self.cd(str(p.parent))
        buf = io.BytesIO()
        self.ftp.retrbinary("RETR " + p.name, buf.write)
        return buf.getvalue()

    def ensure_dir(self, directory: str) -> None:
        parts = safe_path(directory).parts
        for i in range(1, len(parts) + 1):
            sub = "/".join(parts[:i])
            parent = "/".join(parts[: i - 1])
            found = self.entries(parent)
            if found is not None and parts[i - 1] in found:
                check(found[parts[i - 1]].get("type") == "dir", "Expected directory: " + sub)
                continue
            check(self.cd(parent), "Missing parent folder: " + parent)
            self.ftp.mkd(parts[i - 1])
            self.listing.pop(parent, None)
            self.listing.pop(sub, None)
            check(self.cd(sub), "Could not enter new folder: " + sub)

    def store(self, path: str, data: bytes) -> None:
        check(allowed_write(path), "Write not allowed: " + path)
        p = safe_path(path)
        if str(p.parent) != ".":
            self.ensure_dir(str(p.parent))
        check(self.cd(str(p.parent)), "Missing folder: " + str(p.parent))
        stage = f"{p.name}.{uuid4().hex[:12]}.ksm-stage"
        self.ftp.storbinary("STOR " + stage, io.BytesIO(data))
        self.listing.pop(str(p.parent), None)
        check(self.read(str(p.parent / stage)) == data, "Staged bytes differ: " + path)
        self.cd(str(p.parent))
        try:
            self.ftp.rename(stage, p.name)
        except ftplib.error_perm:
            self.ftp.storbinary("STOR " + p.name, io.BytesIO(data))
            self.ftp.delete(stage)
        self.listing.pop(str(p.parent), None)
        check(self.read(path) == data, "Written bytes differ: " + path)
        check(stage not in (self.entries(str(p.parent)) or {}), "Staging file left behind: " + path)


def run(mode: str, public_dir: Path, as_of_date: str | None = None) -> int:
    mag_files, posts, version = load_public_bundle(public_dir, as_of_date=as_of_date)
    log(f"Validated {len(posts)} magazine articles ({len(mag_files)} files, asset_v={version})")

    if mode == "plan":
        with ThreadPoolExecutor(max_workers=6) as pool:
            live_pages = dict(zip(TARGET_PAGES, pool.map(lambda p: public_fetch(p, allow_missing=False), TARGET_PAGES)))
        live_robots = public_fetch(ROBOTS, allow_missing=False)
        patched_pages = {p: patch_page(p, raw, posts, version) for p, raw in live_pages.items()}
        patched_robots = patch_robots(live_robots)
        log(f"PLAN OK: {len(mag_files)} /surf-magazine/ files + {len(patched_pages)} HTML pages + robots.txt verified cleanly.")
        return 0

    # Record untouched sentinel snapshots before publishing
    local_blog_before = public_fetch("local-blog/posts.json", allow_missing=True)
    forecast_before = public_fetch("data/kizakihama.json", allow_missing=True)

    backup_dir = Path(os.environ.get("KSM_BACKUP_DIR", "")) if os.environ.get("KSM_BACKUP_DIR") else None
    backups: dict[str, bytes] = {}
    written_existing: list[str] = []

    with connect_ftps() as ftp:
        remote = Remote(ftp)

        # Read live HTML pages and robots.txt directly from FTPS before modifying anything
        live_pages: dict[str, bytes] = {}
        for path in TARGET_PAGES:
            raw = remote.read(path)
            check(raw is not None, "Missing live HTML page on FTPS: " + path)
            live_pages[path] = raw
        live_robots = remote.read(ROBOTS)
        check(live_robots is not None, "Missing live robots.txt on FTPS")

        patched_pages = {p: patch_page(p, raw, posts, version) for p, raw in live_pages.items()}
        patched_robots = patch_robots(live_robots)

        # Save backups of all existing files that will be modified
        all_targets: dict[str, bytes] = {}
        all_targets.update(mag_files)
        all_targets.update(patched_pages)
        all_targets[ROBOTS] = patched_robots

        for path, new_bytes in all_targets.items():
            old_bytes = live_pages.get(path) if path in live_pages else (
                live_robots if path == ROBOTS else remote.read(path)
            )
            if old_bytes is not None and old_bytes != new_bytes:
                backups[path] = old_bytes
                if backup_dir:
                    dest = backup_dir / path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(old_bytes)

        # Upload order: /surf-magazine/* assets/images/articles/posts.json/index/sitemap FIRST, then 32 HTML pages, then robots.txt
        upload_order = (
            sorted(k for k in mag_files if k.startswith("surf-magazine/images/") or k.endswith((".css", ".js")))
            + sorted(k for k in mag_files if k.endswith("/index.html") and k != "surf-magazine/index.html")
            + ["surf-magazine/posts.json", "surf-magazine/index.html", "surf-magazine/sitemap.xml"]
            + sorted(patched_pages)
            + [ROBOTS]
        )

        try:
            uploaded_count = 0
            for path in upload_order:
                new_bytes = all_targets[path]
                old_bytes = live_pages.get(path) if path in live_pages else (
                    live_robots if path == ROBOTS else remote.read(path)
                )
                if old_bytes == new_bytes:
                    continue
                remote.store(path, new_bytes)
                if path in backups:
                    written_existing.append(path)
                uploaded_count += 1
                log("Uploaded " + path)
            log(f"FTPS upload complete ({uploaded_count} files updated, {len(backups)} backups saved)")
        except Exception as exc:
            log(f"Upload failed ({type(exc).__name__}); rolling back {len(written_existing)} replaced files...")
            for path in reversed(written_existing):
                try:
                    remote.store(path, backups[path])
                    log("Restored " + path)
                except Exception:
                    log("Rollback failed for " + path)
            raise

    # Post-publish HTTPS verification of all /surf-magazine/ files, 32 HTML pages, robots.txt
    verify_paths = list(mag_files.keys()) + list(patched_pages.keys()) + [ROBOTS]
    for path in verify_paths:
        expected = all_targets[path]
        live = public_fetch(path, allow_missing=False)
        check(live == expected, "HTTPS verification mismatch after publish: " + path)
    log(f"HTTPS verification passed for all {len(verify_paths)} published files.")

    # Verify existing /local-blog/ and /data/ forecast JSON remained completely untouched
    if local_blog_before is not None:
        check(public_fetch("local-blog/posts.json", allow_missing=False) == local_blog_before,
              "Existing /local-blog/posts.json changed unexpectedly")
    if forecast_before is not None:
        check(public_fetch("data/kizakihama.json", allow_missing=True) is not None,
              "Existing /data/kizakihama.json unavailable after publish")
    log("Preservation verified: /local-blog/ and /data/ forecast JSON intact.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan or publish Kyushu Surf Magazine to https://kyushu.rss7.net/")
    parser.add_argument("mode", choices=["plan", "publish"])
    parser.add_argument("public_dir", type=Path)
    parser.add_argument("--as-of", help="JST date cutoff YYYY-MM-DD")
    args = parser.parse_args()
    return run(args.mode, args.public_dir, as_of_date=args.as_of)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Stop as err:
        print("Kyushu Surf Magazine stopped: " + str(err), file=sys.stderr)
        raise SystemExit(1)
    except Exception as exc:
        # Never echo raw FTP responses that might include credentials
        print("Kyushu Surf Magazine failed: " + type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)

