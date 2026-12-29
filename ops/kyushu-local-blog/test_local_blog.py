"""Offline checks for the Kyushu local blog. No network, no secrets: python3 -E test_local_blog.py"""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import image  # noqa: E402
import localblog as lb  # noqa: E402
import publish  # noqa: E402

CFG = lb.load_config()
FAILS = []


def ok(cond, msg):
    if not cond:
        FAILS.append(msg)


def sample(date="2026-12-12", slug="aoshima-shrine-new-year", area="aoshima", category="culture", **extra):
    para = "青島神社では毎年この時期に参拝客が増え、境内までの弥生橋を渡る人の列ができると案内されています。"
    post = {
        "schema_version": lb.POST_SCHEMA, "date": date, "slug": slug, "area": area, "category": category,
        "title": "青島神社の初詣、混雑しやすい時間と回り方",
        "description": "宮崎市の青島神社で初詣に行くときの混雑しやすい時間帯や、境内までの道のりを公式の案内からまとめました。",
        "lead": "宮崎市の青島にある青島神社は、島全体が境内の神社です。年末年始の参拝について、公式の案内で確かめた内容をまとめます。",
        "facts": [{"label": "場所", "value": "宮崎市青島"}],
        "sections": [
            {"heading": "境内までの道", "paragraphs": [para * 5, para * 4]},
            {"heading": "回り方のこつ", "paragraphs": [para * 5, para * 3]},
        ],
        "sources": [{"title": "青島神社 公式サイト", "publisher": "青島神社", "url": "https://example.jp/aoshima",
                     "checked": date}],
        "art": {"scene": "sunset"},
    }
    post.update(extra)
    post["_id"] = f'{post["date"]}-{post["slug"]}'
    return post


def write_posts(folder: Path, *posts):
    folder.mkdir(parents=True, exist_ok=True)
    for p in posts:
        doc = {k: v for k, v in p.items() if k != "_id"}
        (folder / f'{p["_id"]}.json').write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def test_config():
    ok(len(lb.SPOTS)==15 and len(dict(lb.SPOTS))==15, "15 unique spots")
    ok("nokita" in CFG["areas"]["keya"]["spots"] and "tsurikawa" in CFG["areas"]["hatsu"]["spots"], "new points assigned to existing area rotation")
    ok(set(CFG["rotation"]) == set(CFG["areas"]) - {"kyushu"}, "rotation should cover every area except the whole-Kyushu one")
    ok(len(CFG["weekday_categories"]) == 7, "seven weekday categories")
    ok(CFG["publish_hour_jst"] == 12, "publish hour is noon JST")


def test_validate():
    good = sample()
    ok(lb.validate_post(good, CFG) == [], "sample post should be valid: " + "; ".join(lb.validate_post(good, CFG)))
    bad = sample(title="詳しくは https://example.jp を見て")
    ok(any("no links" in e for e in lb.validate_post(bad, CFG)), "URL in a title must be refused")
    bad = sample(description="<b>太字</b>" + "あ" * 50)
    ok(any("no links" in e for e in lb.validate_post(bad, CFG)), "HTML in text must be refused")
    bad = sample(sources=[{"title": "x", "publisher": "y", "url": "http://example.jp", "checked": "2026-12-12"}])
    ok(any("https" in e for e in lb.validate_post(bad, CFG)), "plain http source must be refused")
    bad = sample(sources=[])
    ok(any("sources" in e for e in lb.validate_post(bad, CFG)), "a post needs a source")
    bad = sample(area="okinawa")
    ok(any("area" in e for e in lb.validate_post(bad, CFG)), "unknown area must be refused")
    bad = sample(sections=[{"heading": "短い", "paragraphs": ["あ" * 30]}, {"heading": "短い", "paragraphs": ["い" * 30]}])
    ok(any("together" in e for e in lb.validate_post(bad, CFG)), "too short a post must be refused")
    bad = sample()
    bad["_id"] = "2026-12-12-other-name"
    ok(any("file name" in e for e in lb.validate_post(bad, CFG)), "file name must match date and slug")
    src = sample()["sources"][0] | {"checked": "2026-12-01"}
    ok(any("checked" in e for e in lb.validate_post(sample(sources=[src]), CFG)), "old source check date must be refused")


def test_new_post_rules():
    a = sample(date="2026-12-10", slug="first-post")
    b = sample(date="2026-12-12", slug="second-post")
    posts = {a["_id"]: a, b["_id"]: b}
    os.environ["KLB_NOW"] = "2026-12-12T09:00:00+09:00"
    errs = lb.validate_new(b, posts, CFG)
    ok(any("title" in e for e in errs) and any("source used" in e for e in errs), "repeated title and source within 45 days must be refused")
    c = sample(date="2026-12-12", slug="third-post", title="別の題名で書いた青島の記事です",
               sources=[{"title": "t", "publisher": "p", "url": "https://example.jp/other", "checked": "2026-12-12"}])
    posts[c["_id"]] = c
    ok(any("one post a day" in e for e in lb.validate_new(c, posts, CFG)), "two posts on one day must be refused")
    os.environ.pop("KLB_NOW")


def test_plan():
    today = dt.date(2026, 12, 12)
    p = lb.plan({}, CFG, today)
    ok(p["first_choice"]["area"] in CFG["rotation"], "plan picks an area")
    ok(p["first_choice"]["category"] == CFG["weekday_categories"][str(today.isoweekday())], "plan follows the weekday category")
    used = {}
    for i, area in enumerate(CFG["rotation"][:-1]):
        d = (today - dt.timedelta(days=len(CFG["rotation"]) - i)).isoformat()
        s = sample(date=d, slug=f"p{i}", area=area)
        used[s["_id"]] = s
    ok(lb.plan(used, CFG, today)["first_choice"]["area"] == CFG["rotation"][-1], "plan picks the area not used for the longest")


def build(posts, now, images=None):
    return lb.build({p["_id"]: p for p in posts}, CFG, images or {}, now=dt.datetime.fromisoformat(now), log=lambda m: None)


def test_build_gate_and_output():
    p = sample()
    before = build([p], "2026-12-12T11:59:00+09:00")
    ok(f'local-blog/{p["_id"]}/index.html' not in before, "a post must stay hidden before noon JST")
    after = build([p], "2026-12-12T12:00:00+09:00")
    ok(f'local-blog/{p["_id"]}/index.html' in after and f'local-blog/{p["_id"]}/art.svg' in after, "post page and SVG after noon")
    ok(after == build([p], "2026-12-12T12:00:00+09:00"), "build must be deterministic")
    for path, raw in after.items():
        if path.endswith(".html"):
            ok(raw.count(b'content="index,follow"') == 1 and b"noindex" not in raw, "generated pages are search-visible: " + path)
            ok(b'data-ks-local-blog-link' in raw and b'data-ks-local-blog-legal' in raw, "menu and footer link: " + path)
            ok(b"<script>" not in raw, "no inline script: " + path)
    idx = json.loads(after["local-blog/posts.json"])
    ok(idx["schema"] == lb.INDEX_SCHEMA and idx["posts"][0]["region_slug"] == "miyazaki-city", "posts.json lists the post with its region")
    page = after["local-blog/index.html"].decode()
    for region, slug in CFG["regions"].items():
        if region != "九州":
            ok(f'?region={slug}"' in page, "region button for " + region)
    ok(f'data-ids="{p["_id"]}"' in page, "list records the ids it shows, for the freshness check")
    svg = after[f'local-blog/{p["_id"]}/art.svg']
    ok(svg.startswith(b"<svg") and b"<script" not in svg, "SVG is a plain drawing")
    blocked = dict(CFG, blocked_slugs=[p["slug"]])
    out = lb.build({p["_id"]: p}, blocked, {}, now=dt.datetime.fromisoformat("2026-12-13T12:00:00+09:00"), log=lambda m: None)
    ok(f'local-blog/{p["_id"]}/index.html' not in out, "blocked slugs are not built")


def test_header_share():
    p = sample()
    after = build([p], "2026-12-12T12:00:00+09:00")
    for path, raw in after.items():
        if path.endswith(".html"):
            page = raw.decode()
            ok('class="klb-header-actions"' in page and "data-klb-header-share-button" in page, "header share button: " + path)
            ok('stroke-width="1.5"' in page and 'class="klb-share-toast"' in page, "borderless 3-node icon and toast: " + path)
            ok('<details class="menu">' in page and 'class="klb-ham"' in page, "hairline hamburger inside details.menu: " + path)
            ok("☰ メニュー" not in page, "old text menu label removed: " + path)
    css = after["local-blog/local-blog.css"].decode()
    ok("list-style:none" in css and "::-webkit-details-marker{display:none}" in css, "disclosure triangle suppressed in CSS")
    ok("min-width:44px;min-height:44px" in css, "tap targets are at least 44x44px in CSS")
    ok("width:32px;height:32px" not in css and "width:36px;height:34px" not in css, "mobile media query does not shrink tap targets below 44px")
    js = after["local-blog/local-blog.js"].decode()
    ok("リンクをコピーしました" in js and "AbortError" in js and "clipboard" in js and "prompt" in js, "share JS handles share, abort, clipboard toast, and prompt fallback")


def test_nav_footer_and_ogp():
    import re
    p = sample()
    webp = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"\x00" * 1024
    after = build([p], "2026-12-12T12:00:00+09:00", images={p["_id"]: webp})
    expected_header = ["/guide/", "/surf-magazine/", "/local-blog/"]
    for s, _ in lb.SPOTS:
        expected_header.append(f"/spots/{s}/")
        expected_header.append(f"/guide/{s}/")
    expected_guide_grid = [f"/guide/{s}/" for s, _ in lb.SPOTS]
    expected_legal = [
        "/guide/", "/surf-magazine/", "/local-blog/",
        "/about/", "/privacy/", "/contact/", "/app/",
    ]
    for path, raw in after.items():
        if not path.endswith(".html"):
            continue
        page = raw.decode()
        m_nav = re.search(r'<nav aria-label="サイトメニュー">(.*?)</nav>', page)
        ok(m_nav is not None, "header site menu present: " + path)
        if m_nav:
            hrefs = re.findall(r'href="([^"]+)"', m_nav.group(1))
            ok(len(hrefs) == 33 and hrefs == expected_header, f"33 unified header links (with GUIDE badges) in {path}: {hrefs}")
        m_guide = re.search(r'<nav class="footer-spot-grid" aria-label="各ポイントのサーフガイド">(.*?)</nav>', page)
        ok(m_guide is not None, "footer guide 15-spot grid present: " + path)
        if m_guide:
            hrefs = re.findall(r'href="([^"]+)"', m_guide.group(1))
            ok(len(hrefs) == 15 and hrefs == expected_guide_grid, f"15 footer guide links in {path}: {hrefs}")
        m_legal = re.search(r'<nav class="legal">(.*?)</nav>', page)
        ok(m_legal is not None, "footer legal nav present: " + path)
        if m_legal:
            hrefs = re.findall(r'href="([^"]+)"', m_legal.group(1))
            ok(len(hrefs) == 7 and hrefs == expected_legal, f"7 root-relative legal links in {path}: {hrefs}")
    idx_html = after["local-blog/index.html"].decode()
    ok(f'property="og:image" content="{CFG["site"]}/local-blog/{p["_id"]}/hero.webp"' in idx_html, "index page og:image uses latest article webp")
    ok('<meta name="twitter:card" content="summary_large_image">' in idx_html, "index page has twitter:card summary_large_image")
    svg_only = build([p], "2026-12-12T12:00:00+09:00")["local-blog/index.html"].decode()
    ok(f'property="og:image" content="{CFG["site"]}/local-blog/{p["_id"]}/art.svg"' in svg_only, "index page og:image falls back to latest article art.svg")
    ok('<meta name="twitter:card" content="summary_large_image">' in svg_only, "index page fallback still has twitter:card")


def test_escaping():
    p = sample(title="青島の&quot;祭り&quot;と“夜”の灯り")
    page = build([p], "2026-12-12T12:00:00+09:00")[f'local-blog/{p["_id"]}/index.html'].decode()
    ok("&amp;quot;" in page, "text is escaped")


def test_every_area_svg():
    for area in CFG["areas"]:
        for cat in CFG["categories"]:
            svg = lb.art_svg(sample(area=area, category=cat), CFG)
            ok(svg.count("<svg") == 1 and svg.endswith("</svg>"), f"SVG for {area}/{cat}")


FAKE_PAGE = ('<!doctype html><html lang="ja"><head><meta name="robots" content="noindex,nofollow"></head><body>'
             '<header class="site-header"><details class="menu"><summary>☰ メニュー</summary><nav aria-label="ポイント一覧">'
             '<a href="/guide/">サーフガイド</a><a href="/spots/kizakihama/">木崎浜</a></nav></details></header>'
             '<main>本文</main><footer class="site-footer"><nav class="legal"><a href="/guide/">サーフガイド</a>'
             '<a href="./about/">サイト概要</a></nav></footer></body></html>')


def test_patch_pages():
    raw = FAKE_PAGE.encode()
    v = "abc123"
    spot, notes = publish.patch_page("spots/aoshima/index.html", raw, CFG, v)
    ok(not notes, "spot page patches cleanly: " + "; ".join(notes))
    text = spot.decode()
    ok(text.count(publish.MENU_LINK) == 1 and text.count(publish.LEGAL_LINK) == 1, "one menu and one footer link")
    ok('<a href="/guide/">サーフガイド</a>' + publish.MENU_LINK in text, "menu link sits after the surf guide link")
    ok(text.index("<!--ks-local-blog-cards-->") < text.index('<footer class="site-footer">'), "cards sit just before the footer")
    ok('data-area="aoshima"' in text and 'data-region="miyazaki-city"' in text, "cards know the area")
    ok(publish.strip(text) == FAKE_PAGE, "removing our additions gives the original page back")
    again, _ = publish.patch_page("spots/aoshima/index.html", spot, CFG, v)
    ok(again == spot, "patching twice changes nothing")
    newer, _ = publish.patch_page("spots/aoshima/index.html", spot, CFG, "def456")
    ok(publish.strip(newer.decode()) == FAKE_PAGE and "def456" in newer.decode() and "abc123" not in newer.decode(), "a new asset version replaces the old block")
    top, _ = publish.patch_page("index.html", raw, CFG, v)
    ok("<!--ks-local-blog-cards-->" not in top.decode() and publish.MENU_LINK in top.decode(), "top page gets the link but no cards")
    guide, _ = publish.patch_page("guide/keya/index.html", raw, CFG, v)
    ok('data-area="keya"' in guide.decode(), "guide pages get cards for their area")
    for slug,area in (("nokita","keya"),("tsurikawa","hatsu")):
        for group in ("spots","guide"):
            out,notes=publish.patch_page(f"{group}/{slug}/index.html",raw,CFG,v)
            ok(not notes and f'data-area="{area}"' in out.decode() and 'data-region="fukuoka-saga"' in out.decode(), "new point card area")
            ok(publish.strip(out.decode())==FAKE_PAGE,"new point patch reversible")
    plain = FAKE_PAGE.replace('<details class="menu"><summary>☰ メニュー</summary><nav aria-label="ポイント一覧"><a href="/guide/">サーフガイド</a><a href="/spots/kizakihama/">木崎浜</a></nav></details>', "")
    out, notes = publish.patch_page("about/index.html", plain.encode(), CFG, v)
    ok(any("menu" in n for n in notes) and publish.LEGAL_LINK in out.decode(), "a page without a menu still gets the footer link")
    indexed = FAKE_PAGE.replace("noindex,nofollow", "index,follow")
    out, _ = publish.patch_page("spots/keya/index.html", indexed.encode(), CFG, v)
    ok('content="index,follow"' in out.decode() and publish.strip(out.decode()) == indexed, "a search-visible page keeps its robots setting")
    try:
        publish.patch_page("about/index.html", FAKE_PAGE.replace("</head>", "</head></head>").encode(), CFG, v)
        ok(False, "a page with odd markup must not be patched")
    except publish.Stop:
        pass


LIVE_ROBOTS = ("User-agent: *\nDisallow: /\nAllow: /$\nAllow: /spots/keya/$\nAllow: /sitemap.xml$\n"
               "Sitemap: https://kyushu.rss7.net/sitemap.xml\n")
LIVE_SITEMAP = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                '<url><loc>https://kyushu.rss7.net/</loc></url>\n<url><loc>https://kyushu.rss7.net/spots/keya/</loc></url>\n</urlset>\n')


def test_search_files():
    out = publish.patch_robots(LIVE_ROBOTS.encode()).decode()
    ok("Allow: /local-blog/\nSitemap:" in out, "the local blog Allow line sits just before the Sitemap line")
    ok(publish.strip_robots(out) == LIVE_ROBOTS, "removing our line gives robots.txt back byte for byte")
    ok(publish.patch_robots(out.encode()).decode() == out, "patching robots.txt twice changes nothing")
    ok(out.count("Disallow: /\n") == 1 and out.count("Allow: /spots/keya/$") == 1, "other robots lines stay as they are")
    crlf = LIVE_ROBOTS.replace("\n", "\r\n")
    ok(publish.strip_robots(publish.patch_robots(crlf.encode()).decode()) == crlf, "CRLF robots.txt is kept as it is")
    for bad in ("User-agent: *\nAllow: /\n", "User-agent: *\nDisallow: /\nUser-agent: Googlebot\nDisallow: /x\n"):
        try:
            publish.patch_robots(bad.encode())
            ok(False, "an unexpected robots.txt must be left alone: " + bad)
        except publish.Stop:
            pass
    files = build([sample(), sample(date="2026-12-11", slug="older")], "2026-12-12T12:00:00+09:00")
    urls = publish.blog_urls(files)
    ok(urls[0] == "https://kyushu.rss7.net/local-blog/" and len(urls) == 3, "sitemap lists the blog index and every post")
    sm = publish.patch_sitemap(LIVE_SITEMAP.encode(), urls).decode()
    ok(publish.strip_sitemap(sm) == LIVE_SITEMAP, "removing our block gives sitemap.xml back byte for byte")
    ok(sm.index("<!--ks-local-blog-sitemap-->") < sm.index("</urlset>") and all(f"<loc>{u}</loc>" in sm for u in urls), "blog URLs sit inside the urlset")
    fewer = publish.patch_sitemap(sm.encode(), urls[:2]).decode()
    ok(urls[2] not in fewer and publish.strip_sitemap(fewer) == LIVE_SITEMAP, "a new build replaces the old block")
    try:
        publish.patch_sitemap(LIVE_SITEMAP.replace("</urlset>", "<url><loc>https://kyushu.rss7.net/local-blog/x/</loc></url></urlset>").encode(), urls)
        ok(False, "a sitemap that already lists blog pages outside our block must be left alone")
    except publish.Stop:
        pass
    before = {p: None for p in publish.TARGETS} | {"robots.txt": LIVE_ROBOTS.encode(), "sitemap.xml": LIVE_SITEMAP.encode()}
    patched, notes = publish.plan_changes(files, before, CFG)
    ok(set(patched) == {"robots.txt", "sitemap.xml"}, "plan changes the two search files when they are live")
    odd = dict(before, **{"robots.txt": b"User-agent: *\nAllow: /\n"})
    patched, notes = publish.plan_changes(files, odd, CFG)
    ok("robots.txt" not in patched and any(n.startswith("robots.txt: left alone") for n in notes), "an odd robots.txt is left alone with a note, the rest still publishes")
    ok(publish.allowed_write("robots.txt") and publish.allowed_write("sitemap.xml") and not publish.allowed_write("about.txt"), "only the two search files are added to the writable list")


def test_asset_check():
    files = build([sample()], "2026-12-12T12:00:00+09:00")
    live = {"assets/base.css", "assets/kyushu.css", "assets/ks-favicon-20261202.svg", "kyushu-app-manifest.json",
            "assets/ks-app-180.png", "assets/ks-share-v1.css", "assets/ks-share-v1.js", "assets/ks-logo-20261202.png",
            "index.html", "guide/index.html", "surf-magazine/index.html", "about/index.html", "privacy/index.html", "contact/index.html", "app/index.html"}
    live |= {f"spots/{s}/index.html" for s, _ in lb.SPOTS} | {f"guide/{s}/index.html" for s, _ in lb.SPOTS}
    ok(publish.missing_refs(files, files, lambda p: p in live) == {}, "every reference is live or uploaded")
    missing = publish.missing_refs(files, files, lambda p: p in live - {"assets/ks-share-v1.js"})
    ok("assets/ks-share-v1.js" in missing, "a page loading a file that is not live must stop publishing")
    patched, _ = publish.patch_page("spots/keya/index.html", FAKE_PAGE.encode(), CFG, lb.asset_version(files["local-blog/local-blog.css"], files["local-blog/local-blog.js"]))
    ok("local-blog/local-blog.css" in publish.same_site_refs(patched), "the cards block loads the blog CSS")
    ok(publish.missing_refs({"spots/keya/index.html": patched}, {}, lambda p: p in live), "cards need the blog files to be uploaded or live")
    # Over FTPS there is one connection, so the live check must run one file at a time.
    import threading, time as _time
    busy = {"now": 0, "most": 0}
    guard = threading.Lock()
    def one_at_a_time(p):
        with guard:
            busy["now"] += 1
            busy["most"] = max(busy["most"], busy["now"])
        _time.sleep(0.01)
        with guard:
            busy["now"] -= 1
        return p in live
    publish.missing_refs({"spots/keya/index.html": patched}, {}, one_at_a_time, workers=1)
    ok(busy["most"] == 1, "the FTPS live check never runs two lookups at once")


def test_publish_scope():
    ok(len(publish.TARGETS) == 37 and len(publish.CARD_PAGES) == 31, "37 pages get links, 31 get cards")
    for slug in ("nokita","tsurikawa"):
        for group in ("spots","guide"):
            ok(publish.allowed_write(f"{group}/{slug}/index.html"), "new point in publisher scope")
    ok(not publish.allowed_write("blog/index.html") and not publish.allowed_write("local-blog/../x"), "writes stay inside the allowlist")
    ok(publish.allowed_write("local-blog/2026-12-12-a/index.html") and publish.allowed_write("spots/keya/index.html"), "blog files and pages may be written")


def fake_png(w=1600, h=900):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (20, 90, 140)).save(buf, "PNG")
    return buf.getvalue()


def answer(png):
    return json.dumps({"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png).decode()}}]}}]}).encode()


def test_image_rules():
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("SKIP image tests: Pillow is not installed")
        return
    p = sample()
    posts = {p["_id"]: p}
    with tempfile.TemporaryDirectory() as tmp:
        images = Path(tmp)
        pid, _ = image.reserve(posts, images, p["date"])
        ok(pid == p["_id"], "reserve today's post")
        ok(image.reserve(posts, images, p["date"])[0] == "", "only one reservation a day")
        calls = []

        def call(body):
            calls.append(json.loads(body))
            return 200, answer(fake_png())
        ok(image.generate(posts, pid, images, p["date"], call, lambda s: None, fake_png(1200, 675)) == "ok", "200 answer gives an image")
        ok(len(calls) == 1 and calls[0]["service_tier"] == "flex" and len(calls[0]["contents"][0]["parts"]) == 2, "one Flex call with the input picture")
        ok("no people" in calls[0]["contents"][0]["parts"][0]["text"], "prompt forbids people")
        ok(image.valid_file(images / f"{pid}.webp"), "saved WebP is valid")
        ok(image.generate(posts, pid, images, p["date"], call, lambda s: None) .startswith("failed: no fresh"), "no second paid call the same day")
        ok(len(calls) == 1, "still one call")
        ledger = json.loads((images / "ledger.json").read_text())
        ok(ledger[p["date"]]["status"] == "ok" and ledger[p["date"]]["model"] == "gemini-2.5-flash-image", "ledger records the result")
        built = lb.build(posts, CFG, lb.load_images([images]), now=dt.datetime.fromisoformat("2026-12-12T13:00:00+09:00"), log=lambda m: None)
        ok(f'local-blog/{pid}/hero.webp' in built and b"hero.webp" in built["local-blog/posts.json"], "the build uses the generated image")

    for statuses, expect_calls, expect in (([429, 200], 2, "ok"), ([500], 1, "failed"), ([503, 503], 2, "failed")):
        with tempfile.TemporaryDirectory() as tmp:
            images = Path(tmp)
            image.reserve(posts, images, p["date"])
            seq, waits = list(statuses), []

            def call(body, seq=seq):
                s = seq.pop(0)
                return s, answer(fake_png()) if s == 200 else b""
            res = image.generate(posts, p["_id"], images, p["date"], call, waits.append)
            ok(res.startswith(expect) and len(statuses) - len(seq) == expect_calls, f"retry rule for {statuses}: {res}")
            ok(waits == [60] * (expect_calls - 1), "waits 60 seconds before the one retry")
    with tempfile.TemporaryDirectory() as tmp:
        images = Path(tmp)
        image.reserve(posts, images, p["date"])
        n = []

        def bad(body):
            n.append(1)
            return 200, answer(fake_png(800, 800))
        res = image.generate(posts, p["_id"], images, p["date"], bad, lambda s: None)
        ok(res.startswith("failed") and len(n) == 1 and not (images / f'{p["_id"]}.webp').exists(), "an unusable 200 answer is never retried")


def test_index_card_presentation_only():
    p = sample()
    files = build([p], "2026-12-12T13:00:00+09:00")
    index = files["local-blog/index.html"].decode()
    ok(index.count(lb.INDEX_CARD_STYLE) == 1, "only the index has its own list style")
    ok('grid-template-columns:40% minmax(0,1fr)' in index and '@media(max-width:720px)' in index,
       "mobile uses Kanto-style 40/60 horizontal cards")
    ok('grid-template-columns:repeat(3,minmax(0,1fr))' in index, "desktop keeps three columns")
    ok('data-klb-list' in index and p["title"] in index and p["description"] in index,
       "server-rendered accessible card content stays in HTML")
    ok(f'/local-blog/{p["_id"]}/' in index and 'loading="lazy"' in index,
       "existing article link and lazy image are preserved")
    style = lb.INDEX_CARD_STYLE
    try:
        lb.INDEX_CARD_STYLE = ""
        baseline = build([p], "2026-12-12T13:00:00+09:00")
    finally:
        lb.INDEX_CARD_STYLE = style
    ok(files.keys() == baseline.keys(), "list presentation does not add/remove generated paths")
    for path, data in files.items():
        if path == "local-blog/index.html":
            ok(data.replace(style.encode(), b"") == baseline[path],
               "the list is byte-identical apart from the scoped style")
        else:
            ok(data == baseline[path] and b"klb-index-card-style" not in data,
               f"index style leaked into {path}")


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                FAILS.append(f"{name} crashed: {exc!r}")
    if FAILS:
        print("FAIL")
        print("\n".join(FAILS))
        return 1
    print("PASS: config, checks, noon gate, build, page additions, search files, asset check and image rules")
    return 0


if __name__ == "__main__":
    sys.exit(main())

