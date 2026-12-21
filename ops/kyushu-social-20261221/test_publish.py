import unittest
from social_links import add_social, navigation
from publish import allowed_target

class SocialTest(unittest.TestCase):
    def test_home(self):
        page = b'<header><a>KS</a><div class="ks-header-actions" data-share>menu</div></header><main>unchanged</main><footer>legal</footer>'
        out = add_social(page, home=True)
        self.assertEqual(add_social(out, home=True), out)
        top, bottom = out.split(b'</header>', 1)
        self.assertIn(b'instagram.com/kyushusurfer.ks/', top)
        self.assertIn(b'facebook.com/profile.php?id=61598028444039', top)
        self.assertNotIn(b'threads.com', top)
        self.assertIn(b'threads.com/@kyushusurfer.ks', bottom)
        for part in ("footer", "header"):
            out = out.replace(navigation(part).encode(), b"")
        self.assertEqual(out, page)

    def test_subpages(self):
        raw = b'<header>menu</header><main>text</main><footer>legal</footer>'
        out = add_social(raw)
        self.assertNotIn(b'data-ks-social="header"', out)
        self.assertEqual(out.count(b'threads.com'), 1)
        self.assertEqual(add_social(out), out)
        self.assertEqual(out.replace(navigation("footer").encode(), b""), raw)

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
