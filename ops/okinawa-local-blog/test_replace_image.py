"""Offline unit tests for ops/okinawa-local-blog/replace_image.py (zero paid API calls)."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import replace_image  # noqa: E402


def make_png_bytes(width: int = 1280, height: int = 720, color=(40, 120, 180)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def make_gemini_ok(png_bytes: bytes) -> bytes:
    payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": "image/png",
                                "data": base64.b64encode(png_bytes).decode("ascii"),
                            }
                        }
                    ]
                }
            }
        ]
    }
    return json.dumps(payload).encode("utf-8")


def make_existing_webp(path: Path) -> bytes:
    # Add subtle pixel variation so WebP exceeds the 1000-byte minimum check.
    img = Image.new("RGB", (1200, 675), (20, 50, 90))
    px = img.load()
    for y in range(0, 675, 3):
        for x in range(0, 1200, 3):
            px[x, y] = ((x * 7) % 255, (y * 5) % 255, ((x + y) * 3) % 255)
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=70)
    data = buf.getvalue()
    path.write_bytes(data)
    return data


def make_noisy_png(width: int = 1280, height: int = 720) -> bytes:
    img = Image.new("RGB", (width, height), (30, 80, 140))
    px = img.load()
    for y in range(0, height, 4):
        for x in range(0, width, 4):
            px[x, y] = ((x * 11) % 255, (y * 13) % 255, ((x ^ y) * 5) % 255)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class ReplaceImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.images_dir = Path(self.tmp.name) / "images"
        self.images_dir.mkdir(parents=True)
        self.pid = "2027-01-02-okinawa-january-sunrise"
        self.posts = {self.pid: {"id": self.pid, "date": "2027-01-02"}}
        self.target = self.images_dir / f"{self.pid}.webp"
        self.orig = make_existing_webp(self.target)
        self.orig_sha = hashlib.sha256(self.orig).hexdigest()

    def tearDown(self):
        self.tmp.cleanup()

    def test_validate_inputs_accepts_valid_and_rejects_bad(self):
        pid, model, prompt = replace_image.validate_inputs(
            self.pid, replace_image.DEFAULT_MODEL, "Okinawa sunrise beach", self.posts
        )
        self.assertEqual(pid, self.pid)
        self.assertEqual(model, replace_image.DEFAULT_MODEL)
        self.assertEqual(prompt, "Okinawa sunrise beach")

        with self.assertRaises(ValueError):
            replace_image.validate_inputs("../bad", replace_image.DEFAULT_MODEL, "ok", self.posts)
        with self.assertRaises(ValueError):
            replace_image.validate_inputs("2027-01-09-missing", replace_image.DEFAULT_MODEL, "ok", self.posts)
        with self.assertRaises(ValueError):
            replace_image.validate_inputs(self.pid, "unknown-model", "ok", self.posts)
        with self.assertRaises(ValueError):
            replace_image.validate_inputs(self.pid, replace_image.DEFAULT_MODEL, "   ", self.posts)

    def test_no_redirect_handler_blocks_302(self):
        handler = replace_image.NoRedirectHandler()
        req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/test")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/steal")
        self.assertEqual(ctx.exception.code, 302)
        self.assertIn("redirect blocked", str(ctx.exception.msg))

    def test_sanitize_text_redacts_secret_and_aiza_key(self):
        fake_key = "SUPER_SECRET_TEST_KEY_12345"
        msg = f"boom {fake_key} and AIzaSyDummyKeyValue1234567890abcd"
        scrubbed = replace_image.sanitize_text(msg, fake_key)
        self.assertNotIn(fake_key, scrubbed)
        self.assertNotIn("AIzaSyDummyKeyValue", scrubbed)
        self.assertIn("[REDACTED]", scrubbed)

    def test_dry_run_report_includes_monthly_summary_and_blocks_redirects(self):
        report = replace_image.plan_report(
            self.pid, replace_image.DEFAULT_MODEL, "Test prompt", self.images_dir, month="2027-01"
        )
        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(report["max_api_calls"], 1)
        self.assertFalse(report["auto_retry"])
        self.assertFalse(report["redirects_allowed"])
        self.assertTrue(report["existing_image_present"])
        self.assertEqual(report["existing_image_sha256"], self.orig_sha)
        self.assertEqual(report["month_summary"]["month"], "2027-01")
        self.assertEqual(report["month_summary"]["reserved_or_called"], 0)
        self.assertEqual(report["month_summary"]["monthly_limit"], replace_image.DEFAULT_MONTHLY_LIMIT)

    def test_reserve_blocks_rerun_duplicate_run_id_and_monthly_limit(self):
        res = replace_image.reserve_run(
            self.images_dir,
            run_id="run-100",
            run_attempt=1,
            pid=self.pid,
            model=replace_image.DEFAULT_MODEL,
            month="2027-01",
            monthly_limit=1,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["month_summary"]["reserved_or_called"], 1)
        self.assertEqual(res["month_summary"]["remaining"], 0)

        with self.assertRaises(ValueError):
            replace_image.reserve_run(
                self.images_dir, "run-100", 1, self.pid, replace_image.DEFAULT_MODEL, "2027-01", 5
            )
        with self.assertRaises(ValueError):
            replace_image.reserve_run(
                self.images_dir, "run-101", 2, self.pid, replace_image.DEFAULT_MODEL, "2027-01", 5
            )
        with self.assertRaises(ValueError):
            replace_image.reserve_run(
                self.images_dir, "run-102", 1, self.pid, replace_image.DEFAULT_MODEL, "2027-01", 1
            )

    def test_generate_requires_fresh_reservation_when_run_id_given(self):
        calls = []

        def fake_call(body: bytes):
            calls.append(body)
            return 200, make_gemini_ok(make_noisy_png())

        report = replace_image.generate_and_replace(
            self.pid, replace_image.DEFAULT_MODEL, "Prompt", self.images_dir, fake_call, run_id="unreserved-1"
        )
        self.assertFalse(report["ok"])
        self.assertEqual(len(calls), 0)
        self.assertEqual(self.target.read_bytes(), self.orig)

    def test_success_replaces_with_valid_1200x675_webp_and_updates_ledger(self):
        replace_image.reserve_run(
            self.images_dir, "run-200", 1, self.pid, replace_image.DEFAULT_MODEL, "2027-01", 5
        )
        calls = []

        def fake_call(body: bytes):
            calls.append(body)
            return 200, make_gemini_ok(make_noisy_png())

        report = replace_image.generate_and_replace(
            self.pid,
            replace_image.DEFAULT_MODEL,
            "Semi-real Okinawa coast",
            self.images_dir,
            fake_call,
            run_id="run-200",
        )
        self.assertTrue(report["ok"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(report["width"], 1200)
        self.assertEqual(report["height"], 675)
        self.assertLessEqual(report["bytes"], replace_image.MAX_BYTES)
        self.assertNotEqual(report["new_sha256"], self.orig_sha)
        self.assertEqual(report["month_summary"]["succeeded"], 1)
        ledger = replace_image.load_ledger(self.images_dir)
        self.assertEqual(ledger["run:run-200"]["status"], "ok")
        self.assertEqual(ledger["run:run-200"]["calls"], 1)

    def test_http_exception_does_not_retry_and_scrubs_secret(self):
        fake_key = "SECRET_NEVER_PRINT_99999"
        replace_image.reserve_run(
            self.images_dir, "run-300", 1, self.pid, replace_image.DEFAULT_MODEL, "2027-01", 5
        )
        calls = []

        def fake_call(body: bytes):
            calls.append(body)
            raise RuntimeError(f"boom {fake_key}")

        report = replace_image.generate_and_replace(
            self.pid,
            replace_image.DEFAULT_MODEL,
            "Prompt",
            self.images_dir,
            fake_call,
            run_id="run-300",
            api_key_for_scrub=fake_key,
        )
        self.assertFalse(report["ok"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.target.read_bytes(), self.orig)
        self.assertNotIn(fake_key, json.dumps(report))
        ledger = replace_image.load_ledger(self.images_dir)
        self.assertEqual(ledger["run:run-300"]["status"], "failed")

    def test_corrupt_and_portrait_responses_keep_existing_image(self):
        for payload in (b"not-a-real-png", make_png_bytes(512, 1024)):
            report = replace_image.generate_and_replace(
                self.pid,
                replace_image.DEFAULT_MODEL,
                "Prompt",
                self.images_dir,
                lambda _b, p=payload: (200, make_gemini_ok(p)),
            )
            self.assertFalse(report["ok"])
            self.assertEqual(self.target.read_bytes(), self.orig)


if __name__ == "__main__":
    unittest.main()
