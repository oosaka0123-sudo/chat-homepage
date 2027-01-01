#!/usr/bin/env python3
"""Offline tests for kanto_blog_sync.py (no network, no secrets)."""
import datetime as dt

import kanto_blog_sync as s

B = s.BASE


def page(canonical, extra=""):
    return (f'<!doctype html><html><head><link rel="canonical" href="{canonical}">{extra}'
            '</head><body></body></html>').encode()


def post(slug):
    return page(B + f"blog/{slug}/", '<script type="application/ld+json">{"@type":"BlogPosting"}</script>')


def sitemap(urls):
    return (b'<?xml version="1.0" encoding="UTF-8"?>\n'
            b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + b"".join(b"  <url><loc>" + u.encode() + b"</loc></url>\n" for u in urls)
            + b"</urlset>\n")


LIVE_BASE = [B, B + "spots/kugenuma/", B + "about/", B + "guides/kugenuma/"]
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 20
WEBP = b"RIFF\x00\x10\x00\x00WEBPVP8 " + b"x" * 2000
MANIFEST_OK = b'{"start_url":"/","scope":"/","icons":[{"src":"/app-icons/icon-192.png"},{"src":"/app-icons/icon-512.png"}]}'


def source(slugs):
    files = {s.BLOG_INDEX: page(B + "blog/"), s.MODEL_PAGE: page(B + "model/")}
    files[s.MODEL_PORTRAIT] = b"RIFF" + b"\0" * 4 + b"WEBP" + b"x" * 2000
    for rel in s.MODEL_PHOTOS:
        files[rel] = JPEG
    for rel in s.SHARE_ASSETS:
        files[rel] = b"/* share */\n"
    files[s.MANIFEST] = MANIFEST_OK
    for slug in slugs:
        files[f"blog/{slug}/index.html"] = post(slug)
    files[s.SITEMAP] = sitemap(LIVE_BASE + [B + "model/", B + "blog/"] + [B + f"blog/{x}/" for x in slugs])
    return files


def rejected(fn, *args):
    try:
        fn(*args)
    except (RuntimeError, ValueError, KeyError, UnicodeDecodeError):
        return
    raise AssertionError("Unsafe input accepted: " + fn.__name__)


class FakeStore:
    def __init__(self, disk, fail_on=None):
        self.disk, self.fail_on = disk, fail_on

    def __call__(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self, rel):
        assert s.managed_rel(rel)
        return self.disk.get(rel)

    def put(self, rel, data):
        assert s.managed_rel(rel)
        if rel == self.fail_on:
            self.fail_on = None  # fail once, like a dropped transfer
            self.disk[rel] = b"partial"
            raise RuntimeError("simulated transfer failure")
        self.disk[rel] = data


def test_validate():
    one = "2026-12-10-enoshima-shonan-no-hoseki"
    files = source([one])
    assert s.validate_source(files) == [B + f"blog/{one}/"]
    bad = dict(files); bad["blog/evil.php"] = b"<?php"
    rejected(s.validate_source, bad)
    bad = dict(files); bad[f"blog/{one}/index.html"] = page(B + "blog/other/")
    rejected(s.validate_source, bad)
    bad = dict(files); bad[s.MODEL_PORTRAIT] = b"GIF89a"
    rejected(s.validate_source, bad)
    bad = dict(files); bad["media/model-sea.jpg"] = b"GIF89a"
    rejected(s.validate_source, bad)
    bad = dict(files); bad[s.SITEMAP] = sitemap(LIVE_BASE + [B + "model/", B + "blog/"])
    rejected(s.validate_source, bad)
    bad = dict(files); del bad[s.MODEL_PAGE]
    rejected(s.validate_source, bad)
    bad = dict(files); del bad["page-share.css"]
    rejected(s.validate_source, bad)
    bad = dict(files); bad["page-share.js"] = b"<!doctype html>404"
    rejected(s.validate_source, bad)
    assert s.managed_rel("page-share.css") and not s.managed_rel("styles.css")
    assert s.managed_rel("kanto.webmanifest") and not s.managed_rel("app/index.html")
    bad = dict(files); bad[s.MANIFEST] = b'{"start_url":"/","scope":"/","icons":[{"src":"https://evil.example/x.png"}]}'
    rejected(s.validate_source, bad)
    bad = dict(files); del bad[s.MANIFEST]
    rejected(s.validate_source, bad)
    assert not s.managed_rel("index.html") and not s.managed_rel("spots/kugenuma/index.html")
    assert not s.managed_rel("blog/../index.html") and not s.managed_rel("data/index.json")
    # A post's generated image: WebP only, next to an existing post, size-limited.
    hero = f"blog/{one}/hero.webp"
    ok = dict(files); ok[hero] = WEBP
    assert s.validate_source(ok) == [B + f"blog/{one}/"] and s.managed_rel(hero)
    for data in (b"<svg>" + b"x" * 2000, b"RIFF" + b"x" * (s.MAX_HERO + 1), b"RIFF0000WEBP"):
        bad = dict(files); bad[hero] = data
        rejected(s.validate_source, bad)
    bad = dict(files); bad["blog/2026-12-11-other/hero.webp"] = WEBP
    rejected(s.validate_source, bad)
    bad = dict(files); bad[f"blog/{one}/hero.png"] = WEBP
    rejected(s.validate_source, bad)
    assert not s.managed_rel("blog/hero.webp") and not s.managed_rel(f"blog/{one}/x.webp")
    print("PASS: source validation and allowlist")


def test_sitemap_and_plan():
    a, b, c = "2026-12-10-a-post", "2026-12-11-b-post", "2026-12-12-c-post"
    live = sitemap(LIVE_BASE)
    out = s.patch_sitemap(live, [B + f"blog/{a}/"])
    assert s.sitemap_urls(out) == LIVE_BASE + [B + "model/", B + "blog/", B + f"blog/{a}/"]
    assert s.patch_sitemap(out, [B + f"blog/{a}/"]) == out  # idempotent
    out2 = s.patch_sitemap(out, [B + f"blog/{b}/", B + f"blog/{a}/"])
    assert s.sitemap_urls(out2)[:len(LIVE_BASE)] == LIVE_BASE
    stage = s.plan(source([a, b]), [B + f"blog/{b}/", B + f"blog/{a}/"], out)
    assert set(stage) == {s.BLOG_INDEX, s.MODEL_PAGE, s.SITEMAP, *s.MODEL_PHOTOS, s.MODEL_PORTRAIT, *s.SHARE_ASSETS, s.MANIFEST,
                          f"blog/{a}/index.html", f"blog/{b}/index.html"}
    withimg = source([a, b]); withimg[f"blog/{a}/hero.webp"] = WEBP
    stage = s.plan(withimg, [B + f"blog/{b}/", B + f"blog/{a}/"], out)
    assert stage[f"blog/{a}/hero.webp"] == WEBP and f"blog/{b}/hero.webp" not in stage
    order = s.upload_order(stage)
    assert order.index(f"blog/{a}/hero.webp") < order.index(f"blog/{a}/index.html")  # image before its page
    assert s.missing_assets({f"blog/{a}/index.html": b'<img src="hero.webp">', f"blog/{a}/hero.webp": WEBP},
                            lambda p: False) == []
    assert s.missing_assets({f"blog/{a}/index.html": b'<img src="hero.webp">'}, lambda p: False) == \
        [f"blog/{a}/hero.webp"]
    # A post removed from the source is replaced by a noindex page, not deleted.
    live3 = s.patch_sitemap(live, [B + f"blog/{x}/" for x in (a, b, c)])
    stage = s.plan(source([a, b]), [B + f"blog/{a}/", B + f"blog/{b}/"], live3)
    assert b"noindex" in stage[f"blog/{c}/index.html"]
    assert B + f"blog/{c}/" not in s.sitemap_urls(stage[s.SITEMAP])
    many = s.patch_sitemap(live, [B + f"blog/2026-12-0{i}-p/" for i in range(1, 6)])
    rejected(s.plan, source([]), [], many)
    rejected(s.patch_sitemap, b"<urlset></urlset>", [])
    assert s.upload_order([s.SITEMAP, s.BLOG_INDEX, "blog/x/index.html", "page-share.js"]) == \
        ["page-share.js", "blog/x/index.html", s.BLOG_INDEX, s.SITEMAP]
    print("PASS: sitemap patch keeps other lines, withdrawal limit, upload order")


def test_assets():
    html = ('<link rel="canonical" href="https://kanto.rss7.net/blog/x/">'
            '<link rel="stylesheet" href="../../styles.css?v=1"><link rel="stylesheet" href="/page-share.css?v=2">'
            '<link rel="preconnect" href="https://fonts.example/"><script src="/page-share.js?v=3"></script>'
            '<img src="/media/model-sea.jpg" alt=""><a href="/about/">x</a>')
    assert s.local_assets("blog/x/index.html", html) == {
        "styles.css", "page-share.css", "page-share.js", "media/model-sea.jpg"}
    rejected(s.local_assets, "blog/index.html", '<script src="../../../etc/x.js"></script>')
    stage = {"blog/x/index.html": html.encode(), "page-share.css": b"/**/"}
    live = {"styles.css", "media/model-sea.jpg"}
    assert s.missing_assets(stage, live.__contains__) == ["page-share.js"]
    stage["page-share.js"] = b"/**/"
    assert s.missing_assets(stage, live.__contains__) == []
    stage[s.MANIFEST] = MANIFEST_OK
    assert s.missing_assets(stage, live.__contains__) == ["app-icons/icon-192.png", "app-icons/icon-512.png"]
    live |= {"app-icons/icon-192.png", "app-icons/icon-512.png"}
    assert s.missing_assets(stage, live.__contains__) == []
    print("PASS: every same-site asset of a published page is staged or already live")


def test_transaction():
    a = "2026-12-10-a-post"
    files = source([a])
    live = {s.SITEMAP: sitemap(LIVE_BASE)}
    stage = s.plan(files, [B + f"blog/{a}/"], live[s.SITEMAP])
    before = {rel: live.get(rel) for rel in stage}
    disk = dict(live)
    store = FakeStore(disk)
    changed = s.transaction(store, lambda rel: disk.get(rel), before, stage)
    assert changed[-1] == s.SITEMAP and all(disk[r] == stage[r] for r in stage)
    assert s.transaction(store, lambda rel: disk.get(rel), dict(disk), stage) == []
    # Failure on the sitemap: existing sitemap restored, new files left (no deletes).
    disk = dict(live)
    store = FakeStore(disk, fail_on=s.SITEMAP)
    try:
        s.transaction(store, lambda rel: disk.get(rel), before, stage)
    except RuntimeError:
        pass
    else:
        raise AssertionError("Failure was hidden")
    assert disk[s.SITEMAP] == live[s.SITEMAP] and s.BLOG_INDEX in disk
    # Production changed between backup and write: nothing is written.
    disk = dict(live); disk[s.SITEMAP] = b"changed"
    store = FakeStore(disk)
    rejected(s.transaction, store, lambda rel: disk.get(rel), before, stage)
    assert s.BLOG_INDEX not in disk
    print("PASS: verified upload, idempotent rerun, rollback without deletes, concurrent change refused")


def test_select():
    now = dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.timezone.utc)
    def run(i, **kw):
        r = {"id": i, "status": "completed", "conclusion": "success", "head_branch": "main",
             "event": "workflow_dispatch", "head_sha": "a" * 40,
             "path": ".github/workflows/deploy-pages.yml", "created_at": "2026-12-10T10:00:00Z"}
        r.update(kw)
        return r
    def api_for(runs):
        return lambda route: {"sha": "a" * 40} if route == "commits/main" else {"workflow_runs": runs}
    assert s.select_source(api_for([run(1), run(2, created_at="2026-12-10T11:00:00Z")]), now)["id"] == 2
    assert s.select_source(api_for([run(1, head_sha="b" * 40)]), now) is None
    assert s.select_source(api_for([run(1, event="pull_request")]), now) is None
    assert s.select_source(api_for([run(1, conclusion="failure")]), now) is None
    assert s.select_source(api_for([run(1, created_at="2026-11-01T00:00:00Z")]), now) is None
    print("PASS: source run selection (current main only, no PR builds, no stale builds)")


def test_line_release():
    files = source([])
    files[s.LINE_PAGE] = page(B + "line/", s.LINE_IMAGE + ''.join(
        f'href="https://line.me/ti/g2/test{i}"' for i in range(4)))
    rejected(s.validate_source, files)
    files[s.LINE_IMAGE] = JPEG * 100
    rejected(s.validate_source, files)
    files[s.SITEMAP] = sitemap(LIVE_BASE + [B + "model/", B + "blog/", B + "line/"])
    posts = s.validate_source(files)
    rejected(s.validate_source, {**files, s.LINE_PAGE: files[s.LINE_PAGE].replace(b"test3", b"test2")})
    stage = s.plan(files, posts, sitemap(LIVE_BASE))
    order = s.upload_order(stage)
    assert order.index(s.LINE_IMAGE) < order.index(s.LINE_PAGE) < order.index(s.MODEL_PAGE)
    assert s.sitemap_urls(stage[s.SITEMAP]).count(B + "line/") == 1
    assert s.patch_sitemap(stage[s.SITEMAP], posts) == stage[s.SITEMAP]
    assert not s.managed_rel("line/other.html")
    rejected(s.validate_source, {**files, s.LINE_IMAGE: b"broken"})
    rejected(s.validate_source, {**files, s.LINE_PAGE: page(B + "other/")})


def run():
    test_line_release()
    test_validate()
    test_sitemap_and_plan()
    test_assets()
    test_transaction()
    test_select()


if __name__ == "__main__":
    run()
