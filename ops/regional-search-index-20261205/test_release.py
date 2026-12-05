import contextlib
import hashlib
from pathlib import Path
import tempfile
import unittest
import unittest.mock
from uuid import uuid4

from release import (
    MISSING, PROOF, PROOF_BYTES, ROBOTS, SITEMAP, SITES, Response, fetch_site,
    make_plan, make_robots, open_kyushu_public_copy, rewrite, run, validate_sitemap,
)


def xml(site):
    return ("<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">" +
            "".join("<url><loc>" + site.origin + p + "</loc></url>" for p in site.paths) +
            "</urlset>").encode()


class Fake:
    def __init__(self, site):
        self.site = site
        self.raw = (b'<!doctype html>\r\n<html><head><title>page</title>\r\n'
                    b'<meta name="robots" content="noindex,nofollow">\r\n'
                    b'<link rel="stylesheet" href="/assets/theme.css?v=abc"><script src="/admin/tool.js"></script>'
                    b'</head><body>preserve \xe6\xb3\xa2 exactly</body></html>')
        self.files = {k: self.raw for k in site.html}
        self.files[ROBOTS] = site.old_rule + b"\n"
        self.files[SITEMAP] = xml(site)
        self.operations = []
        self.broken_after = None
        self.drift = None

    @contextlib.contextmanager
    def session(self, site):
        assert site == self.site
        yield self

    def get(self, site, path):
        assert site == self.site
        if path in site.protected:
            return Response(200, "text/html", (), self.raw)
        if path == MISSING:
            return Response(500, "text/html", (), b"")
        if path.endswith("/") and path in site.paths:
            name = path.lstrip("/") + "index.html"
        else:
            name = path.lstrip("/")
        if name not in self.files:
            return Response(500, "text/html", (), b"")
        if name == self.broken_after and b'index,follow"' in self.files[name] and b'noindex,nofollow"' not in self.files[name]:
            return Response(503, "text/html", (), b"")
        mime = "application/xml" if name == SITEMAP else "text/plain" if name == ROBOTS else "text/html"
        return Response(200, mime, (), self.files[name])

    def read(self, name, optional=False):
        if optional:
            return self.files.get(name)
        return self.files[name]

    def stage_name(self, name):
        assert name in self.site.mutable
        return name.rpartition("/")[0] + "/ksindex-" + uuid4().hex + ".ksstage"

    def stage(self, path, body):
        assert path not in self.files
        self.files[path] = body
        self.operations.append(("stage", path))
        if self.drift is not None:
            target, data = self.drift
            self.files[target] = data
            self.drift = None

    def replace(self, path, name):
        assert name in self.site.mutable
        self.files[name] = self.files.pop(path)
        self.operations.append(("replace", name))

    def cleanup(self, name, allow_added_proof=False):
        assert name.endswith(".ksstage") or (allow_added_proof and name == PROOF)
        self.files.pop(name, None)


class ReleaseTests(unittest.TestCase):
    def test_scope_and_metadata(self):
        for name, count in (("kyushu", 28), ("tohoku", 16)):
            site = SITES[name]
            f = Fake(site)
            self.assertEqual(len(site.html), count)
            self.assertFalse(set(site.protected) & set(site.paths))
            content, assets = rewrite(f.raw, site.origin + "/")
            self.assertEqual(content.count(b'rel="canonical"'), 1)
            self.assertIn(b'<body>preserve', content)
            for o in (b'<meta name="googlebot" content="noindex">', b'<link rel="canonical" href="https://foreign.example/">'):
                with self.assertRaises(ValueError):
                    rewrite(f.raw.replace(b'</head>', o + b'</head>'), site.origin + "/")
            self.assertEqual(assets, {"/assets/theme.css?v=abc"})
            config = make_robots(site, f.files[ROBOTS], assets)
            if name == "kyushu":
                self.assertIn(b"Disallow: /\nAllow: /$\n", config)
                self.assertIn(b"Allow: /assets/theme.css?v=abc$\n", config)
                self.assertNotIn(b"Allow: /assets/\n", config)
                for path in site.protected:
                    self.assertNotIn(path.encode(), config)
            else:
                self.assertTrue(config.startswith(f.files[ROBOTS]))
                self.assertNotIn(b"Disallow", config)
            validate_sitemap(site, xml(site))
            with self.assertRaises(ValueError):
                validate_sitemap(site, xml(site).replace(b"rss7.net", b"example.org", 1))

    def test_only_known_kyushu_preview_copy(self):
        before = "<p>現在は開発プレビューです。予報は毎時更新予定です。</p><footer>KYUSHU SURFER KS · 開発プレビュー</footer>"
        after = "<p>予報は毎時更新予定です。</p><footer>KYUSHU SURFER KS</footer>"
        self.assertEqual(open_kyushu_public_copy(before.encode(), "/"), after.encode())
        self.assertEqual(open_kyushu_public_copy(after.encode(), "/"), after.encode())
        with self.assertRaisesRegex(ValueError, "Unreviewed preview copy"):
            open_kyushu_public_copy("正式公開前の開発プレビュー専用情報".encode(), "/")

    def test_preflight_and_success_both_sites(self):
        for site in SITES.values():
            fake = Fake(site)
            with tempfile.TemporaryDirectory() as d:
                folder = Path(d) / "backup"
                def op(mode, stamp=""):
                    return run(site, mode, stamp, folder, fake.session, fake.get)
                pf = op("preflight")
                self.assertEqual(len(pf), hashlib.sha256().digest_size * 2)
                self.assertEqual(fake.operations, [])
                with self.assertRaisesRegex(ValueError, "preflight fingerprint"):
                    op("publish", "a" * 64)
                self.assertEqual(fake.operations, [])
                self.assertFalse(folder.exists())
                baseline = dict(fake.files)
                op("publish", pf)
                self.assertEqual((folder / "index.html").read_bytes(), baseline["index.html"])
                self.assertEqual(fake.files[PROOF], PROOF_BYTES)
                self.assertEqual(fake.files[SITEMAP], baseline[SITEMAP])
                self.assertEqual([name for action, name in fake.operations if action == "replace"][-1], ROBOTS)
                self.assertTrue(all(not n.endswith(".ksstage") for n in fake.files))

    def test_drift_and_no_overwrite(self):
        site = SITES["tohoku"]
        fake = Fake(site)
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "backup"
            plan = lambda mode, fp="": run(site, mode, fp, folder, fake.session, fake.get)
            fingerprint = plan("preflight")
            fake.drift = ("index.html", fake.raw + b"<!-- another release -->")
            with self.assertRaisesRegex(ValueError, "changed before release"):
                plan("publish", fingerprint)
            self.assertTrue(fake.files["index.html"].endswith(b"<!-- another release -->"))
            self.assertFalse(any(action == "replace" for action, _ in fake.operations))
            self.assertFalse(any(n.endswith(".ksstage") for n in fake.files))

    def test_existing_proof_and_full_rollback(self):
        site = SITES["kyushu"]
        for proof in (None, PROOF_BYTES):
            fake = Fake(site)
            if proof is not None:
                fake.files[PROOF] = proof
            expected = dict(fake.files)
            pre = fetch_site(site, lambda p: fake.get(site, p))
            _, changed = make_plan(site, pre, fake)
            self.assertEqual(PROOF in changed, proof is None)
            with tempfile.TemporaryDirectory() as d:
                folder = Path(d) / "backup"
                fingerprint = run(site, "preflight", "", folder, fake.session, fake.get)
                fake.broken_after = "index.html"
                with unittest.mock.patch("release.time.sleep", lambda _: None):
                    with self.assertRaisesRegex(ValueError, "Unexpected status"):
                        run(site, "publish", fingerprint, folder, fake.session, fake.get)
            self.assertEqual(fake.files, expected)

    def test_existing_mismatched_proof_stops(self):
        site = SITES["kyushu"]
        fake = Fake(site)
        fake.files[PROOF] = b"not our proof"
        pre = fetch_site(site, lambda p: fake.get(site, p))
        with self.assertRaisesRegex(ValueError, "no overwrite allowed"):
            make_plan(site, pre, fake)
        self.assertEqual(fake.operations, [])


if __name__ == "__main__":
    unittest.main()
