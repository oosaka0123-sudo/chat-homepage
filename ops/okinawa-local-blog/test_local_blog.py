"""Offline checks for the Okinawa local blog. No network, no secrets: python3 -E test_local_blog.py"""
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


def sample(date="2026-12-14", slug="yomitan-pottery-fair", area="zanpa", category="culture", **extra):
    para = "読谷村のやちむんの里では、窯元が並ぶ集落の小道を歩きながら器を見て回れると村の案内で紹介されています。"
    post = {
        "schema_version": lb.POST_SCHEMA, "date": date, "slug": slug, "area": area, "category": category,
        "title": "読谷のやちむんの里、冬に歩くときの回り方",
        "description": "読谷村のやちむんの里を冬に歩くときの回り方や、登り窯のまわりで気をつけることを村の案内からまとめました。",
        "lead": "読谷村の座喜味にあるやちむんの里は、窯元が集まる集落です。村の公式の案内で確かめた内容をまとめます。",
        "facts": [{"label": "場所", "value": "読谷村座喜味"}],
        "sections": [
            {"heading": "集落の歩き方", "paragraphs": [para * 5, para * 4]},
            {"heading": "回り方のこつ", "paragraphs": [para * 5, para * 3]},
        ],
        "sources": [{"title": "読谷村 公式サイト", "publisher": "読谷村", "url": "https://example.jp/yomitan",
                     "checked": "2026-12-13"}],
        "art": {"scene": "sunset"},
    }
    post.update(extra)
    post["_id"] = f'{post["date"]}-{post["slug"]}'
    return post


def test_config():
    ok(set(CFG["rotation"]) == set(CFG["areas"]) - {"okinawa"}, "rotation covers every area except the whole-island one")
    ok(len(CFG["weekday_categories"]) == 7, "seven weekday categories")
    ok(CFG["publish_hour_jst"] == 5, "posts open at 05:00 JST")
    ok(len(lb.SPOTS) == 12 and {s for a in CFG["areas"].values() for s in a["spots"]} == set(lb.SPOT_NAMES), "12 Okinawa spots, each in one area")
    ok(set(image.SCENES) == set(CFG["areas"]), "every area has a picture scene")


def test_validate():
    os.environ["OLB_NOW"] = "2026-12-13T10:00:00+09:00"
    good = sample()
    ok(lb.validate_post(good, CFG) == [], "sample post should be valid: " + "; ".join(lb.validate_post(good, CFG)))
    bad = sample(title="詳しくは https://example.jp を見て")
    ok(any("no links" in e for e in lb.validate_post(bad, CFG)), "URL in a title must be refused")
    bad = sample(description="<b>太字</b>" + "あ" * 50)
    ok(any("no links" in e for e in lb.validate_post(bad, CFG)), "HTML in text must be refused")
    bad = sample(sources=[{"title": "x", "publisher": "y", "url": "http://example.jp", "checked": "2026-12-13"}])
    ok(any("https" in e for e in lb.validate_post(bad, CFG)), "plain http source must be refused")
    ok(any("sources" in e for e in lb.validate_post(sample(sources=[]), CFG)), "a post needs a source")
    ok(any("area" in e for e in lb.validate_post(sample(area="kyushu"), CFG)), "unknown area must be refused")
    bad = sample(sections=[{"heading": "短い", "paragraphs": ["あ" * 30]}, {"heading": "短い", "paragraphs": ["い" * 30]}])
    ok(any("together" in e for e in lb.validate_post(bad, CFG)), "too short a post must be refused")
    bad = sample()
    bad["_id"] = "2026-12-14-other-name"
    ok(any("file name" in e for e in lb.validate_post(bad, CFG)), "file name must match date and slug")
    src = sample()["sources"][0] | {"checked": "2026-12-04"}
    ok(any("checked" in e for e in lb.validate_post(sample(sources=[src]), CFG)), "a source checked more than 9 days before must be refused")
    src = sample()["sources"][0] | {"checked": "2026-12-15"}
    ok(any("checked" in e for e in lb.validate_post(sample(sources=[src]), CFG)), "a source checked after the post date must be refused")
    os.environ.pop("OLB_NOW")


def test_new_post_rules():
    os.environ["OLB_NOW"] = "2026-12-13T10:00:00+09:00"
    a = sample(date="2026-12-10", slug="first-post")
    b = sample(date="2026-12-13", slug="second-post")
    posts = {a["_id"]: a, b["_id"]: b}
    errs = lb.validate_new(b, posts, CFG)
    ok(any("title" in e for e in errs) and any("source used" in e for e in errs), "repeated title and source within 45 days must be refused")
    c = sample(date="2026-12-13", slug="third-post", title="別の題名で書いた読谷の記事です",
               sources=[{"title": "t", "publisher": "p", "url": "https://example.jp/other", "checked": "2026-12-13"}])
    posts[c["_id"]] = c
    ok(any("one post a day" in e for e in lb.validate_new(c, posts, CFG)), "two posts on one day must be refused")
    week = [sample(date=f"2026-12-{14 + i:02d}", slug=f"week-{i}", title=f"週の記事その{i}の題名です",
                   sources=[{"title": "t", "publisher": "p", "url": f"https://example.jp/w{i}", "checked": "2026-12-13"}])
            for i in range(6)]
    wp = {p["_id"]: p for p in week}
    ok(all(lb.validate_new(p, wp, CFG, batch=True) == [] for p in week), "a week batch dated ahead passes with batch")
    ok(all(any("dated today" in e for e in lb.validate_new(p, wp, CFG)) for p in week[2:]), "without batch, future dates are refused")
    far = sample(date="2026-12-23", slug="too-far", title="遠すぎる日付の記事の題名", sources=[{"title": "t", "publisher": "p", "url": "https://example.jp/far", "checked": "2026-12-13"}])
    ok(any("days ahead" in e for e in lb.validate_new(far, {far["_id"]: far}, CFG, batch=True)), "a batch post more than 8 days ahead is refused")
    past = sample(date="2026-12-11", slug="too-old", title="過去の日付の記事の題名", sources=[{"title": "t", "publisher": "p", "url": "https://example.jp/old", "checked": "2026-12-11"}])
    ok(any("days ahead" in e for e in lb.validate_new(past, {past["_id"]: past}, CFG, batch=True)), "a batch post dated in the past is refused")
    os.environ.pop("OLB_NOW")


def test_plan():
    today = dt.date(2026, 12, 14)
    p = lb.plan({}, CFG, today)
    ok(p["first_choice"]["area"] in CFG["rotation"], "plan picks an area")
    ok(p["first_choice"]["category"] == CFG["weekday_categories"][str(today.isoweekday())], "plan follows the weekday category")
    used = {}
    for i, area in enumerate(CFG["rotation"][:-1]):
        d = (today - dt.timedelta(days=len(CFG["rotation"]) - i)).isoformat()
        s = sample(date=d, slug=f"p{i}", area=area)
        used[s["_id"]] = s
    ok(lb.plan(used, CFG, today)["first_choice"]["area"] == CFG["rotation"][-1], "plan picks the area not used for the longest")


SHELL = lb.load_shell()


def build(posts, now, images=None, shell=None):
    return lb.build({p["_id"]: p for p in posts}, CFG, images or {}, now=dt.datetime.fromisoformat(now),
                    log=lambda m: None, shell=shell or SHELL)


def test_shell():
    ok(SHELL["source"] == "saved" and SHELL["css"] and SHELL["js"], "the saved header and footer copy loads")
    h, f = SHELL["header"], SHELL["footer"]
    ok('href="../' not in h + f and 'href="./' not in h + f, "links in the header and footer are absolute")
    ok(h.count(lb.MENU_LINK) == 1 and '<a href="/blog/">ブログ</a>' + lb.MENU_LINK in h, "menu: 地域ブログ right after ブログ")
    ok(f.count(lb.LEGAL_LINK) == 1 and '<a href="/blog/">ブログ</a>' + lb.LEGAL_LINK in f, "footer: 地域ブログ right after ブログ")
    ok('id="site-menu"' in h and "OS / OKINAWA SURFER" in f and "Okinawa Surf" in h, "the site's own header and footer")
    ok("<script" not in h + f + SHELL["extra"], "no script inside the copied header and footer")
    # A live page that already carries our additions gives the same shell.
    raw = lb.SHELL_FILE.read_text(encoding="utf-8")
    live = publish.patch_page("about/index.html", raw.replace("</head>", "</head>", 1).encode(), CFG, "abc")[0].decode()
    again = lb.extract_shell(live)
    ok(again and again["header"] == h and again["footer"] == f, "a patched live page gives the same header and footer")
    ok(lb.extract_shell("<html><body>broken</body></html>") is None, "a page without the site header is refused")
    evil = raw.replace('<span class="brand-copy">', '<span onclick="x()" class="brand-copy">')
    ok(lb.extract_shell(evil) is None, "a header with an event handler is refused")
    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp) / "about.html"
        bad.write_text("<html>nothing</html>", encoding="utf-8")
        notes = []
        ok(lb.load_shell(bad, log=notes.append)["source"] == "saved" and notes, "a broken live page falls back to the saved copy")
        good = Path(tmp) / "good.html"
        good.write_text(raw.replace("styles.css?v=", "styles.css?v=00").replace("app.js?v=", "app.js?v=11"), encoding="utf-8")
        live_shell = lb.load_shell(good)
        ok(live_shell["source"] == "live" and live_shell["css"].startswith("00"), "a good live page is used, with its asset versions")


def test_build_gate_and_output():
    p = sample()
    before = build([p], "2026-12-14T04:59:00+09:00")
    ok(f'local-blog/{p["_id"]}/index.html' not in before, "a post stays hidden before 05:00 JST on its day")
    after = build([p], "2026-12-14T05:00:00+09:00")
    ok(f'local-blog/{p["_id"]}/index.html' in after and f'local-blog/{p["_id"]}/art.svg' in after, "post page and SVG from 05:00")
    ok(after == build([p], "2026-12-14T05:00:00+09:00"), "build must be deterministic")
    for path, raw in after.items():
        if path.endswith(".html"):
            ok(raw.count(b'content="index,follow"') == 1 and b"noindex" not in raw, "generated pages are search-visible: " + path)
            ok(b"data-os-local-blog-link" in raw and b"data-os-local-blog-legal" in raw, "menu and footer link: " + path)
            ok(b"<script>" not in raw, "no inline script: " + path)
            ok(f'/styles.css?v={SHELL["css"]}'.encode() in raw and f'/app.js?v={SHELL["js"]}'.encode() in raw, "site CSS and JS: " + path)
            ok(b'<a class="skip-link" href="#main">' in raw and b'<main id="main" tabindex="-1">' in raw, "skip link and main: " + path)
            ok(b'class="site-header"' in raw and b'class="site-footer"' in raw and b"OS / OKINAWA SURFER" in raw, "site header and footer: " + path)
            ok("九州".encode() not in raw and b"KYUSHU" not in raw and "サーファーKS".encode() not in raw, "no other site's name: " + path)
    idx = json.loads(after["local-blog/posts.json"])
    ok(idx["schema"] == lb.INDEX_SCHEMA and idx["posts"][0]["region_slug"] == "central-west", "posts.json lists the post with its region")
    page = after["local-blog/index.html"].decode()
    for region, slug in CFG["regions"].items():
        if region != "沖縄本島":
            ok(f'?region={slug}"' in page, "region button for " + region)
    ok(f'data-ids="{p["_id"]}"' in page and "沖縄サーファーOS" in page, "list records the ids and uses the site name")
    post_page = after[f'local-blog/{p["_id"]}/index.html'].decode()
    ok('href="/spots/zanpa/"' in post_page and 'href="/guides/zanpa/"' in post_page, "post links to its spot and guide pages")
    svg = after[f'local-blog/{p["_id"]}/art.svg']
    ok(svg.startswith(b"<svg") and b"<script" not in svg, "SVG is a plain drawing")
    blocked = dict(CFG, blocked_slugs=[p["slug"]])
    out = lb.build({p["_id"]: p}, blocked, {}, now=dt.datetime.fromisoformat("2026-12-15T12:00:00+09:00"), log=lambda m: None, shell=SHELL)
    ok(f'local-blog/{p["_id"]}/index.html' not in out, "blocked slugs are not built")
    week = [sample(date=f"2026-12-{14 + i:02d}", slug=f"week-{i}") for i in range(6)]
    mid = build(week, "2026-12-16T08:00:00+09:00")
    ok(sum(1 for k in mid if k.endswith("/index.html")) - 1 == 3, "a scheduled week shows only the posts whose day has come")


def test_escaping():
    p = sample(title="読谷の&quot;祭り&quot;と“夜”の灯り")
    page = build([p], "2026-12-14T12:00:00+09:00")[f'local-blog/{p["_id"]}/index.html'].decode()
    ok("&amp;quot;" in page, "text is escaped")


def test_every_area_svg():
    for area in CFG["areas"]:
        for cat in CFG["categories"]:
            svg = lb.art_svg(sample(area=area, category=cat), CFG)
            ok(svg.count("<svg") == 1 and svg.endswith("</svg>"), f"SVG for {area}/{cat}")


SITE_PAGE = lb.SHELL_FILE.read_text(encoding="utf-8").replace('<meta', '<meta', 1)
GUIDE_PAGE = ('<!doctype html><html lang="ja"><head><meta name="robots" content="index,follow"></head><body><header><div class="bar">'
              '<details class="guide-site-menu"><summary aria-label="サイトメニュー">☰</summary><nav aria-label="サーフィンガイド">'
              '<a href="https://okinawa.rss7.net/">ホーム</a><strong>サイト情報</strong><a href="https://okinawa.rss7.net/blog/">ブログ</a>'
              '<a href="https://okinawa.rss7.net/writer/">ライター紹介</a></nav></details></div></header><main id="main">本文'
              '<a href="https://okinawa.rss7.net/blog/">ブログ一覧を見る →</a></main>'
              '<footer>沖縄サーファーOS<nav class="guide-footer-links guide-info-links" aria-label="サイト情報"><strong>サイト情報</strong>'
              '<div><a href="https://okinawa.rss7.net/blog/">ブログ</a><a href="https://okinawa.rss7.net/about/">サイト概要</a></div></nav></footer></body></html>')


def test_patch_pages():
    v = "abc123"
    spot_src = SITE_PAGE.replace('href="../', 'href="../../')
    spot, notes = publish.patch_page("spots/sunabe/index.html", spot_src.encode(), CFG, v)
    ok(not notes, "spot page patches cleanly: " + "; ".join(notes))
    text = spot.decode()
    ok(text.count(publish.MENU_LINK) == 1 and text.count(publish.LEGAL_LINK) == 1, "one menu and one footer link")
    ok('<a href="../../blog/">ブログ</a>' + publish.MENU_LINK in text, "menu link sits right after the blog link")
    ok(text.index("<!--os-local-blog-cards-->") < text.index('<footer class="site-footer">'), "cards sit just before the footer")
    ok('data-area="sunabe"' in text and 'data-region="central-west"' in text, "cards know the area")
    ok(publish.strip(text) == spot_src, "removing our additions gives the original page back")
    again, _ = publish.patch_page("spots/sunabe/index.html", spot, CFG, v)
    ok(again == spot, "patching twice changes nothing")
    newer, _ = publish.patch_page("spots/sunabe/index.html", spot, CFG, "def456")
    ok(publish.strip(newer.decode()) == spot_src and "def456" in newer.decode() and "abc123" not in newer.decode(), "a new asset version replaces the old block")
    top, _ = publish.patch_page("index.html", SITE_PAGE.replace('href="../', 'href="./').encode(), CFG, v)
    ok("<!--os-local-blog-cards-->" not in top.decode() and publish.MENU_LINK in top.decode(), "top page gets the links but no cards")
    guide, notes = publish.patch_page("guides/odo/index.html", GUIDE_PAGE.encode(), CFG, v)
    g = guide.decode()
    ok(not notes and 'data-area="odo"' in g and g.index("<!--os-local-blog-cards-->") < g.index("<footer>"), "guide pages get cards before the footer")
    ok('guide-site-menu' in g and g.count(publish.MENU_LINK) == 1 and g.count(publish.LEGAL_LINK) == 1, "guide menu and footer get the link")
    ok('ブログ一覧を見る →</a></main>' in g, "a blog link in the article body is left alone")
    ok(publish.strip(g) == GUIDE_PAGE and 'content="index,follow"' in g, "guide page round-trips and keeps its robots setting")
    plain = GUIDE_PAGE.replace('<a href="https://okinawa.rss7.net/blog/">ブログ</a><a href="https://okinawa.rss7.net/writer/">', '<a href="https://okinawa.rss7.net/writer/">')
    out, notes = publish.patch_page("guides/odo/index.html", plain.encode(), CFG, v)
    ok(any("menu" in n for n in notes) and publish.LEGAL_LINK in out.decode(), "a menu without a blog link is left alone, the footer still gets one")
    try:
        publish.patch_page("about/index.html", SITE_PAGE.replace("</head>", "</head></head>").encode(), CFG, v)
        ok(False, "a page with odd markup must not be patched")
    except publish.Stop:
        pass


def test_asset_check():
    files = build([sample()], "2026-12-14T12:00:00+09:00")
    live = {"styles.css", "app.js", "index.html", "blog/index.html", "writer/index.html", "about/index.html",
            "contact/index.html", "privacy/index.html", "app/index.html"}
    live |= {f"spots/{s}/index.html" for s, _ in lb.SPOTS} | {f"guides/{s}/index.html" for s, _ in lb.SPOTS}
    ok(publish.missing_refs(files, files, lambda p: p in live) == {}, "every reference is live or uploaded: "
       + ", ".join(publish.missing_refs(files, files, lambda p: p in live)))
    missing = publish.missing_refs(files, files, lambda p: p in live - {"styles.css"})
    ok("styles.css" in missing, "a page loading a file that is not live must stop publishing")
    patched, _ = publish.patch_page("spots/sunabe/index.html", SITE_PAGE.encode(), CFG, lb.asset_version(files["local-blog/local-blog.css"], files["local-blog/local-blog.js"]))
    ok("local-blog/local-blog.css" in publish.same_site_refs(patched), "the cards block loads the blog CSS")
    ok(publish.missing_refs({"spots/sunabe/index.html": patched}, {}, lambda p: p in live), "cards need the blog files to be uploaded or live")


def test_publish_scope():
    ok(len(publish.TARGETS) == 29 and len(publish.CARD_PAGES) == 24, "29 pages get links, 24 get cards")
    ok(not any(t.startswith("blog/") for t in publish.TARGETS), "the forecast blog is never touched")
    ok(not publish.allowed_write("blog/index.html") and not publish.allowed_write("local-blog/../x") and not publish.allowed_write("styles.css"),
       "writes stay inside the allowlist")
    ok(publish.allowed_write("local-blog/2026-12-14-a/index.html") and publish.allowed_write("guides/odo/index.html"), "blog files and pages may be written")
    ok(publish.HOME == "https://okinawa.rss7.net/" and publish.ROOT == "/okinawa", "the Okinawa site and folder")


def test_wait_for_wave_deploy():
    answers = [["okinawa-only-publish.yml (in_progress)"], ["okinawa-only-publish.yml (in_progress)"], []]
    slept = []
    ok(publish.wait_until_quiet(600, slept.append, lambda: answers.pop(0)) is True and slept == [30, 30], "waits while a wave deploy runs")
    slept = []
    ok(publish.wait_until_quiet(60, slept.append, lambda: ["x"]) is False and slept == [30, 30], "gives up on pages after the wait")
    saved = {k: os.environ.pop(k, None) for k in ("GITHUB_TOKEN", "GITHUB_REPOSITORY")}
    ok(publish.okinawa_busy() != [], "without a token the deploy state is unknown, so pages are not touched")
    for k, val in saved.items():
        if val is not None:
            os.environ[k] = val


def fake_png(w=1600, h=900):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (20, 90, 140)).save(buf, "PNG")
    return buf.getvalue()


def answer(png):
    return json.dumps({"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png).decode()}}]}}]}).encode()


def test_prompt():
    p = sample(art={})
    text = image.prompt(p)
    ok("brand-new picture" in text and "semi-real" in text and "Okinawa" in text and "no people" in text, "prompt asks for a new semi-real picture without people")
    ok("winter" in text and "daytime" in text, "season from the date, daytime by default")
    ok("sunset" in image.prompt(sample()), "art.scene sets the time of day")
    ok("bright exposure" in text and "wide-angle" in text and "razor-sharp" in text, "prompt asks for a bright, sharp, wide-angle picture")
    ok("mysterious" not in text and "soft haze" not in text, "prompt no longer asks for a dark, hazy mood")
    night = image.prompt(sample(art={"scene": "night"}))
    ok("blue hour" in night and "rather than black" in night, "a night scene stays bright")
    ok("brightly exposed" in image.prompt(sample(art={"scene": "sunset"})), "a sunset scene stays bright")
    ok("dawn" in image.prompt(sample(art={}, lead="朝6:30から始まる催しです。" + "あ" * 40)), "a clock time in the lead sets the time of day")
    body = json.loads(image.request_body(text))
    ok(len(body["contents"][0]["parts"]) == 1 and body["service_tier"] == "flex", "text only, Flex tier")


def test_image_rules():
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("SKIP image tests: Pillow is not installed")
        return
    week = [sample(date=f"2026-12-{14 + i:02d}", slug=f"week-{i}") for i in range(6)]
    posts = {p["_id"]: p for p in week}
    ids = list(posts)
    with tempfile.TemporaryDirectory() as tmp:
        images = Path(tmp)
        got, notes = image.reserve_batch(posts, images, ids, "2026-12-13")
        ok(got == ids and not notes, "reserve the whole approved week")
        again, notes = image.reserve_batch(posts, images, ids, "2026-12-13")
        ok(again == [] and len(notes) == 6, "a second reservation for the same posts is refused (no double pay)")
        too_many, notes = image.reserve_batch(posts, images, ids + ids[:2], "2026-12-13")
        ok(too_many == [] and notes, "more than 7 in one batch is refused")
        calls = []

        def call(body):
            calls.append(json.loads(body))
            return 200, answer(fake_png())
        for pid in ids:
            ok(image.generate(posts, pid, images, call, lambda s: None) == "ok", "200 answer gives an image: " + pid)
        ok(len(calls) == 6 and all(len(c["contents"][0]["parts"]) == 1 for c in calls), "one text-only call per post")
        ok(image.generate(posts, ids[0], images, call, lambda s: None).startswith("failed: no fresh"), "no second paid call for a post")
        ok(len(calls) == 6, "still six calls")
        ledger = json.loads((images / "ledger.json").read_text())
        ok(all(ledger["post:" + pid]["status"] == "ok" for pid in ids), "ledger records each result")
        built = lb.build(posts, CFG, lb.load_images([images]), now=dt.datetime.fromisoformat("2026-12-20T06:00:00+09:00"), log=lambda m: None, shell=SHELL)
        ok(all(f'local-blog/{pid}/hero.webp' in built for pid in ids), "the build uses the generated images")
    with tempfile.TemporaryDirectory() as tmp:
        far = sample(date="2026-12-30", slug="far")
        got, notes = image.reserve_batch({far["_id"]: far}, Path(tmp), [far["_id"]], "2026-12-13")
        ok(got == [] and notes, "only posts dated in the coming week get an image")
    p = week[0]
    for statuses, expect_calls, expect in (([429, 200], 2, "ok"), ([500], 1, "failed"), ([503, 503], 2, "failed")):
        with tempfile.TemporaryDirectory() as tmp:
            images = Path(tmp)
            image.reserve_batch(posts, images, [p["_id"]], "2026-12-13")
            seq, waits = list(statuses), []

            def call(body, seq=seq):
                s = seq.pop(0)
                return s, answer(fake_png()) if s == 200 else b""
            res = image.generate(posts, p["_id"], images, call, waits.append)
            ok(res.startswith(expect) and len(statuses) - len(seq) == expect_calls, f"retry rule for {statuses}: {res}")
            ok(waits == [60] * (expect_calls - 1), "waits 60 seconds before the one retry")
    with tempfile.TemporaryDirectory() as tmp:
        images = Path(tmp)
        image.reserve_batch(posts, images, [p["_id"]], "2026-12-13")
        n = []

        def bad(body):
            n.append(1)
            return 200, answer(fake_png(800, 800))
        res = image.generate(posts, p["_id"], images, bad, lambda s: None)
        ok(res.startswith("failed") and len(n) == 1 and not (images / f'{p["_id"]}.webp').exists(), "an unusable 200 answer is never retried")


def test_search_sitemap():
    import xml.etree.ElementTree as ET
    a = sample()
    b = sample(date="2026-12-15", slug="yomitan-lantern-night")
    out = build([a, b], "2026-12-15T05:00:00+09:00")
    raw = out["local-blog/sitemap.xml"]
    root = ET.fromstring(raw)
    locs = [e.text for e in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    site = CFG["site"]
    ok(locs == [site + "/local-blog/", f'{site}/local-blog/{b["_id"]}/', f'{site}/local-blog/{a["_id"]}/'],
       "sitemap lists the list page and each shown post, newest first: " + repr(locs))
    early = build([a, b], "2026-12-15T04:59:00+09:00")
    ok(f'{b["_id"]}/'.encode() not in early["local-blog/sitemap.xml"], "a post before 05:00 JST is not in the sitemap yet")
    ok(publish.allowed_write("local-blog/sitemap.xml") and not publish.allowed_write("sitemap.xml"),
       "only the local blog's own sitemap is written, never the site sitemap")
    with tempfile.TemporaryDirectory() as tmp:
        for rel, data in out.items():
            f = Path(tmp) / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        ok(set(publish.load_build(Path(tmp))) == set(out), "the publisher accepts the build with the sitemap")
        (Path(tmp) / "local-blog/index.html").write_bytes(out["local-blog/index.html"].replace(b'content="index,follow"', b'content="noindex,nofollow"'))
        try:
            publish.load_build(Path(tmp))
            ok(False, "a page that is not search-visible must be refused")
        except publish.Stop:
            pass


def test_place_and_aerial_map():
    p_plain = sample()
    out_plain = lb.build({p_plain["_id"]: p_plain}, CFG, {}, now=dt.datetime.fromisoformat("2026-12-14T05:00:00+09:00"), log=lambda m: None, shell=SHELL, maps_key="AIzaSyDummyKeyForUnitTest1234567890")
    html_plain = out_plain[f'local-blog/{p_plain["_id"]}/index.html'].decode()
    ok('class="olb-map"' not in html_plain and "<iframe" not in html_plain, "post without place hides map block")

    p_place = sample(place={"name": "座喜味城跡", "query": "座喜味城跡 沖縄県中頭郡読谷村字座喜味708-6"})
    ok(lb.validate_post(p_place, CFG) == [], "valid place accepted")
    for bad_place in (
        {"name": "座喜味城跡"},
        {"name": "", "query": "読谷村"},
        {"name": "座喜味城跡", "query": "読谷村", "zoom": 99},
        {"name": "座喜味城跡", "query": "https://example.com"},
    ):
        ok(bool(lb.validate_post(sample(place=bad_place), CFG)), f"bad place rejected: {bad_place}")

    out_nokey = lb.build({p_place["_id"]: p_place}, CFG, {}, now=dt.datetime.fromisoformat("2026-12-14T05:00:00+09:00"), log=lambda m: None, shell=SHELL, maps_key="")
    html_nokey = out_nokey[f'local-blog/{p_place["_id"]}/index.html'].decode()
    ok('class="olb-map-go"' in html_nokey and "座喜味城跡へ行く" in html_nokey and "<iframe" not in html_nokey,
       "place without maps key shows button only")

    dummy_key = "AIzaSyDummyKeyForUnitTest1234567890"
    out_key = lb.build({p_place["_id"]: p_place}, CFG, {}, now=dt.datetime.fromisoformat("2026-12-14T05:00:00+09:00"), log=lambda m: None, shell=SHELL, maps_key=dummy_key)
    html_key = out_key[f'local-blog/{p_place["_id"]}/index.html'].decode()
    ok("<iframe" in html_key and "https://www.google.com/maps/embed/v1/place" in html_key, "maps embed place iframe emitted")
    ok("maptype=satellite" in html_key and "zoom=18" in html_key and "language=ja" in html_key and "region=JP" in html_key and "solution_id" not in html_key,
       "satellite zoom=18 locale set and unsupported solution_id omitted")
    ok('referrerpolicy="strict-origin-when-cross-origin"' in html_key and "allowfullscreen" in html_key,
       "referrerpolicy and allowfullscreen set")
    ok('class="olb-map-go"' in html_key and "座喜味城跡へ行く" in html_key, "go button present alongside iframe")
    ok(html_key.index('class="olb-facts"') < html_key.index('class="olb-map"') < html_key.index("<section><h2>"),
       "map block placed directly after facts and before body sections")


def test_related_mobile_two_col():
    week = [sample(date=f"2026-12-{14 + i:02d}", slug=f"rel-{i}") for i in range(6)]
    out = build(week, "2026-12-20T12:00:00+09:00")
    html_page = out['local-blog/2026-12-19-rel-5/index.html'].decode()
    rel = html_page.split('class="olb-related"', 1)[1].split("</section>", 1)[0]
    ok(rel.count('class="olb-item"') == 4, "related section renders 4 cards for a 2x2 grid")
    css = out["local-blog/local-blog.css"].decode()
    js = out["local-blog/local-blog.js"].decode()
    ok("grid-template-columns:repeat(2,minmax(0,1fr))" in css, "related grid uses 2 columns")
    ok(".olb-related .olb-meta,.olb-related .olb-desc,.olb-block .olb-meta,.olb-block .olb-desc{display:none}" in css,
       "mobile related cards hide meta and description to show titles only")
    ok(".slice(0, 4)" in js, "spot/guide related block picks 4 cards")


def test_writer_and_filter_scroll():
    week = [sample(date=f"2026-12-{14 + i:02d}", slug=f"w-{i}") for i in range(6)]
    out = build(week, "2026-12-20T12:00:00+09:00")
    html_page = out['local-blog/2026-12-19-w-5/index.html'].decode()
    ok('class="olb-writer"' in html_page and "真栄田 まどか" in html_page and '/local-blog/writer-madoka.webp' in html_page
       and 'href="/writer/"' in html_page, "article includes writer card for Madoka Maeda")
    ok(html_page.index('class="olb-sources"') < html_page.index('class="olb-writer"') < html_page.index('class="olb-related"'),
       "writer card sits after sources and before related posts")
    avatar = out.get("local-blog/writer-madoka.webp", b"")
    ok(1000 < len(avatar) <= 30_000 and avatar[:4] == b"RIFF" and avatar[8:12] == b"WEBP", "writer avatar is a compact valid WebP")
    js = out["local-blog/local-blog.js"].decode()
    ok("prefers-reduced-motion" in js and "data-olb-clone" in js, "filter scroll respects reduced motion and clones pills cleanly")


def test_index_card_presentation_only():
    p = sample()
    files = build([p], "2026-12-14T13:00:00+09:00")
    index = files["local-blog/index.html"].decode()
    ok(index.count(lb.INDEX_CARD_STYLE) == 1, "only the index has its own list style")
    ok('grid-template-columns:40% minmax(0,1fr)' in index and '@media(max-width:720px)' in index,
       "mobile uses Kanto-style 40/60 horizontal cards")
    ok('grid-template-columns:repeat(3,minmax(0,1fr))' in index, "desktop keeps three columns")
    ok('data-olb-list' in index and p["title"] in index and p["description"] in index,
       "server-rendered accessible card content stays in HTML")
    ok(f'/local-blog/{p["_id"]}/' in index and 'loading="lazy"' in index,
       "existing article link and lazy image are preserved")
    style = lb.INDEX_CARD_STYLE
    try:
        lb.INDEX_CARD_STYLE = ""
        baseline = build([p], "2026-12-14T13:00:00+09:00")
    finally:
        lb.INDEX_CARD_STYLE = style
    ok(files.keys() == baseline.keys(), "list presentation does not add/remove generated paths")
    for path, data in files.items():
        if path == "local-blog/index.html":
            ok(data.replace(style.encode(), b"") == baseline[path],
               "the list is byte-identical apart from the scoped style")
        else:
            ok(data == baseline[path] and b"olb-index-card-style" not in data,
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
    print("PASS: config, checks, week batch, 05:00 gate, site header and footer, build, page additions, asset check, wave-deploy wait and image rules")
    return 0


if __name__ == "__main__":
    sys.exit(main())
