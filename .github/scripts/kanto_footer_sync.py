#!/usr/bin/env python3
"""Synchronize the common site-information footer on existing Kanto pages only.

Blog and model pages are already published in full by kanto_blog_sync.
The main/spot/guide/info/app pages are maintained by partial publishers,
so copy just the reviewed site-information navigation, leaving other bytes intact.
"""
import re
import sys
from urllib.parse import urljoin

import kanto_blog_sync as sync
import kanto_model_sync as model

PAGES = ("index.html",) + tuple(f"{kind}/{slug}/index.html" for kind in ("spots", "guides") for slug in model.SLUGS) + tuple(f"{slug}/index.html" for slug in ("about", "contact", "privacy", "contact/thanks", "app"))
LINKS = (("/blog/", "地域ブログ"), ("/about/", "サイト概要"), ("/model/", "モデル紹介"), ("/contact/", "お問い合わせ"), ("/privacy/", "プライバシー"), ("/app/", "アプリとして追加"))
WITH_LINE = LINKS[:1] + (("/line/", "サーフィン仲間募集"),) + LINKS[1:]


def absolute(items):
    return tuple((urljoin(sync.BASE, href), label) for href, label in items)


FOOT = re.compile(r'<footer class="site-footer">.*?</footer>', re.S)
NAV = re.compile(r'<nav class="trust-links" aria-label="サイト情報">.*?</nav>', re.S)
LINK = re.compile(r'<a href="([^"]+)">([^<]+)</a>')
need = sync.need


def allowed(rel):
    return rel in PAGES


def nav_of(rel, raw):
    need(raw is not None, "Missing live/source page: " + rel)
    page = raw.decode("utf-8")
    foot = list(FOOT.finditer(page))
    need(len(foot) == 1, "Expected one site footer: " + rel)
    nav = list(NAV.finditer(foot[0].group()))
    need(len(nav) == 1, "Expected one site-information navigation: " + rel)
    start = foot[0].start() + nav[0].start()
    end = foot[0].start() + nav[0].end()
    inner = nav[0].group().split(">", 1)[1][:-6]
    links = LINK.findall(inner)
    need(not LINK.sub("", inner).strip(), "Unexpected markup in site-info navigation: " + rel)
    base = sync.BASE + sync.route(rel)
    resolved = tuple((urljoin(base, href), label) for href, label in links)
    expected = tuple((urljoin(sync.BASE, href), label) for href, label in LINKS)
    # Known old navigation lacks only the model; reject other unreviewed changes.
    legacy = expected[:2] + expected[3:]
    valid = resolved in (absolute(WITH_LINE), expected, legacy, expected[:-1], legacy[:-1])
    if not valid and rel in ("contact/thanks/index.html", "app/index.html"):
        # Older utility pages predate the blog/model/app navigation. Accept only
        # known same-site links and labels, even if a legacy relative URL has
        # one incorrect directory level. Never accept unknown or external links.
        by_label = {label: href for href, label in LINKS}
        labels = [label for _, label in links]
        valid = (bool(labels) and len(set(labels)) == len(labels)
                 and {"サイト概要", "プライバシー"}.issubset(labels)
                 and all(label in by_label and
                         href in (by_label[label], by_label[label][1:],
                                  "../" + by_label[label][1:],
                                  "../../" + by_label[label][1:])
                         for href, label in links))
    need(valid, "Unexpected site-info links: " + rel + " " + repr(links))
    return page, start, end, resolved


def canonical(source):
    _, _, _, links = nav_of("index.html", source)
    items = WITH_LINE if links == absolute(WITH_LINE) else LINKS
    need(links == absolute(items), "Unexpected reviewed navigation")
    return '<nav class="trust-links" aria-label="サイト情報">' + "".join(
        f'<a href="{href}">{label}</a>' for href, label in items) + '</nav>'


def patch(rel, raw, nav):
    need(allowed(rel), "Footer path outside Kanto allowlist")
    page, start, end, previous = nav_of(rel, raw)
    if previous == absolute(WITH_LINE) and 'href="/line/"' not in nav:
        return raw
    updated = page[:start] + nav + page[end:]
    result = updated.encode("utf-8")
    check, a, b, links = nav_of(rel, result)
    need(check[:a] == page[:start] and check[b:] == page[end:], "Non-navigation content changed")
    need(check[a:b] == nav and links in (absolute(LINKS), absolute(WITH_LINE)), "Footer link verification failed")
    return result


def self_test():
    assert len(PAGES) == 24 and len(set(PAGES)) == 24
    def fixture(links):
        return ('<main>本文</main><footer class="site-footer"><p>既存</p>'
                '<nav class="trust-links" aria-label="サイト情報">' +
                ''.join(f'<a href="{href}">{label}</a>' for href,label in links) +
                '</nav><p>既存の別導線</p></footer>').encode()
    nav = canonical(fixture(LINKS))
    new_nav = canonical(fixture(WITH_LINE))
    updated = patch("index.html", fixture(LINKS), new_nav)
    assert updated == fixture(WITH_LINE) and patch("index.html", updated, nav) == updated
    for rel in PAGES:
        for old_links in (LINKS[:2] + LINKS[3:], LINKS[:-1], LINKS[:2] + LINKS[3:-1]):
            old = fixture(old_links)
            new = patch(rel, old, nav)
            assert new == fixture(LINKS) and patch(rel, new, nav) == new
    utility = fixture((("../about/", "サイト概要"), ("../privacy/", "プライバシー")))
    assert patch("contact/thanks/index.html", utility, nav) == fixture(LINKS)
    for bad in (None, b'<main>x</main>', fixture(LINKS)+fixture(LINKS), fixture(LINKS+(("/other/","other"),))):
        try:
            patch("index.html", bad, nav)
        except (RuntimeError, UnicodeDecodeError):
            continue
        raise AssertionError("Unexpected footer accepted")
    print("PASS: 24 allowed pages, model link, identical navigation, other bytes preserved, idempotence, malformed rejection")


def main():
    self_test()
    if sys.argv[1:] == ["--self-test"]:
        return
    need(model.TOKEN, "Action token required")
    run = sync.select_source()
    if run is None:
        print("::notice::No successful current-main Kanto Pages build; no footer changes.")
        return
    with model.source_artifact(run) as archive:
        nav = canonical(model.extract_member(archive, "index.html"))
    need(sync.public_exists("model/") and sync.public_exists("app/"), "Model and app pages must be live before linking")
    if 'href="/line/"' in nav:
        need(sync.public_exists("line/"), "LINE page must be live before linking")
    fetch = lambda rel: sync.public(rel, allowed)
    if sys.argv[1:] == ["--plan-public"]:
        before = {rel: fetch(rel) for rel in PAGES}
    else:
        need(model.FTP_USER and model.FTP_PASSWORD, "FTPS secrets required")
        with sync.Store(allowed) as store:
            before = sync.snapshot(store, PAGES, fetch)
    stage = {rel: patch(rel, before[rel], nav) for rel in PAGES}
    changed = {rel: raw for rel, raw in stage.items() if raw != before[rel]}
    print(f"Footer plan: {len(changed)} changes across {len(PAGES)} Kanto pages")
    if sys.argv[1:] == ["--plan-public"]:
        return
    if changed:
        sync.transaction(lambda: sync.Store(allowed), fetch,
                         {rel: before[rel] for rel in changed}, changed)
    for rel in PAGES:
        raw = fetch(rel)
        need(raw == stage[rel], "Final public footer verification failed: " + rel)
    print("PASS: all 24 public page footers verified; blog/model handled by full sync")


if __name__ == "__main__":
    main()
