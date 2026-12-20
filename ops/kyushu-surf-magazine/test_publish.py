"""Offline unit tests for ops/kyushu-surf-magazine/publish.py (no network, no secrets)."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import publish  # noqa: E402


class PublishTests(unittest.TestCase):
    def test_allowed_write_protects_existing_systems(self):
        self.assertTrue(publish.allowed_write("surf-magazine/index.html"))
        self.assertTrue(publish.allowed_write("surf-magazine/posts.json"))
        self.assertTrue(publish.allowed_write("surf-magazine/sitemap.xml"))
        self.assertTrue(publish.allowed_write("surf-magazine/images/2026-12-19-miyazaki-coastal-dawn.webp"))
        self.assertTrue(publish.allowed_write("index.html"))
        self.assertTrue(publish.allowed_write("spots/kizakihama/index.html"))
        self.assertTrue(publish.allowed_write("guide/kizakihama/index.html"))
        self.assertTrue(publish.allowed_write("robots.txt"))
        self.assertEqual(len(publish.TARGET_PAGES), 28)

        # Strictly forbidden paths
        self.assertFalse(publish.allowed_write("local-blog/posts.json"))
        self.assertFalse(publish.allowed_write("local-blog/index.html"))
        self.assertFalse(publish.allowed_write("blog/index.html"))
        self.assertFalse(publish.allowed_write("data/kizakihama.json"))
        self.assertFalse(publish.allowed_write("sitemap.xml"))
        self.assertFalse(publish.allowed_write("assets/app.js"))

    def test_public_bundle_loads_and_enforces_publish_date(self):
        files, posts, ver = publish.load_public_bundle(HERE / "public", as_of_date="2026-12-20")
        self.assertGreaterEqual(len(posts), 5)
        self.assertTrue(all(p["date"] <= "2026-12-20" for p in posts))
        self.assertEqual(len(ver), 10)
        self.assertIn("surf-magazine/sitemap.xml", files)
        # Earlier cutoff hides newer articles
        _, earlier, _ = publish.load_public_bundle(HERE / "public", as_of_date="2026-12-16")
        self.assertTrue(all(p["date"] <= "2026-12-16" for p in earlier))

    def test_patch_page_preserves_local_blog_and_order_is_exact(self):
        _, posts, ver = publish.load_public_bundle(HERE / "public", as_of_date="2026-12-20")
        raw = (
            '<!doctype html><html><head><title>木崎浜</title></head><body>'
            '<header class="site-header"><details class="menu"><summary>☰</summary>'
            '<nav><a href="/guide/">サーフガイド</a><a href="/local-blog/" data-ks-local-blog-link>地域ブログ</a></nav></details></header>'
            '<main><h1>Main</h1></main>'
            '<!--ks-local-blog-cards--><section class="klb-block">EXISTING</section><!--/ks-local-blog-cards-->'
            '<footer class="site-footer"><nav class="legal"><a href="/guide/">サーフガイド</a>'
            '<a href="/local-blog/" data-ks-local-blog-legal>地域ブログ</a></nav></footer></body></html>'
        ).encode("utf-8")
        out = publish.patch_page("spots/kizakihama/index.html", raw, posts, ver).decode("utf-8")
        self.assertLess(out.index("</main>"), out.index("<!--ks-surf-magazine-->"))
        self.assertLess(out.index("<!--/ks-surf-magazine-->"), out.index("<!--ks-local-blog-cards-->"))
        self.assertLess(out.index("<!--/ks-local-blog-cards-->"), out.index('<footer class="site-footer">'))
        self.assertIn("<!--ks-local-blog-cards--><section class=\"klb-block\">EXISTING</section><!--/ks-local-blog-cards-->", out)
        self.assertEqual(publish.strip_ksm(out), raw.decode("utf-8"))

    def test_patch_robots_preserves_local_blog_and_is_reversible(self):
        raw = (
            "User-agent: *\nDisallow: /\nAllow: /$\nAllow: /local-blog/\n"
            "Sitemap: https://kyushu.rss7.net/sitemap.xml\n"
        ).encode("utf-8")
        out = publish.patch_robots(raw).decode("utf-8")
        self.assertIn("Allow: /local-blog/\n", out)
        self.assertIn("Allow: /surf-magazine/\n", out)
        self.assertIn("Sitemap: https://kyushu.rss7.net/surf-magazine/sitemap.xml\n", out)
        self.assertEqual(publish.strip_robots(out), raw.decode("utf-8"))

    def test_connect_ftps_fails_closed_when_credentials_missing(self):
        with mock.patch.dict(os.environ, {"CONFIRM_KYUSHU": "kyushu.rss7.net"}, clear=True):
            with self.assertRaises(publish.Stop):
                publish.connect_ftps()


if __name__ == "__main__":
    unittest.main()
