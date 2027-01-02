"""Offline unit tests for ops/tohoku-local-blog/image_pr.py (no network, no paid calls, no secrets)."""
from __future__ import annotations

import base64
import io
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import image_pr  # noqa: E402
import localblog as lb  # noqa: E402

CFG = lb.load_config()
FAILS: list[str] = []


def ok(cond: bool, msg: str) -> None:
    if not cond:
        FAILS.append(msg)


def sample_post(pid: str = "2026-12-26-iwaki-winter-museums") -> dict:
    para = "いわき市の冬の文化施設をめぐる案内を公式サイトで確認しました。"
    post = {
        "schema_version": lb.POST_SCHEMA,
        "date": "2026-12-26",
        "slug": "iwaki-winter-museums",
        "area": "yotsukura",
        "category": "culture",
        "title": "いわきの年末は文学館のコンサートと伝承郷の正月飾り",
        "description": "いわき市の文化施設を年末の海上がりにめぐる案内をまとめました。",
        "lead": "年の瀬のいわきで文化施設をめぐる案内です。",
        "facts": [{"label": "場所", "value": "福島県いわき市"}],
        "sections": [
            {"heading": "見どころ", "paragraphs": [para * 10]},
            {"heading": "アクセス", "paragraphs": [para * 10]},
        ],
        "sources": [{"title": "いわき市公式", "publisher": "いわき市", "url": "https://example.jp/iwaki", "checked": "2026-12-25"}],
        "art": {"scene": "day"},
        "_id": pid,
    }
    return post


def fake_png(w: int = 1600, h: int = 900) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (30, 110, 160)).save(buf, "PNG")
    return buf.getvalue()


def api_answer(img_bytes: bytes, mime: str = "image/png") -> bytes:
    return json.dumps({
        "candidates": [{"content": {"parts": [{"inlineData": {"mimeType": mime, "data": base64.b64encode(img_bytes).decode()}}]}}]
    }).encode("utf-8")


def test_target_path_and_model_validation() -> None:
    ok(image_pr.resolve_target_rel("2026-12-26-iwaki-winter-museums") == "content/local-blog/images/2026-12-26-iwaki-winter-museums.webp",
       "default target path matches Tohoku blog convention")
    for bad_id in ("../evil", "2026-12-26-UPPER", "not-a-date", "2026-12-26-a/b"):
        try:
            image_pr.resolve_target_rel(bad_id)
            ok(False, f"bad post_id should fail: {bad_id}")
        except ValueError:
            pass
    for bad_path in (
        "content/local-blog/posts/2026-12-26-a.json",
        "content/local-blog/images/../2026-12-26-a.webp",
        "ops/tohoku-local-blog/writer-yukino.webp",
        "content/local-blog/images/2026-12-26-a.png",
    ):
        try:
            image_pr.resolve_target_rel("2026-12-26-iwaki-winter-museums", bad_path)
            ok(False, f"bad target_path should fail: {bad_path}")
        except ValueError:
            pass
    for m in ("gemini-nano-banana-3", "gemini-nano-banana-2.1", "gemini-2.5-flash-image"):
        ok(image_pr.validate_model(m) == m, f"allowed model accepted: {m}")
    try:
        image_pr.validate_model("gemini-unknown-model")
        ok(False, "unknown model must be rejected")
    except ValueError:
        pass


def test_single_call_success_and_webp_integrity() -> None:
    p = sample_post()
    posts = {p["_id"]: p}
    calls = []

    def fake_call(body: bytes):
        calls.append(json.loads(body.decode("utf-8")))
        return 200, api_answer(fake_png(1600, 900))

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "2026-12-26-iwaki-winter-museums.webp"
        res = image_pr.generate_single(
            posts=posts,
            post_id=p["_id"],
            output=out,
            model="gemini-nano-banana-3",
            call=fake_call,
            custom_prompt="冬のいわき海岸を歩く笑顔の女性、明るい自然光",
            ref_path=HERE / "writer-yukino.webp",
        )
        ok(res["ok"] is True and res["calls"] == 1 and len(calls) == 1, f"exactly 1 API call on success: {res}")
        ok(res["width"] == 1200 and res["height"] == 675 and 1000 <= res["bytes"] <= 450_000, f"WebP 1200x675 <=450KB: {res}")
        ok(image_pr.verify_webp_integrity(out)[0] is True, "saved WebP passes integrity check")
        parts = calls[0]["contents"][0]["parts"]
        ok(len(parts) == 2 and "inlineData" in parts[0] and "text" in parts[1], "reference image attached as inlineData")


def test_no_auto_retry_and_preserve_existing_on_failure() -> None:
    p = sample_post()
    posts = {p["_id"]: p}

    for status in (429, 503, 500, 0):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "2026-12-26-iwaki-winter-museums.webp"
            original = b"RIFForiginal-existing-webp-bytes"
            out.write_bytes(original)
            count = []

            def fail_call(body: bytes, status=status):
                count.append(1)
                return status, b""

            res = image_pr.generate_single(posts, p["_id"], out, "gemini-nano-banana-3", fail_call)
            ok(res["ok"] is False and res["calls"] == 1 and len(count) == 1, f"no auto retry on HTTP {status}: {res}")
            ok(out.read_bytes() == original, f"existing image preserved intact on HTTP {status}")
            ok(not out.with_name(out.name + ".tmp").exists(), "no temp file left behind")

    # Corrupt / invalid aspect ratio image on HTTP 200 must fail and keep existing file
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "2026-12-26-iwaki-winter-museums.webp"
        original = b"RIFForiginal-existing-webp-bytes"
        out.write_bytes(original)
        count = []

        def bad_img_call(body: bytes):
            count.append(1)
            return 200, api_answer(b"not-a-valid-image-payload")

        res = image_pr.generate_single(posts, p["_id"], out, "gemini-nano-banana-3", bad_img_call)
        ok(res["ok"] is False and res["calls"] == 1 and len(count) == 1, "corrupt payload fails without retry")
        ok(out.read_bytes() == original, "existing image preserved intact on corrupt payload")


def test_secret_redaction_and_workflow_guards() -> None:
    secret = "AIzaSySecretTestValue1234567890"
    ok(secret not in image_pr.redact(f"error with {secret} inside", secret), "secret is redacted from error text")
    wf = (HERE.parent.parent / ".github/workflows/tohoku-local-blog-image-pr.yml").read_text(encoding="utf-8")
    ok("workflow_dispatch:" in wf and "pull_request:" not in wf and "schedule:" not in wf,
       "workflow runs only on manual workflow_dispatch")
    ok("confirm_paid_api" in wf and 'CONFIRM_PAID" != "yes"' in wf, "workflow requires explicit confirm_paid_api=yes guard")
    ok("base \"$CONTENT_BRANCH\"" in wf and "tohoku-local-blog" in wf, "workflow opens PR against content branch, never pushes to main")


def main() -> int:
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                FAILS.append(f"{name} crashed: {exc!r}")
    if FAILS:
        print("FAIL")
        print("\n".join(FAILS))
        return 1
    print("PASS: image_pr validation, 1-call no-retry guard, WebP optimization & integrity check, existing-image preservation, secret redaction, workflow guards")
    return 0


if __name__ == "__main__":
    sys.exit(main())
