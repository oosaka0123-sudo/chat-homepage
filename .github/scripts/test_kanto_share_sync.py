#!/usr/bin/env python3
"""Offline tests for kanto_share_sync (no network, no secrets)."""
import html
import urllib.parse

import kanto_share_sync as s

BASE = "https://kanto.rss7.net/"
CSS = b"/* Page share: new */.ks-share-row svg{width:18px}"
JS = b"/* Page share: X / LINE / Facebook */(function(){}());"
ASSETS = {"page-share.css": CSS, "page-share.js": JS}


def tags(css=CSS, js=JS):
    return (f'<link rel="stylesheet" href="/page-share.css?v={s.version(css)}">'
            f'<script defer src="/page-share.js?v={s.version(js)}"></script>')


def targets(url, title):
    u = urllib.parse.quote(url, safe="")
    t = urllib.parse.quote(title, safe="")
    links = [("x", f"https://x.com/intent/post?text={t}&url={u}", "Xで共有"),
             ("line", f"https://social-plugins.line.me/lineit/share?url={u}", "LINEで送る"),
             ("facebook", f"https://www.facebook.com/sharer/sharer.php?u={u}", "Facebookで共有")]
    out = "".join(f'<a class="ks-share-{k}" href="{html.escape(h)}" target="_blank" rel="noopener noreferrer" '
                  f'aria-label="{l}" title="{l}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M1 1"/></svg></a>'
                  for k, h, l in links)
    return out + (f'<button type="button" class="ks-share-copy" data-url="{html.escape(url)}" aria-label="URLをコピー" '
                  'title="URLをコピー"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 2"/></svg></button>')


def head_block(url, title="関東サーファーKS"):
    return ('<span class="ks-share-head"><button type="button" class="ks-share-toggle" aria-label="このページを共有" '
            'title="このページを共有" aria-expanded="false" aria-controls="ks-share-pop"><svg viewBox="0 0 24 24" '
            'aria-hidden="true" focusable="false"><circle cx="6" cy="12" r="2.6" fill="currentColor"/></svg></button>'
            '<span class="ks-share-pop" id="ks-share-pop" hidden><span class="ks-share-label" aria-hidden="true">SHARE</span>'
            '<span class="ks-share-row">' + targets(url, title) + '</span></span></span>')


def foot_block(url, title="関東サーファーKS"):
    return ('<div class="ks-share" role="group" aria-label="このページを共有"><p class="ks-share-label" aria-hidden="true">SHARE</p>'
            '<div class="ks-share-row">' + targets(url, title) + '</div>'
            '<span class="ks-page-share-status" role="status" aria-live="polite"></span></div>')


OLD = ('<button type="button" class="ks-page-share" aria-label="このページを共有" title="このページを共有"><svg viewBox="0 0 24 24">'
       '<circle cx="5.5" cy="12" r="3"/></svg></button><span class="ks-page-share-status" role="status" aria-live="polite"></span>')


def page(rel, *, head_tags="", head="", foot="", old=False, canonical=None):
    url = canonical or BASE + s.sync.route(rel)
    label = "SNSリンク・ページ共有" if old else "SNSリンク"
    return ('<!doctype html><html lang="ja"><head><meta charset="utf-8"><title>関東サーファーKS</title>'
            f'<link rel="canonical" href="{url}"><link rel="stylesheet" href="/scroll-effects.css?v=1">' + head_tags +
            '\n</head><body><header class="site-header"><a class="brand" href="./">KS</a>'
            '<nav class="sns-buttons" aria-label="公式SNS・系列サイト"><a href="https://www.instagram.com/x/">IG</a>'
            '<a href="https://www.facebook.com/x">FB</a>' + head + '</nav><button>menu</button></header>'
            '<main><p>本文 &amp; 波予報</p></main><footer class="site-footer"><span>KS</span>'
            f'<nav class="footer-sns" aria-label="{label}"><a href="https://www.instagram.com/x/">IG</a>'
            + (OLD if old else "") + '</nav>' + foot +
            '<nav class="footer-spot-nav"><a href="spots/kugenuma/">鵠沼</a></nav>'
            '<nav class="trust-links" aria-label="サイト情報"><a href="/model/">モデル紹介</a></nav></footer></body></html>\n')


def built(rel, **kw):
    url = BASE + s.sync.route(rel)
    return page(rel, head_tags=tags(), head=head_block(url), foot=foot_block(url), **kw).encode()


def parts(rel):
    return s.source_parts(rel, built(rel), ASSETS)


def rejects(fn, *args):
    try:
        fn(*args)
    except (RuntimeError, UnicodeDecodeError):
        return
    raise AssertionError("accepted: " + repr(args)[:200])


def run():
    assert len(s.PAGES) == 23 and len(set(s.PAGES)) == 23
    assert "contact/thanks/index.html" not in s.PAGES and "404.html" not in s.PAGES
    assert not s.allowed("blog/index.html") and not s.allowed("data/kugenuma.json")

    for rel in s.PAGES:
        p = parts(rel)
        want = built(rel)
        # A live page without share controls gets exactly the built page's three pieces.
        new, notes = s.patch(rel, page(rel).encode(), p)
        assert new == want, rel
        assert notes == ["head tags add", "header mark add", "footer SHARE add"], notes
        # Idempotent.
        assert s.patch(rel, new, p) == (new, [])
        # The old single footer button and older tags are replaced, label restored.
        url = BASE + s.sync.route(rel)
        old = page(rel, head_tags='<link rel="stylesheet" href="/page-share.css?v=aaaaaaaaaaaa">'
                   '<script defer src="/page-share.js?v=bbbbbbbbbbbb"></script>', old=True).encode()
        new, notes = s.patch(rel, old, p)
        assert new == want and "old footer share button removed" in notes, notes
        # An older copy of the new controls is replaced, never doubled.
        older = page(rel, head_tags=tags(b"/* old */", b"/* old */"), head=head_block(url, "古い題"),
                     foot=foot_block(url, "古い題")).encode()
        new, notes = s.patch(rel, older, p)
        assert new == want and notes == ["head tags replace", "header mark replace", "footer SHARE replace"], notes

    rel = "spots/kugenuma/index.html"
    p = parts(rel)
    url = BASE + "spots/kugenuma/"
    other = BASE + "spots/taito/"
    # Build checks: links for another page, scripts, handlers, foreign hosts, missing pieces.
    rejects(s.source_parts, rel, page(rel, head_tags=tags(), head=head_block(other), foot=foot_block(url)).encode(), ASSETS)
    rejects(s.source_parts, rel, page(rel, head_tags=tags(), head=head_block(url),
                                      foot=foot_block(url).replace("<p ", "<script>x</script><p ")).encode(), ASSETS)
    rejects(s.source_parts, rel, page(rel, head_tags=tags(), head=head_block(url).replace(
        "<button ", '<button onclick="x()" '), foot=foot_block(url)).encode(), ASSETS)
    rejects(s.source_parts, rel, page(rel, head_tags=tags(), head=head_block(url).replace(
        "https://social-plugins.line.me", "https://evil.example"), foot=foot_block(url)).encode(), ASSETS)
    rejects(s.source_parts, rel, page(rel, head_tags=tags(), head=head_block(url)).encode(), ASSETS)
    rejects(s.source_parts, rel, page(rel, head=head_block(url), foot=foot_block(url)).encode(), ASSETS)
    rejects(s.source_parts, rel, page(rel, head_tags=tags(b"/* x */"), head=head_block(url), foot=foot_block(url)).encode(), ASSETS)
    rejects(s.source_parts, rel, built(rel, canonical=other), ASSETS)
    # Live checks: wrong canonical, no or two SNS navs, stray share markup, missing page.
    rejects(s.patch, rel, page(rel, canonical=other).encode(), p)
    rejects(s.patch, rel, page(rel).replace('class="sns-buttons"', 'class="x"').encode(), p)
    rejects(s.patch, rel, page(rel).replace("</footer>", '<nav class="footer-sns"></nav></footer>').encode(), p)
    rejects(s.patch, rel, page(rel).replace("<main>", '<main><div class="ks-share-row"></div>').encode(), p)
    rejects(s.patch, rel, page(rel).replace("</head>", "</head></head>").encode(), p)
    rejects(s.patch, rel, None, p)
    rejects(s.patch, "blog/index.html", page("blog/index.html").encode(), p)
    # Every byte outside the share pieces is kept, including unusual neighbours.
    live = page(rel).replace("<main>", "<main>\r\n  <!-- 手作業の注記 -->").encode()
    new, _ = s.patch(rel, live, p)
    assert s.strip(rel, new.decode()) == live.decode()

    # LINE float's pinned CSS references the share toggle only to hide during the panel.
    line_style = '<style id="ks-line-float-style">\n.ks-line-float{position:fixed;right:calc(12px + env(safe-area-inset-right,0px));bottom:calc(12px + env(safe-area-inset-bottom,0px));z-index:20;width:56px;height:56px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1px;border:1px solid #69af23;border-radius:12px;background:#8bdd43;color:#15340a;text-decoration:none;box-shadow:0 4px 14px rgba(0,0,0,.35);font:700 10px/1.1 "Yu Gothic",sans-serif}\n.ks-line-float svg{display:block;width:30px;height:30px;flex:none;background:#166534;border-radius:8px}\n.ks-line-float:hover,.ks-line-float:focus-visible{background:#9be956;color:#15340a}\n.ks-line-float:focus-visible{outline:2px solid #fff;outline-offset:3px}\nbody:has(.menu-button[aria-expanded="true"],.ks-share-toggle[aria-expanded="true"])>.ks-line-float{display:none}\nbody:has(>.ks-line-float)>.site-footer{padding-bottom:calc(88px + env(safe-area-inset-bottom,0px))}\n@media print{.ks-line-float{display:none}}\n</style>'
    for slug in s.SLUGS:
        spot = f"spots/{slug}/index.html"
        fixture = page(spot).replace("</head>", line_style + "</head>").encode()
        updated, _ = s.patch(spot, fixture, parts(spot))
        assert line_style.encode() in updated and s.strip(spot, updated.decode()) == fixture.decode()
        assert s.patch(spot, updated, parts(spot)) == (updated, [])
        # No broad allowlist: reject altered styles, duplicates and stray HTML/JS.
        for bad in (
            fixture.replace(b"#8bdd43", b"#8bdd44"),
            fixture.replace(line_style.encode(), line_style.encode() * 2),
            fixture.replace(line_style.encode(), b"").replace(b"<main>", b"<main>"+line_style.encode()),
            fixture.replace(b"<main>", b'<main><div class="ks-share-row"></div>'),
            fixture.replace(b"<main>", b'<main><script>const x="ks-share-toggle";</script>'),
        ):
            rejects(s.patch, spot, bad, parts(spot))
    rejects(s.patch, "index.html", page("index.html").replace("</head>", line_style + "</head>").encode(), parts("index.html"))

    # Asset gate: the live share files must be the build's own, with matching versions.
    s.assets_gate(ASSETS, dict(ASSETS), tags())
    rejects(s.assets_gate, ASSETS, {"page-share.css": None, "page-share.js": JS}, tags())
    rejects(s.assets_gate, ASSETS, {"page-share.css": b"/* old */", "page-share.js": JS}, tags())
    rejects(s.assets_gate, ASSETS, dict(ASSETS), tags(b"/* other */"))
    print("PASS: 23 pages, three share pieces copied exactly, old button replaced, idempotent, "
          "other bytes kept, live share files must match the build, unexpected markup rejected")


if __name__ == "__main__":
    run()
