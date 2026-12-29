import re
import unittest
from pathlib import Path
import publish as pub

MENU = '<details class="menu"><summary>m</summary><nav aria-label="サイトメニュー"><a href="/guide/">サーフガイド</a></nav></details>'
REST = '<!--ks-surf-magazine-->MAG<!--/ks-surf-magazine--><!--ks-local-blog-cards-->BLOG<!--/ks-local-blog-cards-->'
PAGE = ('<html><head><title>t</title></head><body>' + MENU + '<main><section class="hero"><video></video></section>'
        '<section class="forecast-section" id="ranking" data-ky-model-best13>BEST</section></main>' + REST + '</body></html>').encode()


class T(unittest.TestCase):
    def test_home(self):
        out = pub.patch_page("index.html", PAGE)
        text = out.decode()
        self.assertEqual(pub.patch_page("index.html", out), out)
        self.assertEqual(pub.strip(text).encode(), PAGE)
        self.assertLess(text.index('id="surf-map"'), text.index('id="ranking"'))
        self.assertEqual(text.count("ks-surf-map.js?v="), 1)
        self.assertIn(REST, text)

    def test_other_page_gets_menu_only(self):
        text = pub.patch_page("spots/keya/index.html", PAGE).decode()
        self.assertEqual(text.replace(pub.MENU_LINK, "").encode(), PAGE)

    def test_stops_on_unknown_markup(self):
        for bad in (PAGE.replace(b'id="ranking"', b""), PAGE.replace(b"</head>", b""), PAGE.replace(b'class="menu"', b"")):
            with self.assertRaises(pub.Stop):
                pub.patch_page("index.html", bad)

    def test_rank_loader(self):
        raw = (Path(__file__).parent.parent / "kyushu-model-best13-20261204/site/assets/ky-model-best13-v1.js").read_bytes()
        out = pub.patch_rank(raw)
        self.assertIn(b"globalThis.ksForecast(id)", out)
        self.assertEqual(pub.patch_rank(out), out)
        with self.assertRaises(pub.Stop):
            pub.patch_rank(b"changed")

    def test_remove_restores_everything(self):
        rank = pub.RANK_OLD.encode()
        before = {p: PAGE for p in pub.PAGES} | {pub.RANK: rank}
        after = pub.desired("publish", before)
        self.assertEqual(pub.desired("remove", after), before)

    def test_section(self):
        html = (pub.HERE / "section.html").read_text(encoding="utf-8")
        self.assertEqual(sorted(re.findall(r'data-spot="([a-z]+)"', html)), sorted(pub.SPOTS))
        self.assertIn("© 国土地理院", html)
        self.assertNotIn("http", (pub.HERE / pub.JS).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
