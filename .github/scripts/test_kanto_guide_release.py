#!/usr/bin/env python3
import unittest
from contextlib import contextmanager
from unittest.mock import patch
import kanto_guide_release as r

def sitemap(items):
    return ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' +
            ''.join('<url><loc>'+u+'</loc></url>' for u in items) +
            '</urlset>').encode()

def fixtures():
    source, before = {}, {}
    for slug, spot, guide in zip(r.SLUGS, r.SPOTS, r.GUIDES):
        page = b'<main><div data-forecast></div><section id="daily-forecast"></section><section id="spot-access-map"></section></main>'
        link = f'<nav class="spot-guide-link"><a href="../../guides/{slug}/">Guide</a></nav>'.encode()
        before[spot] = page
        source[spot] = page.replace(b'</main>', link + b'</main>')
        before[guide] = None
        source[guide] = (f'<link rel="canonical" href="{r.BASE}guides/{slug}/">'
                         f'<meta content="index,follow"><style id="ks-guide-styles"></style>'
                         f'<div class="ks-guide-emergency"></div><a href="../../spots/{slug}/">Back</a>').encode()
    before["sitemap.xml"] = sitemap(sorted(r.ORIGINAL_URLS))
    source["sitemap.xml"] = sitemap(sorted(r.ORIGINAL_URLS | r.GUIDE_URLS))
    return source, before

class Memory:
    def __init__(self, files):
        self.files = dict(files)
        self.writes = []
        self.fail = None
        self.failed = False
    @contextmanager
    def factory(self):
        yield self
    def read(self, rel):
        return self.files[rel]
    def put(self, rel, data, made):
        self.writes.append(rel)
        self.files[rel] = data
        if rel == self.fail and not self.failed:
            self.failed = True
            raise IOError("injected failure after rename")
    def remove_new(self, rel):
        assert rel in r.GUIDES
        self.writes.append("rollback:" + rel)
        self.files[rel] = None
    def remove_empty(self, path):
        raise AssertionError("fixture has no directories")

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.source, self.before = fixtures()
    def test_plan_preserves_original_bytes_and_idempotence(self):
        stage = r.plan(self.source, self.before)
        self.assertEqual(len(stage), 19)
        for slug, spot in zip(r.SLUGS, r.SPOTS):
            self.assertEqual(stage[spot].replace(r.guide_link(self.source[spot], slug)+b"\n", b"", 1), self.before[spot])
        self.assertEqual(set(r.urls(stage["sitemap.xml"])), r.ORIGINAL_URLS | r.GUIDE_URLS)
        self.assertEqual(r.urls(stage["sitemap.xml"])[:13], r.urls(self.before["sitemap.xml"]))
        self.assertEqual(r.plan(self.source, stage), stage)
    def test_update_only_exact_previous_guide_bytes(self):
        old = r.plan(self.source, self.before)
        changed = dict(self.source)
        for path in r.GUIDES:
            changed[path] += b"<!-- updated -->"
        stage = r.plan(changed, old, self.source)
        self.assertEqual([p for p in r.FILES if stage[p] != old[p]], list(r.GUIDES))
        self.assertEqual(r.plan(changed, stage, self.source), stage)
        wrong = dict(old)
        wrong[r.GUIDES[0]] += b"unexpected"
        with self.assertRaises(RuntimeError):
            r.plan(changed, wrong, self.source)
        wrong = dict(old)
        wrong[r.GUIDES[0]] = None
        with self.assertRaises(RuntimeError):
            r.plan(changed, wrong, self.source)
        wrong = dict(old)
        wrong[r.SPOTS[0]] = self.before[r.SPOTS[0]]
        with self.assertRaises(RuntimeError):
            r.plan(changed, wrong, self.source)

    def test_update_failure_restores_old_guides(self):
        old = r.plan(self.source, self.before)
        changed = dict(self.source)
        for path in r.GUIDES:
            changed[path] += b"<!-- updated -->"
        stage = r.plan(changed, old, self.source)
        store = Memory(old)
        store.fail = r.GUIDES[4]
        with self.assertRaises(IOError):
            r.transaction(store.factory, store.read, old, stage, lambda: None)
        self.assertEqual(store.files, old)

    def test_conflict_and_bad_source_fail_closed(self):
        self.before[r.GUIDES[0]] = b"different"
        with self.assertRaises(RuntimeError):
            r.plan(self.source, self.before)
        self.before[r.GUIDES[0]] = None
        self.source[r.GUIDES[0]] = b"missing canonical"
        with self.assertRaises(RuntimeError):
            r.plan(self.source, self.before)
    def test_unexpected_page_and_sitemap_rejected(self):
        self.before[r.SPOTS[0]] = b"<main>wrong</main>"
        with self.assertRaises(RuntimeError):
            r.plan(self.source, self.before)
        self.source, self.before = fixtures()
        self.before["sitemap.xml"] = sitemap(sorted(r.ORIGINAL_URLS | {"https://example.org/"}))
        with self.assertRaises(RuntimeError):
            r.plan(self.source, self.before)
    def test_publish_then_noop(self):
        stage = r.plan(self.source, self.before)
        store = Memory(self.before)
        r.transaction(store.factory, store.read, self.before, stage, lambda: None)
        self.assertEqual(store.files, stage)
        self.assertEqual(store.writes, list(r.FILES))
        store.writes.clear()
        r.transaction(store.factory, store.read, stage, stage, lambda: None)
        self.assertEqual(store.writes, [])
    def test_rollback_after_guide_and_spot_and_sitemap_failure(self):
        for fail in (r.GUIDES[3], r.SPOTS[4], "sitemap.xml"):
            with self.subTest(fail=fail):
                stage = r.plan(self.source, self.before)
                store = Memory(self.before)
                store.fail = fail
                with self.assertRaises(IOError):
                    r.transaction(store.factory, store.read, self.before, stage, lambda: None)
                self.assertEqual(store.files, self.before)
    def test_drift_aborts_before_write(self):
        stage = r.plan(self.source, self.before)
        store = Memory(self.before)
        store.files[r.SPOTS[0]] += b"changed"
        with self.assertRaises(RuntimeError):
            r.transaction(store.factory, store.read, self.before, stage, lambda: None)
        self.assertEqual(store.writes, [])
    def test_http_ftp_mismatch_aborts(self):
        store = Memory(self.before)
        with self.assertRaises(RuntimeError):
            r.snapshot(store, lambda x: b"bad")
    def test_main_gate_failure_aborts_before_write(self):
        stage = r.plan(self.source, self.before)
        store = Memory(self.before)
        def gate():
            raise RuntimeError("main moved")
        with self.assertRaises(RuntimeError):
            r.transaction(store.factory, store.read, self.before, stage, gate)
        self.assertEqual(store.writes, [])
    def test_source_rejects_pr_for_publish_before_artifact(self):
        run = {"head_sha":"a"*40,"status":"completed","conclusion":"success","path":".github/workflows/deploy-pages.yml","head_branch":"feat/guide-87","event":"pull_request"}
        with patch.object(r.model, "api", return_value=run), patch.object(r.model, "source_artifact") as download:
            with self.assertRaises(RuntimeError):
                r.source_for("123456789", "a"*40, True)
            download.assert_not_called()

if __name__ == "__main__":
    unittest.main(verbosity=2)
