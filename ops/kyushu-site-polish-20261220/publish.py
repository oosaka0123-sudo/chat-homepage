"""Atomic, idempotent site-wide polish publisher for Kyushu Surfer KS.

Applies the remaining audit fixes (#18/#19/#20) on https://kyushu.rss7.net/:
1. /robots.txt: ensure Allow: /assets/ so all rendering CSS/JS/images and ?v=...
   query URLs are crawlable while preserving Disallow: /, Allow: /local-blog/,
   Allow: /surf-magazine/, and both Sitemap: lines.
2. <meta name="description"> on all 33 main pages missing it (unique Japanese copy).
3. OGP / Twitter Card tags (og:title, og:description, og:url, og:type, og:image,
   twitter:card) on all 34 target pages (including /blog/) without duplicates.
4. Header & footer unification across all 34 target pages:
   - <details class="menu"><nav aria-label="サイトメニュー"> with all 16 links in
     canonical order (サーフガイド -> サーフィンマガジン -> 地域ブログ -> 13 spots),
     preserving aria-current="page" on active spot pages.
   - Footer nav.legal unified to all 7 root-relative links.
   - Copyright unified to "KYUSHU SURFER KS" (removes " · 開発プレビュー" on /app/).
   - Duplicate footer <div class="ks-share" ...>...</div> removed on main pages.
   - /blog/ upgraded with brand-mark logo, header share button, hairline 3-bar menu,
     ks-header-share-20261220.css/.js, both 13-spot footer grids, 7 legal links, and copyright.
   - Preserves <!--ks-surf-magazine-->...<!--/ks-surf-magazine--> and
     <!--ks-local-blog-cards-->...<!--/ks-local-blog-cards--> byte-for-byte.
5. /assets/ks-header-share-20261220.css: 44x44px mobile touch targets on
   .ks-share-icon-btn and .ks-header-actions .menu summary (no <=520px shrinking).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import html as html_lib
import io
import os
from pathlib import Path, PurePosixPath
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from uuid import uuid4

BASE_URL = "https://kyushu.rss7.net"
FTP_HOST = "ftp.lolipop.jp"
FTP_ROOT = "/kyushu"
OG_IMAGE = f"{BASE_URL}/assets/ks-app-512.png"

SPOTS: tuple[tuple[str, str, str], ...] = (
    ("kizakihama", "木崎浜", "宮崎県宮崎市"),
    ("okuragahama", "お倉ヶ浜", "宮崎県日向市"),
    ("keya", "芥屋", "福岡県糸島市"),
    ("aoshima", "青島", "宮崎県宮崎市"),
    ("eguchihama", "江口浜", "鹿児島県日置市"),
    ("koigaura", "恋ヶ浦", "宮崎県串間市"),
    ("kanegahama", "金ヶ浜", "宮崎県日向市"),
    ("hitotsuba", "一ツ葉", "宮崎県宮崎市"),
    ("hatsu", "波津漁港", "福岡県岡垣町"),
    ("ikuragahama", "伊倉ヶ浜", "宮崎県川南町"),
    ("mitoma", "三苫", "福岡県福岡市東区"),
    ("tategami", "立神", "佐賀県唐津市"),
    ("umegahama", "梅ヶ浜", "宮崎県日南市"),
)
SPOT_SLUGS = tuple(s for s, _, _ in SPOTS)

MAIN_TARGETS = frozenset(
    ["index.html", "guide/index.html"]
    + [f"spots/{s}/index.html" for s in SPOT_SLUGS]
    + [f"guide/{s}/index.html" for s in SPOT_SLUGS]
    + [f"{p}/index.html" for p in ("about", "privacy", "contact", "contact/thanks", "app")]
)
TARGETS = MAIN_TARGETS | frozenset({"blog/index.html"})
ROBOTS_PATH = "robots.txt"
HEADER_CSS_PATH = "assets/ks-header-share-20261220.css"
ALLOWED = TARGETS | frozenset({ROBOTS_PATH, HEADER_CSS_PATH})

DESCRIPTIONS: dict[str, str] = {
    "index.html": (
        "宮崎・福岡・佐賀・鹿児島の主要13サーフポイントの波高・周期・風・潮汐を1画面で比較。"
        "九州サーファーKSは10日間の沖合モデル予報と現地ガイドをまとめた波情報サイトです。"
    ),
    "guide/index.html": (
        "九州13サーフポイントの駐車場・トイレ・シャワー・アクセス・周辺設備をまとめたサーフィンガイド一覧。"
        "宮崎・福岡・佐賀・鹿児島の各ポイント特徴を出発前に確認できます。"
    ),
    "about/index.html": (
        "九州サーファーKSのサイト概要とデータの見方をご案内。"
        "沖合モデル予報の更新仕組み、掲載13ポイントの選定方針、安全確認に関する注意事項をまとめています。"
    ),
    "privacy/index.html": (
        "九州サーファーKSのプライバシーポリシー。"
        "アクセス情報・お問い合わせ内容の取り扱い、外部サービスの利用、個人情報の保護方針についてご案内します。"
    ),
    "contact/index.html": (
        "九州サーファーKSへのお問い合わせページ。"
        "掲載情報の修正依頼、ご意見・ご要望、不具合報告などはこちらからご連絡いただけます。"
    ),
    "contact/thanks/index.html": (
        "九州サーファーKSへのお問い合わせ送信完了画面。"
        "ご連絡いただきありがとうございます。内容を確認のうえ順次対応いたします。"
    ),
    "app/index.html": (
        "九州サーファーKSをスマートフォンのホーム画面にアプリとして追加する手順をご案内。"
        "iPhone（Safari）やAndroid（Chrome）から九州13地点の波情報へ素早くアクセスできます。"
    ),
}
for _slug, _name, _area in SPOTS:
    DESCRIPTIONS[f"spots/{_slug}/index.html"] = (
        f"{_area}・{_name}の波情報。沖合モデルによる波高・周期・うねりの向き・風速・風向・潮汐グラフと"
        f"10日間の予報を確認でき、入水前の海況チェックに役立ちます。"
    )
    DESCRIPTIONS[f"guide/{_slug}/index.html"] = (
        f"{_area}・{_name}のサーフィンガイド。駐車場・シャワー・トイレ・アクセス情報や"
        f"周辺環境のポイントをまとめており、初めて訪れる際の事前確認に便利です。"
    )

assert len(DESCRIPTIONS) == len(MAIN_TARGETS)
assert len(set(DESCRIPTIONS.values())) == len(DESCRIPTIONS), "Duplicate descriptions defined"

HEAD_SHARE_ASSETS = (
    '<link rel="stylesheet" href="/assets/ks-header-share-20261220.css">'
    '<script type="module" src="/assets/ks-header-share-20261220.js"></script>'
)
SHARE_BTN_HTML = (
    '<div class="ks-header-actions" data-header-share>'
    '<button class="ks-share-icon-btn" type="button" data-header-share-button '
    'aria-label="このページを共有" title="共有">'
    '<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="18" cy="5.5" r="2.2"/><circle cx="6" cy="12" r="2.2"/><circle cx="18" cy="18.5" r="2.2"/>'
    '<line x1="7.9" y1="10.9" x2="16.1" y2="6.6"/><line x1="7.9" y1="13.1" x2="16.1" y2="17.4"/>'
    '</svg></button>'
    '<span class="ks-share-toast" data-header-share-status role="status" aria-live="polite" hidden></span>'
)
MENU_SUMMARY_HTML = (
    '<details class="menu"><summary aria-label="メニューを開く" title="メニュー">'
    '<span class="ks-ham" aria-hidden="true"><span></span><span></span><span></span></span></summary>'
)
CANONICAL_LEGAL_NAV = (
    '<nav class="legal">'
    '<a href="/guide/">サーフガイド</a>'
    '<a href="/surf-magazine/" data-ks-surf-magazine-legal>サーフィンマガジン</a>'
    '<a href="/local-blog/" data-ks-local-blog-legal>地域ブログ</a>'
    '<a href="/about/">サイト概要</a>'
    '<a href="/privacy/">プライバシーポリシー</a>'
    '<a href="/contact/">お問い合わせ</a>'
    '<a href="/app/">アプリとして追加</a>'
    '</nav>'
)
CANONICAL_FOOTER_SPOT_GRIDS = (
    '<div class="footer-spot-nav"><strong>九州13ポイント</strong>'
    '<nav class="footer-spot-grid">'
    + "".join(f'<a href="/spots/{s}/">{n}</a>' for s, n, _ in SPOTS)
    + '</nav></div>'
    '<div class="footer-spot-nav"><strong>九州13ポイント サーフガイド</strong>'
    '<nav class="footer-spot-grid" aria-label="各ポイントのサーフガイド">'
    + "".join(f'<a href="/guide/{s}/">{n}</a>' for s, n, _ in SPOTS)
    + '</nav></div>'
)
CANONICAL_COPYRIGHT = "<span>KYUSHU SURFER KS</span>"
CANONICAL_BLOG_FOOTER = (
    '<footer class="site-footer">'
    + CANONICAL_FOOTER_SPOT_GRIDS
    + CANONICAL_LEGAL_NAV
    + CANONICAL_COPYRIGHT
    + '</footer>'
)

ROBOTS_ALLOW_ASSETS = "Allow: /assets/"
HEADER_CSS_CANONICAL = (
    "/* Refined borderless 3-node share button and hairline rounded-square hamburger menu. */\n"
    ".ks-header-actions{display:inline-flex;align-items:center;gap:6px;position:relative;flex-shrink:0}\n"
    ".ks-share-icon-btn{display:inline-flex;align-items:center;justify-content:center;"
    "min-width:44px;min-height:44px;width:44px;height:44px;padding:0;border:0;border-radius:6px;"
    "background:transparent;color:rgba(244,239,230,.74);cursor:pointer;"
    "transition:color .18s ease,transform .15s ease}\n"
    ".ks-share-icon-btn:hover{color:#f4efe6;transform:translateY(-1px)}\n"
    ".ks-share-icon-btn:focus-visible,.ks-header-actions .menu summary:focus-visible{"
    "outline:2px solid #f45d43;outline-offset:2px}\n"
    ".ks-share-icon-btn[disabled]{opacity:.55;cursor:wait}\n"
    ".ks-share-toast{position:absolute;right:0;top:calc(100% + 8px);z-index:20;"
    "padding:6px 12px;border:1px solid rgba(244,93,67,.55);border-radius:999px;"
    "background:rgba(9,36,50,.96);color:#f4efe6;font:12px/1.3 system-ui,sans-serif;"
    "white-space:nowrap;box-shadow:0 8px 24px rgba(0,0,0,.4)}\n"
    ".ks-share-toast[hidden]{display:none}\n"
    ".ks-header-actions .menu summary{list-style:none;display:inline-flex;align-items:center;"
    "justify-content:center;min-width:44px;min-height:44px;width:44px;height:44px;padding:0;"
    "border:1px solid rgba(172,207,222,.34);border-radius:7px;background:rgba(8,30,42,.35);"
    "color:#f4efe6;cursor:pointer;transition:border-color .2s ease,background-color .2s ease}\n"
    ".ks-header-actions .menu summary::-webkit-details-marker{display:none}\n"
    ".ks-header-actions .menu summary:hover{border-color:rgba(244,239,230,.65);"
    "background:rgba(172,207,222,.08)}\n"
    ".ks-header-actions .menu[open] summary{border-color:rgba(244,93,67,.78);color:#f45d43;background:rgba(244,93,67,.08)}\n"
    ".ks-header-actions .menu[open] .ks-ham span:nth-child(1){transform:translateY(6.5px) rotate(45deg)}\n"
    ".ks-header-actions .menu[open] .ks-ham span:nth-child(2){opacity:0}\n"
    ".ks-header-actions .menu[open] .ks-ham span:nth-child(3){transform:translateY(-6.5px) rotate(-45deg)}\n"
    ".ks-header-actions .menu nav{position:fixed;top:68px;left:0;right:0;bottom:0;width:100%;max-width:none;"
    "overflow-y:auto;display:flex;flex-direction:column;gap:8px;padding:14px 16px 36px;"
    "background:rgba(6,22,32,.98);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);"
    "border:0;border-top:1px solid rgba(172,207,222,.2);border-radius:0;z-index:60;box-sizing:border-box}\n"
    "@media(min-width:760px){.ks-header-actions .menu nav{position:absolute;top:calc(100% + 8px);"
    "left:auto;right:0;bottom:auto;width:410px;max-height:calc(100vh - 110px);padding:14px;"
    "border:1px solid rgba(172,207,222,.26);border-radius:12px;box-shadow:0 22px 48px rgba(2,10,16,.65)}}\n"
    ".ks-header-actions .ks-menu-top{display:flex;flex-direction:column;gap:8px;padding-bottom:12px;"
    "margin-bottom:4px;border-bottom:1px solid rgba(172,207,222,.16)}\n"
    ".ks-header-actions .ks-menu-top a{display:flex;align-items:center;justify-content:space-between;"
    "min-height:46px;padding:0 14px;border:1px solid rgba(244,93,67,.35);border-radius:8px;"
    "background:rgba(244,93,67,.09);color:#f4efe6;font:500 14px/1.2 system-ui,-apple-system,sans-serif;"
    "text-decoration:none;white-space:nowrap;transition:border-color .16s ease,background-color .16s ease}\n"
    ".ks-header-actions .ks-menu-top a::after{content:\"›\";color:#f45d43;font-size:18px;line-height:1}\n"
    ".ks-header-actions .ks-menu-top a:hover{border-color:rgba(244,93,67,.72);background:rgba(244,93,67,.18)}\n"
    ".ks-header-actions .ks-menu-label{margin:4px 2px 2px;color:#8fb5c4;"
    "font:500 11px/1.3 system-ui,-apple-system,sans-serif;letter-spacing:.12em}\n"
    ".ks-header-actions .ks-menu-row{display:flex;align-items:center;gap:8px;min-height:50px;"
    "padding:5px 10px 5px 12px;border:1px solid rgba(172,207,222,.16);border-radius:8px;"
    "background:rgba(10,41,55,.45);transition:border-color .16s ease,background-color .16s ease}\n"
    ".ks-header-actions .ks-menu-row:hover{border-color:rgba(172,207,222,.38);background:rgba(16,52,68,.55)}\n"
    ".ks-header-actions .ks-menu-row.is-active{border-color:rgba(244,93,67,.8);background:rgba(244,93,67,.12)}\n"
    ".ks-header-actions .ks-menu-wave{width:18px;height:18px;color:#f45d43;flex-shrink:0}\n"
    ".ks-header-actions .ks-menu-spot{flex:1;min-width:0;display:flex;align-items:center;min-height:40px;"
    "color:#f4efe6;font:400 14.5px/1.3 system-ui,-apple-system,sans-serif;text-decoration:none;"
    "white-space:nowrap;overflow:hidden;text-overflow:ellipsis}\n"
    ".ks-header-actions .ks-menu-row.is-active .ks-menu-spot{color:#f45d43;font-weight:600}\n"
    ".ks-header-actions .ks-menu-guide{display:inline-flex;align-items:center;justify-content:center;"
    "min-width:62px;min-height:32px;padding:0 10px;border:1px solid rgba(244,93,67,.65);border-radius:5px;"
    "background:transparent;color:#f45d43;font:600 11px/1 system-ui,-apple-system,sans-serif;"
    "letter-spacing:.08em;text-decoration:none;flex-shrink:0;transition:background-color .16s ease,color .16s ease}\n"
    ".ks-header-actions .ks-menu-guide:hover,.ks-header-actions .ks-menu-row.is-active .ks-menu-guide,"
    ".ks-header-actions .ks-menu-guide[aria-current=\"page\"]{background:#f45d43;border-color:#f45d43;color:#082331}\n"
    ".ks-ham{display:inline-flex;flex-direction:column;justify-content:center;gap:5px;width:18px;height:18px}\n"
    ".ks-ham span{display:block;width:18px;height:1.5px;border-radius:1px;background:currentColor;transition:transform .2s ease,opacity .16s ease}\n"
    "@media(max-width:520px){.ks-header-actions{gap:4px}}\n"
).encode("utf-8")

TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
CANONICAL_RE = re.compile(r'<link\s+rel="canonical"\s+href="([^"]+)"', re.I)
META_DESC_RE = re.compile(r'<meta\s+name="description"\s+content="([^"]*)"[^>]*>', re.I)
DETAILS_MENU_RE = re.compile(r'<details class="menu">.*?</details>', re.S)
LEGAL_NAV_RE = re.compile(r'<nav class="legal">.*?</nav>', re.S)
KS_SHARE_DIV_RE = re.compile(r'<div class="ks-share"[^>]*>.*?</div>', re.S)
PREVIEW_COPY_RE = re.compile(r"<span>KYUSHU SURFER KS · 開発プレビュー</span>")
FOOTER_RE = re.compile(r'<footer class="site-footer">.*?</footer>', re.S)
HEADER_RE = re.compile(r'<header class="site-header">.*?</header>', re.S)
MAG_BLOCK_RE = re.compile(r"<!--ks-surf-magazine-->.*?<!--/ks-surf-magazine-->", re.S)
BLOG_BLOCK_RE = re.compile(r"<!--ks-local-blog-cards-->.*?<!--/ks-local-blog-cards-->", re.S)


class Stop(RuntimeError):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise Stop(msg)


WAVE_ICON_SVG = (
    '<svg class="ks-menu-wave" aria-hidden="true" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round">'
    '<path d="M3 8c2-2 4-2 6 0s4 2 6 0 4-2 6 0"/>'
    '<path d="M3 12c2-2 4-2 6 0s4 2 6 0 4-2 6 0"/>'
    '<path d="M3 16c2-2 4-2 6 0s4 2 6 0 4-2 6 0"/>'
    '</svg>'
)


def _short_pref(area: str) -> str:
    for p in ("鹿児島", "宮崎", "福岡", "佐賀"):
        if area.startswith(p):
            return p
    return area


def build_menu_html(path: str) -> str:
    active_spot = None
    active_guide = None
    if path.startswith("spots/") and path.endswith("/index.html"):
        active_spot = path.split("/", 2)[1]
    elif path.startswith("guide/") and path.endswith("/index.html"):
        parts = path.split("/")
        if len(parts) == 3:
            active_guide = parts[1]
    top_links = (
        '<div class="ks-menu-top">'
        '<a href="/guide/">サーフガイド</a>'
        '<a href="/surf-magazine/" data-ks-surf-magazine-link>サーフィンマガジン</a>'
        '<a href="/local-blog/" data-ks-local-blog-link>地域ブログ</a>'
        '</div>'
    )
    rows = []
    for slug, name, area in SPOTS:
        is_cur_spot = slug == active_spot
        is_cur_guide = slug == active_guide
        row_cls = "ks-menu-row is-active" if (is_cur_spot or is_cur_guide) else "ks-menu-row"
        spot_cur = ' aria-current="page"' if is_cur_spot else ""
        guide_cur = ' aria-current="page"' if is_cur_guide else ""
        pref = _short_pref(area)
        rows.append(
            f'<div class="{row_cls}">{WAVE_ICON_SVG}'
            f'<a class="ks-menu-spot" href="/spots/{slug}/"{spot_cur}>{name}（{pref}）</a>'
            f'<a class="ks-menu-guide" href="/guide/{slug}/"{guide_cur}>GUIDE</a></div>'
        )
    return (
        MENU_SUMMARY_HTML
        + '<nav aria-label="サイトメニュー">'
        + top_links
        + '<p class="ks-menu-label">九州13ポイント</p>'
        + "".join(rows)
        + '</nav></details>'
    )


def build_canonical_blog_header() -> str:
    return (
        '<header class="site-header">'
        '<a class="brand" href="/">'
        '<img class="brand-mark" src="/assets/ks-logo-20261202.png" width="54" height="36" '
        'alt="KS" style="display:block;object-fit:contain;align-self:center">'
        '<span class="brand-copy">KYUSHU SURFER</span>'
        '</a>'
        + SHARE_BTN_HTML
        + build_menu_html("blog/index.html")
        + '</div></header>'
    )


def patch_robots(raw: bytes) -> bytes:
    text = raw.decode("utf-8")
    check("Disallow: /" in text, "robots.txt missing Disallow: /")
    check("Allow: /local-blog/" in text, "robots.txt missing Allow: /local-blog/")
    check("Allow: /surf-magazine/" in text, "robots.txt missing Allow: /surf-magazine/")
    check("Sitemap: https://kyushu.rss7.net/sitemap.xml" in text, "robots.txt missing main sitemap")
    check("Sitemap: https://kyushu.rss7.net/surf-magazine/sitemap.xml" in text, "robots.txt missing magazine sitemap")
    lines = text.splitlines()
    if ROBOTS_ALLOW_ASSETS in lines:
        return raw
    insert_at = None
    for i, line in enumerate(lines):
        if line.strip() == "Allow: /local-blog/":
            insert_at = i
            break
    check(insert_at is not None, "robots.txt anchor Allow: /local-blog/ not found")
    lines.insert(insert_at, ROBOTS_ALLOW_ASSETS)
    out = ("\n".join(lines) + ("\n" if text.endswith("\n") else "")).encode("utf-8")
    return out


def patch_header_css(_raw: bytes) -> bytes:
    # Verify our canonical CSS preserves required accessibility and tap target rules.
    text = HEADER_CSS_CANONICAL.decode("utf-8")
    check("min-width:44px;min-height:44px;width:44px;height:44px" in text, "CSS missing 44px targets")
    check("list-style:none" in text and "::-webkit-details-marker{display:none}" in text, "CSS missing summary reset")
    check("width:32px" not in text and "width:36px" not in text, "CSS shrinks below 44px")
    return HEADER_CSS_CANONICAL


def _extract_head_fields(path: str, text: str) -> tuple[str, str, str]:
    title_m = TITLE_RE.search(text)
    check(title_m is not None, f"Missing <title> in {path}")
    title = html_lib.unescape(title_m.group(1).strip())
    canon_m = CANONICAL_RE.search(text)
    if canon_m:
        canon_url = canon_m.group(1).strip()
    else:
        canon_url = BASE_URL + "/" + ("" if path == "index.html" else path.removesuffix("index.html"))
    desc_m = META_DESC_RE.search(text)
    if desc_m:
        desc = html_lib.unescape(desc_m.group(1).strip())
    else:
        check(path in DESCRIPTIONS, f"No description defined for {path}")
        desc = DESCRIPTIONS[path]
    return title, desc, canon_url


def _inject_meta_tags(path: str, text: str) -> str:
    check(text.count("</head>") == 1, f"Expected single </head> in {path}")
    title, desc, canon_url = _extract_head_fields(path, text)
    esc_title = html_lib.escape(title, quote=True)
    esc_desc = html_lib.escape(desc, quote=True)
    esc_url = html_lib.escape(canon_url, quote=True)
    tags: list[str] = []
    if not META_DESC_RE.search(text):
        tags.append(f'<meta name="description" content="{esc_desc}">')
    if 'property="og:title"' not in text:
        tags.append(f'<meta property="og:title" content="{esc_title}">')
    if 'property="og:description"' not in text:
        tags.append(f'<meta property="og:description" content="{esc_desc}">')
    if 'property="og:url"' not in text:
        tags.append(f'<meta property="og:url" content="{esc_url}">')
    if 'property="og:type"' not in text:
        tags.append('<meta property="og:type" content="website">')
    if 'property="og:image"' not in text:
        tags.append(f'<meta property="og:image" content="{OG_IMAGE}">')
    if 'name="twitter:card"' not in text:
        tags.append('<meta name="twitter:card" content="summary">')
    if path == "blog/index.html" and "ks-header-share-20261220.css" not in text:
        tags.append(HEAD_SHARE_ASSETS)
    if not tags:
        return text
    return text.replace("</head>", "".join(tags) + "</head>", 1)


def patch_html(path: str, raw: bytes) -> bytes:
    check(path in TARGETS, f"Disallowed target path: {path}")
    text = raw.decode("utf-8")
    mag_before = MAG_BLOCK_RE.findall(text)
    blog_before = BLOG_BLOCK_RE.findall(text)

    out = _inject_meta_tags(path, text)

    if path == "blog/index.html":
        check(len(HEADER_RE.findall(out)) == 1, "Expected single header in blog/index.html")
        check(len(FOOTER_RE.findall(out)) == 1, "Expected single footer in blog/index.html")
        out = HEADER_RE.sub(lambda _: build_canonical_blog_header(), out, count=1)
        out = FOOTER_RE.sub(lambda _: CANONICAL_BLOG_FOOTER, out, count=1)
    else:
        check(len(DETAILS_MENU_RE.findall(out)) == 1, f"Expected single <details class=\"menu\"> in {path}")
        menu_html = build_menu_html(path)
        out = DETAILS_MENU_RE.sub(lambda _: menu_html, out, count=1)
        check(len(LEGAL_NAV_RE.findall(out)) == 1, f"Expected single <nav class=\"legal\"> in {path}")
        out = LEGAL_NAV_RE.sub(lambda _: CANONICAL_LEGAL_NAV, out, count=1)
        out = KS_SHARE_DIV_RE.sub("", out)
        out = PREVIEW_COPY_RE.sub(CANONICAL_COPYRIGHT, out)

    # Assert strict preservation of editorial & local-blog blocks byte-for-byte.
    check(MAG_BLOCK_RE.findall(out) == mag_before, f"Surf magazine block altered in {path}")
    check(BLOG_BLOCK_RE.findall(out) == blog_before, f"Local blog cards block altered in {path}")
    # Assert no duplicate meta description or OGP tags.
    check(len(META_DESC_RE.findall(out)) == 1, f"Expected exactly 1 meta description in {path}")
    for prop in ("og:title", "og:description", "og:url", "og:type", "og:image"):
        check(out.count(f'property="{prop}"') == 1, f"Expected exactly 1 {prop} in {path}")
    check(out.count('name="twitter:card"') == 1, f"Expected exactly 1 twitter:card in {path}")
    check('<details class="menu">' in out, f"Missing details.menu in {path}")
    check('aria-label="サイトメニュー"' in out, f"Missing canonical nav label in {path}")
    check(" · 開発プレビュー" not in out, f"Preview suffix still present in {path}")
    return out.encode("utf-8")


def _url_for(path: str) -> str:
    if path in (ROBOTS_PATH, HEADER_CSS_PATH):
        return f"{BASE_URL}/{path}"
    return BASE_URL + "/" + ("" if path == "index.html" else path.removesuffix("index.html"))


def fetch_https(path: str, cache_bust: str) -> bytes:
    url = f"{_url_for(path)}?v={cache_bust}"
    req = urllib.request.Request(url, headers={"User-Agent": "kyushu-site-polish/1.0"})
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
    stage_name = f".{posix.name}.{uuid4().hex}.kssp-tmp"
    ftp.storbinary("STOR " + stage_name, io.BytesIO(data))
    buf = io.BytesIO()
    ftp.retrbinary("RETR " + stage_name, buf.write)
    check(buf.getvalue() == data, f"Staged byte mismatch: {path}")
    ftp.rename(stage_name, posix.name)
    check(ftp_read(ftp, path) == data, f"Post-rename byte mismatch: {path}")


def build_plan(before: dict[str, bytes]) -> tuple[dict[str, bytes], list[str]]:
    after: dict[str, bytes] = {}
    after[ROBOTS_PATH] = patch_robots(before[ROBOTS_PATH])
    after[HEADER_CSS_PATH] = patch_header_css(before[HEADER_CSS_PATH])
    descs: dict[str, str] = {}
    for p in sorted(TARGETS):
        after[p] = patch_html(p, before[p])
        m = META_DESC_RE.search(after[p].decode("utf-8"))
        check(m is not None, f"Missing description after patch: {p}")
        d = html_lib.unescape(m.group(1))
        check(d not in descs.values(), f"Duplicate description detected for {p}")
        descs[p] = d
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

    backup_dir = Path(os.environ.get("KSSP_BACKUP_DIR", "kssp-backup"))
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
