#!/usr/bin/env python3
"""Offline tests for kanto_region_blog.py (no network, no secrets)."""
import kanto_region_blog as m

POST = "/blog/2026-12-10-enoshima-shonan-no-hoseki/"


def block(cards=3, extra=""):
    items = "".join(
        f'<li class="ks-lb-card" data-region="shonan"><a href="{POST}"><span class="ks-lb-thumb">'
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630" aria-hidden="true" focusable="false">'
        '<defs><linearGradient id="g"><stop offset="0" stop-color="#123"/></linearGradient></defs>'
        '<rect width="1200" height="630" fill="url(#g)"/></svg></span>'
        '<span class="ks-lb-card-body"><span class="ks-lb-card-meta">2026-12-10 #湘南</span>'
        '<h3>江の島の話題</h3></span></a></li>' for _ in range(cards))
    return (m.START + '<section class="ks-rb"><style>.ks-rb{margin:0}</style><h2>湘南エリアの地域ブログ</h2>'
            f'<ul class="ks-lb-list">{items}</ul>{extra}<a href="/blog/#shonan">もっと見る</a></section>' + m.END)


def page(body="", footer=True):
    html = '<!doctype html><html><head><title>鵠沼</title></head><body><main>本文</main>' + body
    if footer:
        html += '<footer class="site-footer"><p>©</p></footer>'
    return (html + "</body></html>\n").encode()


def rejected(fn, *args):
    try:
        fn(*args)
    except (RuntimeError, UnicodeDecodeError):
        return
    raise AssertionError("Unsafe input accepted")


def run():
    rel = "spots/kugenuma/index.html"
    b = block()
    assert m.check_block(rel, b) == {POST.lstrip("/")}
    raw = page()
    new, changed = m.patch(rel, raw, b)
    text = new.decode()
    assert changed and text.count(m.START) == 1 and text.index(m.END) < text.index(m.FOOTER)
    assert text.replace(b, "") == raw.decode()  # nothing else changed
    assert text.count("<title") == 1  # spot pages keep exactly one title
    again, changed = m.patch(rel, new, b)
    assert not changed and again == new  # idempotent
    newer = block(2)
    upd, changed = m.patch(rel, new, newer)
    assert changed and upd.decode().replace(newer, "") == raw.decode()  # old block replaced, not stacked
    # Validation of the block from the build.
    for bad in ('<script>x</script>', '<a href="https://evil.example/">x</a>', '<img src="x" onerror="x">',
                '<a href="javascript:x">x</a>', '<title>x</title>', '<a href="/model/">x</a>',
                '<image href="data:image/png;base64,AA"/>', '<style>@import "x";</style>', '<iframe></iframe>',
                m.FOOTER, m.START):
        rejected(m.check_block, rel, block(extra=bad))
    rejected(m.check_block, rel, m.START + "x" * (m.MAX_BLOCK + 1) + m.END)
    # Live pages fail closed.
    rejected(m.patch, rel, page(footer=False), b)
    rejected(m.patch, rel, page(m.FOOTER), b)  # two footers
    rejected(m.patch, rel, page(m.START), b)  # broken markers
    rejected(m.patch, rel, page(b + b), b)  # two blocks
    rejected(m.patch, rel, b"\xff\xfe", b)
    # Plan over the 18 pages.
    assert len(m.PAGES) == 18 and m.allowed("guides/taito/index.html")
    assert not m.allowed("index.html") and not m.allowed("blog/index.html")
    build = {r: page(b) for r in m.PAGES}
    live = {r: page() for r in m.PAGES}
    stage, report = m.plan(build, live, lambda path: path == POST.lstrip("/"))
    assert set(stage) == set(m.PAGES) and all("update (3 cards)" in line for line in report)
    stage, _ = m.plan(build, {r: stage[r] for r in m.PAGES}, lambda path: True)
    assert stage == {}  # already current
    rejected(m.plan, build, live, lambda path: False)  # linked post missing live
    rejected(m.plan, build, {r: None for r in m.PAGES}, lambda path: True)
    empty = {r: page() for r in m.PAGES}  # build without blocks: nothing to do
    stage, report = m.plan(empty, live, lambda path: True)
    assert stage == {} and all("no region block" in line for line in report)
    print("PASS: region cards placed only before the footer, replaced not stacked, idempotent, "
          "plain markup only, linked posts must exist, 18-page allowlist")


if __name__ == "__main__":
    run()
