#!/usr/bin/env python3
"""Offline tests for kanto_menu_blog_link.py (no network, no secrets)."""
import kanto_menu_blog_link as m


def live(prefix, footer_prefix=None, footer=True):
    fp = prefix if footer_prefix is None else footer_prefix
    html = ('<!doctype html><html><body><header><nav class="site-menu" id="site-menu" hidden>'
            f'<a href="{prefix or "./"}">ホーム</a>'
            '<div class="menu-info-group" role="group" aria-label="サイト情報">'
            f'<a href="{prefix}about/">サイト概要</a><a href="{prefix}contact/">お問い合わせ</a></div></nav></header>'
            '<main>本文 サイト概要</main><footer>')
    if footer:
        html += (f'<nav class="trust-links" aria-label="サイト情報">\n  <a href="{fp}about/">サイト概要</a>'
                 f'<a href="{fp}privacy/">プライバシー</a><a href="/app/">アプリとして追加</a></nav>')
    return (html + '</footer></body></html>\n').encode()


def rejected(fn, *args):
    try:
        fn(*args)
    except (RuntimeError, UnicodeDecodeError):
        return
    raise AssertionError("Unsafe input accepted")


def run():
    raw = live("../../")
    new, added = m.patch("spots/kugenuma/index.html", raw)
    assert added == 2
    assert new.decode().count('<a href="../../blog/">地域ブログ</a><a href="../../about/">サイト概要</a>') == 2
    assert new.decode().count('\n  <a href="../../blog/">地域ブログ</a><a href="../../about/">サイト概要</a>') == 1
    assert new.replace('<a href="../../blog/">地域ブログ</a>'.encode(), b"") == raw
    again, added = m.patch("spots/kugenuma/index.html", new)
    assert added == 0 and again == new  # idempotent
    new, added = m.patch("index.html", live("", "/"))
    assert added == 2 and '<a href="blog/">' in new.decode() and '<a href="/blog/">' in new.decode()
    new, added = m.patch("about/index.html", live("../", footer=False))
    assert added == 1
    # Fail closed on anything unexpected.
    rejected(m.patch, "index.html", b"<html><body>no menu</body></html>")
    rejected(m.patch, "index.html", live("https://evil.example/"))
    rejected(m.patch, "index.html", live("") + live(""))  # four blocks
    rejected(m.patch, "index.html", b"\xff\xfe")
    assert m.allowed("guides/taito/index.html") and not m.allowed("blog/index.html")
    assert not m.allowed("sitemap.xml") and len(m.PAGES) == 22
    stage, report = m.plan({rel: live("../../") for rel in m.PAGES})
    assert set(stage) == set(m.PAGES) and all(a == 2 for _, a in report)
    rejected(m.plan, {rel: None for rel in m.PAGES})
    print("PASS: menu link inserted only before サイト概要, idempotent, fail closed, 22-page allowlist")


if __name__ == "__main__":
    run()
