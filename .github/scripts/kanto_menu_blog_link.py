#!/usr/bin/env python3
"""Add a 「地域ブログ」 link to the site-information menus of existing live Kanto pages.

Pages: home, about, contact, privacy, the nine spot pages and the nine guide pages
on https://kanto.rss7.net/ (Lolipop). In each page the link is inserted right
before the 「サイト概要」 link of every block labelled サイト情報 (the header menu
and the footer). Nothing else changes: removing the inserted bytes gives the live
page back exactly. A block that already links to the blog is left alone.

Modes:
  --plan-public   read-only: fetch the live pages over HTTPS, plan, print. No secrets.
  (no argument)   publish over FTPS with backup, byte verification and restore.
Safety: no remote deletes (only this run's own temp files); fail closed when a
page's markup is not exactly as expected; shares the Kanto Lolipop lock.
"""
import re
import sys

import kanto_blog_sync as sync
import kanto_model_sync as model

SLUGS = model.SLUGS
PAGES = (("index.html", "about/index.html", "contact/index.html", "privacy/index.html")
         + tuple(f"spots/{x}/index.html" for x in SLUGS)
         + tuple(f"guides/{x}/index.html" for x in SLUGS))
LABEL = "地域ブログ"
BLOCK = re.compile(r'(<(div|nav)\b[^>]*\baria-label="サイト情報"[^>]*>)(\s*)'
                   r'(?:<a href="[^"<>]*blog/">地域ブログ</a>)?<a href="([^"<>]*)about/">サイト概要</a>')
need = sync.need


def allowed(rel):
    return rel in PAGES


def patch(rel, raw):
    """Return (new bytes, number of links inserted). Raises on unexpected markup."""
    text = raw.decode("utf-8")
    matches = list(BLOCK.finditer(text))
    need(1 <= len(matches) <= 2, f"{rel}: expected 1-2 サイト情報 blocks, found {len(matches)}")
    inserts = []  # (position in the original text, inserted string)
    for m in matches:
        tag, prefix = m.group(2), m.group(4)
        need(prefix in ("", "./", "/", "../", "../../"), f"{rel}: unexpected link prefix {prefix!r}")
        end = text.find("</" + tag + ">", m.end())
        need(end != -1, f"{rel}: unclosed サイト情報 block")
        block = text[m.start():end]
        if ">" + LABEL + "</a>" in block or 'href="' + prefix + 'blog/"' in block:
            continue  # already linked
        inserts.append((m.end(3), f'<a href="{prefix}blog/">{LABEL}</a>'))
    parts, last = [], 0
    for at, html in inserts:
        parts += [text[last:at], html]
        last = at
    new = "".join(parts + [text[last:]])
    # Proof: dropping exactly the inserted strings gives the live page back.
    rebuilt, cursor = [], 0
    offset = 0
    for at, html in inserts:
        pos = at + offset
        need(new[pos:pos + len(html)] == html, f"{rel}: insertion check failed")
        rebuilt.append(new[cursor:pos]); cursor = pos + len(html); offset += len(html)
    rebuilt.append(new[cursor:])
    need("".join(rebuilt) == text, f"{rel}: patch changed more than the inserted links")
    return new.encode("utf-8"), len(inserts)


def plan(pages):
    stage, report = {}, []
    for rel in PAGES:
        raw = pages[rel]
        need(raw is not None, "Live page missing: " + rel)
        new, added = patch(rel, raw)
        report.append((rel, added))
        stage[rel] = new
    return stage, report


def main():
    import test_kanto_menu_blog_link
    test_kanto_menu_blog_link.run()
    if sys.argv[1:] == ["--self-test"]:
        return
    if sys.argv[1:] == ["--plan-public"]:
        pages = {rel: sync.public(rel, allowed) for rel in PAGES}
        stage, report = plan(pages)
        for rel, added in report:
            print(f"{rel}: +{added} link(s)")
        print(f"PLAN OK: {sum(a for _, a in report)} links to add on {sum(1 for _, a in report if a)} pages")
        return
    need(model.FTP_USER and model.FTP_PASSWORD, "FTPS secrets required")
    with sync.Store(allowed) as store:
        before = sync.snapshot(store, PAGES, lambda rel: sync.public(rel, allowed))
    stage, report = plan(before)
    for rel, added in report:
        print(f"{rel}: +{added} link(s)")
    sync.transaction(lambda: sync.Store(allowed), lambda rel: sync.public(rel, allowed), before, stage)


if __name__ == "__main__":
    main()
