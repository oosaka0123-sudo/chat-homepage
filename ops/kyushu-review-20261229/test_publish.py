"""Offline unit tests for ops/kyushu-review-20261229/publish.py."""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish as pub


class KyushuReviewPublishTests(unittest.TestCase):
    def test_spot_html_patch_and_idempotence(self):
        raw = (
            '<!doctype html><html lang="ja"><head><title>木崎浜の波情報｜九州サーファーKS</title>'
            '<meta name="description" content="木崎浜の波情報です。">'
            '<meta property="og:title" content="木崎浜の波情報｜九州サーファーKS">'
            '<link rel="stylesheet" href="../../assets/base.css">'
            '<link rel="stylesheet" href="../../assets/kyushu.css">'
            '<link rel="stylesheet" href="/assets/ks-header-share-20261220.css">'
            '<script type="module" src="../../assets/app.js?v=ks-graphs-20261214"></script></head>'
            '<body><main><section class="hero"><h1>木崎浜</h1></section>'
            '<div class="notice">長文のお知らせです。</div>'
            '<div class="forecast-shell" data-windy data-wind-url="https://embed.windy.com/embed2.html?overlay=wind" data-waves-url="https://embed.windy.com/embed2.html?overlay=waves">'
            '<iframe title="Windy" src="https://embed.windy.com/embed2.html?overlay=wind"></iframe></div>'
            '<div class="ks-access-frame"><iframe title="木崎浜航空写真" src="https://www.google.com/maps?q=31.8,131.4&amp;output=embed" loading="lazy"></iframe>'
            '<a class="ks-map-open" href="https://www.google.com/maps?q=31.8,131.4">マップで開く</a></div>'
            '<!--ks-surf-magazine--><section>MAG</section><!--/ks-surf-magazine-->'
            '<!--ks-local-blog-cards--><section>BLOG</section><!--/ks-local-blog-cards-->'
            '</main></body></html>'
        ).encode("utf-8")
        out = pub.patch_html("spots/kizakihama/index.html", raw)
        text = out.decode("utf-8")
        self.assertIn('href="../../assets/base.css?v=20261229b"', text)
        self.assertIn('href="../../assets/kyushu.css?v=20261229b"', text)
        self.assertIn('href="/assets/ks-header-share-20261220.css?v=20261229b"', text)
        self.assertIn('src="../../assets/app.js?v=20261229b"', text)
        self.assertIn('property="og:site_name"', text)
        self.assertIn('"@type":"BreadcrumbList"', text)
        self.assertIn('class="ks-quick-jump"', text)
        self.assertIn('<details class="notice notice-fold">', text)
        self.assertIn("data-load-windy", text)
        self.assertIn("data-load-map", text)
        self.assertNotIn("<iframe", text)
        self.assertIn("<!--ks-surf-magazine--><section>MAG</section><!--/ks-surf-magazine-->", text)
        self.assertIn("<!--ks-local-blog-cards--><section>BLOG</section><!--/ks-local-blog-cards-->", text)
        # Idempotent
        self.assertEqual(pub.patch_html("spots/kizakihama/index.html", out), out)

    def test_home_and_blog_jsonld(self):
        home_raw = b'<head><title>Home</title><meta name="description" content="desc"></head><body><div class="notice">n</div></body>'
        home_out = pub.patch_html("index.html", home_raw).decode("utf-8")
        blocks = [json.loads(m.group(1)) for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', home_out)]
        self.assertEqual([b["@type"] for b in blocks], ["WebSite", "BreadcrumbList"])
        self.assertIn('<details class="notice notice-fold">', home_out)

        blog_raw = b'<head><meta name="robots" content="index,follow"><title>Blog</title><meta name="description" content="b"></head><body></body>'
        blog_out = pub.patch_html("blog/index.html", blog_raw).decode("utf-8")
        self.assertIn('"@type":"BreadcrumbList"', blog_out)
        self.assertNotIn("noindex", blog_out.lower())

    def test_guide_typo_and_aria_current(self):
        guide_raw = (
            '<head><title>立神</title><meta name="description" content="d"></head>'
            '<body><p>玄海みなとんの里とマリンウエイブ</p>'
            '<footer><a href="/guide/tategami/">立神</a></footer></body>'
        ).encode("utf-8")
        out = pub.patch_html("guide/tategami/index.html", guide_raw).decode("utf-8")
        self.assertIn("玄海みなとん里", out)
        self.assertIn("マリンウエーブ", out)
        self.assertIn('<a href="/guide/tategami/" aria-current="page">立神</a>', out)

    def test_header_css_patch(self):
        raw = (
            ".ks-header-actions .menu nav{position:fixed;top:68px;left:0}\n"
            ".ks-header-actions .ks-menu-row{display:flex;align-items:center;gap:8px;min-height:50px;}\n"
            ".ks-header-actions .ks-menu-spot{flex:1;min-width:0;display:flex;align-items:center;min-height:40px;}\n"
            ".ks-header-actions .ks-menu-guide{display:inline-flex;align-items:center;justify-content:center;min-width:62px;min-height:32px;padding:0 10px;}\n"
            "@media(max-width:520px){.ks-header-actions{gap:4px}}\n"
        ).encode("utf-8")
        out = pub.patch_header_css(raw).decode("utf-8")
        self.assertIn("top:var(--header-h,88px);", out)
        self.assertIn("min-height:44px", out)
        self.assertEqual(pub.patch_header_css(out.encode("utf-8")), out.encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
