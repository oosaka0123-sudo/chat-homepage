"""Offline unit tests for ops/kyushu-header-share-20261220/publish.py."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import publish  # noqa: E402


class HeaderShareTests(unittest.TestCase):
    def test_scope_is_strictly_limited(self):
        self.assertEqual(len(publish.TARGETS), 33)
        self.assertEqual(len(publish.ASSETS), 2)
        self.assertNotIn("local-blog/index.html", publish.ALLOWED)
        self.assertNotIn("blog/index.html", publish.ALLOWED)
        self.assertNotIn("surf-magazine/index.html", publish.ALLOWED)
        self.assertNotIn("assets/app.js", publish.ALLOWED)

    def test_patch_is_idempotent_and_reversible(self):
        raw = (
            '<!doctype html><html><head><title>木崎浜</title></head><body>'
            '<header class="site-header"><a class="brand" href="/">KS</a>'
            '<details class="menu"><summary>☰ メニュー</summary>'
            '<nav aria-label="ポイント一覧"><a href="/guide/">サーフガイド</a></nav>'
            '</details></header><main><h1>OK</h1></main>'
            '<footer class="site-footer"><div class="ks-share" data-share>'
            '<button data-share-button>共有</button></div></footer></body></html>'
        ).encode("utf-8")
        out = publish.patch_html("spots/kizakihama/index.html", raw)
        self.assertEqual(publish.patch_html("spots/kizakihama/index.html", out), out)
        self.assertEqual(publish.strip_patch(out), raw)
        text = out.decode("utf-8")
        self.assertLess(text.index("data-header-share-button"), text.index('<details class="menu">'))
        self.assertIn('data-share-button', text)  # existing footer share untouched

    def test_connect_ftps_fails_closed_without_secrets(self):
        with mock.patch.dict(os.environ, {"CONFIRM_KYUSHU": "kyushu.rss7.net"}, clear=True):
            with self.assertRaises(publish.Stop):
                publish.connect_ftps()


if __name__ == "__main__":
    unittest.main()
