"""Offline tests for patch.py. Fixtures are the pages the Kyushu build produces (about, privacy, contact, blog)."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import patch  # noqa: E402

HERE = pathlib.Path(__file__).parent / "fixtures"
O = patch.ORIGIN
ROUTES = ["/", "/spots/kizakihama/", "/guide/", "/guide/kizakihama/"]
ROBOTS = ("User-agent: *\nDisallow: /\n" + "".join(f"Allow: {r}$\n" for r in ROUTES) +
          "Allow: /sitemap.xml$\nAllow: /assets/base.css$\nAllow: /local-blog/\nSitemap: " + O + "/sitemap.xml\n").encode()
SITEMAP = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
           "".join(f"<url><loc>{O}{r}</loc></url>\n" for r in ROUTES) +
           "<!--ks-local-blog-sitemap-->\n<url><loc>" + O + "/local-blog/</loc></url>\n<!--/ks-local-blog-sitemap-->\n</urlset>\n").encode()


def live():
    files = {p: (HERE / (p.split("/")[0] + ".html")).read_bytes() for p in patch.PAGES}
    files[patch.ROBOTS], files[patch.SITEMAP] = ROBOTS, SITEMAP
    return files


class PatchTest(unittest.TestCase):
    def test_pages_open_with_canonical_and_no_preview_words(self):
        out = patch.transform(live())
        for path, route in patch.PAGES.items():
            text = out[path].decode()
            self.assertTrue(patch.is_open(out[path], route), path)
            self.assertEqual(text.count('rel="canonical"'), 1, path)
            self.assertNotIn("noindex", text)
            self.assertNotIn("開発プレビュー", text)
        self.assertIn(patch.PRIVACY_NEW, out["privacy/index.html"].decode())
        self.assertIn(">KYUSHU SURFER KS<", out["about/index.html"].decode())

    def test_page_changes_are_only_the_listed_ones(self):
        before, out = live(), patch.transform(live())
        for path in patch.PAGES:
            a, b = before[path].decode(), out[path].decode()
            if 'rel="canonical"' not in a:
                b = b.replace(patch.NEW_META + '<link rel="canonical" href="' + O + patch.PAGES[path] + '">', patch.OLD_META)
            b = b.replace(patch.NEW_META, patch.OLD_META).replace(patch.PRIVACY_NEW, patch.PRIVACY_OLD)
            a = a.replace(patch.FOOTER_OLD, patch.FOOTER_NEW).replace(patch.NOTICE, "")
            self.assertEqual(a, b, path)

    def test_robots_gets_exact_lines_and_keeps_the_rest(self):
        out = patch.transform(live())[patch.ROBOTS].decode()
        for route in patch.PAGES.values():
            self.assertEqual(out.splitlines().count(f"Allow: {route}$"), 1)
        kept = "".join(l for l in out.splitlines(keepends=True) if l in ROBOTS.decode().splitlines(keepends=True))
        self.assertEqual(kept, ROBOTS.decode())
        self.assertIn("Disallow: /\n", out)
        self.assertLess(out.index("Allow: /contact/$"), out.index("Allow: /local-blog/"))
        self.assertTrue(out.endswith("Sitemap: " + O + "/sitemap.xml\n"))

    def test_robots_without_final_newline(self):
        raw = ROBOTS.rstrip(b"\n")
        out = patch.patch_robots(raw, set())
        self.assertTrue(out.endswith(b"/sitemap.xml"))
        self.assertIn(b"Allow: /blog/$\n", out)

    def test_robots_refuses_open_site(self):
        with self.assertRaises(patch.Stop):
            patch.patch_robots(b"User-agent: *\nAllow: /\n", set())

    def test_sitemap_puts_urls_before_local_blog_block(self):
        out = patch.transform(live())[patch.SITEMAP].decode()
        self.assertLess(out.index(O + "/contact/"), out.index("<!--ks-local-blog-sitemap-->"))
        self.assertEqual(out.count("<loc>"), len(ROUTES) + 1 + 4)

    def test_local_blog_publisher_still_accepts_the_new_files(self):
        sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "kyushu-local-blog"))
        import publish  # noqa: E402
        out = patch.transform(live())
        robots = publish.patch_robots(out[patch.ROBOTS]).decode()
        self.assertEqual(robots.count("Allow: /local-blog/"), 1)
        self.assertIn("Allow: /blog/$", robots)
        sitemap = publish.patch_sitemap(out[patch.SITEMAP], [O + "/local-blog/"]).decode()
        self.assertIn(O + "/about/", sitemap)

    def test_second_run_changes_nothing(self):
        once = patch.transform(live())
        self.assertTrue(patch.already_done(once))
        self.assertEqual(patch.patch_robots(once[patch.ROBOTS], set()), once[patch.ROBOTS])
        self.assertEqual(patch.patch_sitemap(once[patch.SITEMAP]), once[patch.SITEMAP])

    def test_refuses_page_with_analytics(self):
        raw = live()["about/index.html"].replace(b"</head>", b"<script src=\"https://www.googletagmanager.com/gtag/js\"></script></head>")
        with self.assertRaises(patch.Stop):
            patch.open_page(raw, "/about/")

    def test_refuses_unexpected_canonical(self):
        raw = live()["blog/index.html"].replace(b"/blog/\">", b"/other/\">", 1)
        with self.assertRaises(patch.Stop):
            patch.open_page(raw, "/blog/")


if __name__ == "__main__":
    unittest.main(verbosity=2)
