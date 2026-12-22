"""Offline unit tests for ops/kyushu-site-polish-20261220/publish.py."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish as pub  # noqa: E402


SAMPLE_ROBOTS = """User-agent: *
Disallow: /
Allow: /$
Allow: /blog/$
Allow: /assets/app.js$
Allow: /assets/base.css$
Allow: /assets/kyushu.css$
Allow: /local-blog/
Allow: /surf-magazine/
Sitemap: https://kyushu.rss7.net/sitemap.xml
Sitemap: https://kyushu.rss7.net/surf-magazine/sitemap.xml
""".encode("utf-8")


def make_main_page(
    path: str,
    title: str,
    canon: str,
    extra_body: str = "",
    copyright_text: str = "KYUSHU SURFER KS",
    legal_html: str = '<nav class="legal"><a href="../about/">サイト概要</a></nav>',
    menu_html: str = '<details class="menu"><summary aria-label="メニューを開く" title="メニュー"><span class="ks-ham" aria-hidden="true"><span></span><span></span><span></span></span></summary><nav aria-label="ポイント一覧"><a href="/local-blog/">地域ブログ</a><a href="../spots/kizakihama/">木崎浜</a></nav></details>',
) -> bytes:
    share_div = (
        '<div class="ks-share" data-share>'
        '<button class="ks-share-button" type="button" data-share-button>共有</button>'
        '<span data-share-status></span></div>'
    )
    return (
        '<!doctype html><html lang="ja"><head><meta charset="utf-8">'
        f'<link rel="canonical" href="{canon}">'
        f'<title>{title}</title>'
        '<link rel="stylesheet" href="/assets/ks-header-share-20261220.css">'
        '<script type="module" src="/assets/ks-header-share-20261220.js"></script>'
        '</head><body>'
        '<header class="site-header"><a class="brand" href="/"><img class="brand-mark" src="/assets/ks-logo-20261202.png"></a>'
        '<div class="ks-header-actions" data-header-share>'
        '<button class="ks-share-icon-btn" type="button" data-header-share-button></button>'
        '<span class="ks-share-toast" data-header-share-status hidden></span>'
        f'{menu_html}</div></header>'
        f'<main><h1>{title}</h1></main>{extra_body}'
        f'<footer class="site-footer">{share_div}{legal_html}<span>{copyright_text}</span></footer>'
        '</body></html>'
    ).encode("utf-8")


SAMPLE_BLOG = (
    '<!doctype html><html lang="ja"><head><meta charset="utf-8">'
    '<link rel="canonical" href="https://kyushu.rss7.net/blog/">'
    '<title>九州サーファーの予報ブログ｜九州サーファーKS</title>'
    '<meta name="description" content="木崎浜・青島・芥屋など九州13地点の今日・明日の波と風。朝9時の沖合モデルをもとにした予報記事。">'
    '<link rel="stylesheet" href="/assets/base.css"><link rel="stylesheet" href="/assets/kyushu.css">'
    '</head><body>'
    '<header class="site-header"><a class="brand" href="/"><img src="/assets/ks-logo-20261202.png" width="54" height="36" alt="KS"><span class="brand-copy">KYUSHU SURFER</span></a></header>'
    '<main class="ks-blog"><h1>九州サーファー 予報ブログ</h1></main>'
    '<footer class="site-footer"><a href="/">九州の波情報トップに戻る</a></footer>'
    '</body></html>'
).encode("utf-8")


def test_robots() -> None:
    patched = pub.patch_robots(SAMPLE_ROBOTS)
    text = patched.decode("utf-8")
    assert "Allow: /assets/\n" in text
    assert "Disallow: /" in text
    assert "Allow: /local-blog/" in text
    assert "Allow: /surf-magazine/" in text
    assert "Sitemap: https://kyushu.rss7.net/sitemap.xml" in text
    assert "Sitemap: https://kyushu.rss7.net/surf-magazine/sitemap.xml" in text
    # Idempotence
    assert pub.patch_robots(patched) == patched


def test_header_css() -> None:
    css = pub.patch_header_css(b"old").decode("utf-8")
    assert "min-width:44px;min-height:44px;width:44px;height:44px" in css
    assert "list-style:none" in css
    assert "::-webkit-details-marker{display:none}" in css
    assert "width:32px" not in css
    assert "width:36px" not in css
    assert pub.patch_header_css(css.encode("utf-8")) == css.encode("utf-8")


def test_main_pages_and_idempotence() -> None:
    mag = "<!--ks-surf-magazine--><section>MAG_TEST</section><!--/ks-surf-magazine-->"
    lb = "<!--ks-local-blog-cards--><section>LB_TEST</section><!--/ks-local-blog-cards-->"
    raw = make_main_page("spots/kizakihama/index.html", "木崎浜の波情報｜九州サーファーKS", "https://kyushu.rss7.net/spots/kizakihama/", mag + lb)
    out = pub.patch_html("spots/kizakihama/index.html", raw)
    s = out.decode("utf-8")
    assert mag in s and lb in s
    assert 'aria-current="page">木崎浜（宮崎）</a>' in s
    assert '<a class="ks-menu-guide" href="/guide/kizakihama/">GUIDE</a>' in s
    assert s.count('class="ks-menu-guide"') == 13
    assert s.count('<a class="ks-menu-spot" href="/spots/') == 13
    assert 'href="/guide/">サーフガイド</a><a href="/surf-magazine/" data-ks-surf-magazine-link>サーフィンマガジン</a><a href="/local-blog/" data-ks-local-blog-link>地域ブログ</a>' in s
    assert 'class="ks-share"' not in s
    assert len(re.findall(r'<nav class="legal">.*?</nav>', s)) == 1
    assert s.count('<a href="/about/">サイト概要</a>') == 1
    assert s.count('<a href="/privacy/">プライバシーポリシー</a>') == 1
    assert s.count('<a href="/contact/">お問い合わせ</a>') == 1
    assert s.count('<a href="/app/">アプリとして追加</a>') == 1
    assert '<meta property="og:image" content="https://kyushu.rss7.net/assets/ks-app-512.png">' in s
    assert '<meta name="twitter:card" content="summary">' in s
    assert pub.patch_html("spots/kizakihama/index.html", out) == out


def test_app_copyright_and_blog_upgrade() -> None:
    app_raw = make_main_page("app/index.html", "アプリとして追加｜九州サーファーKS", "https://kyushu.rss7.net/app/", copyright_text="KYUSHU SURFER KS · 開発プレビュー")
    app_out = pub.patch_html("app/index.html", app_raw).decode("utf-8")
    assert " · 開発プレビュー" not in app_out
    assert "<span>KYUSHU SURFER KS</span>" in app_out

    blog_out = pub.patch_html("blog/index.html", SAMPLE_BLOG)
    bs = blog_out.decode("utf-8")
    assert 'class="brand-mark"' in bs
    assert 'style="display:block;object-fit:contain;align-self:center"' in bs
    assert "ks-header-share-20261220.css" in bs
    assert "ks-header-share-20261220.js" in bs
    assert "data-header-share-button" in bs
    assert "九州13ポイント" in bs and "九州13ポイント サーフガイド" in bs
    assert "<span>KYUSHU SURFER KS</span>" in bs
    assert '<meta name="twitter:card" content="summary">' in bs
    assert bs.count('name="description"') == 1
    assert pub.patch_html("blog/index.html", blog_out) == blog_out


def test_build_plan_unique_descriptions() -> None:
    before: dict[str, bytes] = {
        pub.ROBOTS_PATH: SAMPLE_ROBOTS,
        pub.HEADER_CSS_PATH: b"old",
        "blog/index.html": SAMPLE_BLOG,
    }
    for p in sorted(pub.MAIN_TARGETS):
        url = pub.BASE_URL + "/" + ("" if p == "index.html" else p.removesuffix("index.html"))
        before[p] = make_main_page(p, f"Title {p}", url)
    after, changed = pub.build_plan(before)
    assert len(changed) == len(pub.ALLOWED)
    after2, changed2 = pub.build_plan(after)
    assert changed2 == []
    assert after2 == after


if __name__ == "__main__":
    test_robots()
    test_header_css()
    test_main_pages_and_idempotence()
    test_app_copyright_and_blog_upgrade()
    test_build_plan_unique_descriptions()
    print("OK: all site-polish offline unit tests passed.")
