import unittest
import re
from social_links import LEGACY_FOOTER_3, LINKS, add_social, navigation
from publish import allowed_target

EXPECTED_FOOTER_URLS = (
    "https://www.instagram.com/kyushusurfer.ks/",
    "https://www.facebook.com/profile.php?id=61598028444039",
    "https://www.threads.com/@kyushusurfer.ks",
    "https://x.com/minami20001ks",
    "https://www.youtube.com/@kyusyusurfer",
)


class SocialTest(unittest.TestCase):
    def test_exact_urls_and_attributes(self):
        self.assertEqual(tuple(url for _, url, _ in LINKS), EXPECTED_FOOTER_URLS)
        foot_html = navigation("footer")
        self.assertEqual(re.findall(r'href="([^"]+)"', foot_html), list(EXPECTED_FOOTER_URLS))
        self.assertEqual(foot_html.count('width:44px;height:44px'), 5)
        self.assertEqual(foot_html.count('target="_blank" rel="noopener noreferrer"'), 5)
        self.assertEqual(foot_html.count('aria-label='), 6)  # 1 nav + 5 links
        self.assertEqual(foot_html.count('viewBox="0 0 24 24"'), 5)

        hdr_html = navigation("header")
        self.assertEqual(re.findall(r'href="([^"]+)"', hdr_html), list(EXPECTED_FOOTER_URLS[:2]))
        self.assertNotIn("threads.com", hdr_html)
        self.assertNotIn("x.com", hdr_html)
        self.assertNotIn("youtube.com", hdr_html)

    def test_home(self):
        page = b'<header><a>KS</a><div class="ks-header-actions" data-share>menu</div></header><main>unchanged</main><footer>legal</footer>'
        out = add_social(page, home=True)
        self.assertEqual(add_social(out, home=True), out)
        top, bottom = out.split(b'</header>', 1)
        self.assertIn(b'instagram.com/kyushusurfer.ks/', top)
        self.assertIn(b'facebook.com/profile.php?id=61598028444039', top)
        self.assertNotIn(b'threads.com', top)
        self.assertNotIn(b'x.com', top)
        self.assertNotIn(b'youtube.com', top)
        for url in EXPECTED_FOOTER_URLS:
            self.assertIn(url.encode(), bottom)
        for part in ("footer", "header"):
            out = out.replace(navigation(part).encode(), b"")
        self.assertEqual(out, page)

    def test_migrate_legacy_3_to_5_preserves_header_bytes(self):
        header = (
            b'<header class="site-header"><a class="brand" href="/">KS</a>'
            + navigation("header").encode()
            + b'<div class="ks-header-actions" data-share><details class="menu">GUIDE</details></div></header>'
        )
        old_home = header + b'<main>unchanged</main><footer><nav class="legal">legal</nav>' + LEGACY_FOOTER_3 + b'</footer>'
        new_home = add_social(old_home, home=True)
        # Header must be byte-for-byte identical
        self.assertEqual(new_home.split(b'</header>', 1)[0] + b'</header>', header)
        # Footer migrated cleanly to 5 icons and is idempotent
        self.assertEqual(add_social(new_home, home=True), new_home)
        self.assertEqual(new_home.count(b'data-ks-social="footer"'), 1)
        self.assertEqual(new_home.count(b'data-ks-social="header"'), 1)
        self.assertEqual(
            re.findall(rb'href="([^"]+)"', new_home.split(b'data-ks-social="footer"', 1)[1].split(b'</nav>', 1)[0]),
            [u.encode() for u in EXPECTED_FOOTER_URLS],
        )
        # Reverse check: swapping new 5 back to legacy 3 matches byte-for-byte
        self.assertEqual(new_home.replace(navigation("footer").encode(), LEGACY_FOOTER_3), old_home)

    def test_subpages_and_migration(self):
        raw = b'<header>menu</header><main>text</main><footer>legal</footer>'
        out = add_social(raw)
        self.assertNotIn(b'data-ks-social="header"', out)
        for url in EXPECTED_FOOTER_URLS:
            self.assertEqual(out.count(url.encode()), 1)
        self.assertEqual(add_social(out), out)
        self.assertEqual(out.replace(navigation("footer").encode(), b""), raw)

        old_sub = b'<header>menu</header><main>text</main><footer>legal' + LEGACY_FOOTER_3 + b'</footer>'
        migrated = add_social(old_sub)
        self.assertEqual(migrated, out)

    def test_refuses_unknown_or_duplicate_footer_nav(self):
        unknown = b'<header>menu</header><main>x</main><footer><nav data-ks-social="footer">custom</nav></footer>'
        with self.assertRaises(ValueError):
            add_social(unknown)
        dup_legacy = b'<header>menu</header><main>x</main><footer>' + LEGACY_FOOTER_3 + LEGACY_FOOTER_3 + b'</footer>'
        with self.assertRaises(ValueError):
            add_social(dup_legacy)
        dup_new = b'<header>menu</header><main>x</main><footer>' + navigation("footer").encode() + navigation("footer").encode() + b'</footer>'
        with self.assertRaises(ValueError):
            add_social(dup_new)
        outside = b'<header><nav data-ks-social="footer">oops</nav></header><main>x</main><footer>legal</footer>'
        with self.assertRaises(ValueError):
            add_social(outside)

    def test_disallowed(self):
        for p in ('data/kizakihama.json', 'assets/x.js', 'surf-magazine/../index.html',
                  'local-blog/posts.json', '/index.html', 'other/index.html'):
            self.assertFalse(allowed_target(p))
        for p in ('index.html', 'blog/index.html', 'local-blog/2026-12-22-test/index.html',
                  'surf-magazine/2026-12-22-test/index.html'):
            self.assertTrue(allowed_target(p))
        with self.assertRaises(ValueError):
            add_social(b"<main>no footer</main>")


if __name__ == '__main__':
    unittest.main()
