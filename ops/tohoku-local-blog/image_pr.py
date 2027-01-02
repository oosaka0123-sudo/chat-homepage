"""東北サーファーKS 地域ブログ 単発1枚・PRレビュー方式の Gemini 画像生成ツール。

既存の ops/tohoku-local-blog/image.py（to_webp / valid_file / extract / prompt）と
localblog.py（記事読み込み・検証）を流用しつつ、以下の安全ガードを強制する:
  - 1回の実行につき1枚限定（バッチ実行なし）
  - 自動再試行禁止（API呼び出しは厳密に1回のみ）
  - 既存サイトの仕様に準拠（16:9・横幅最大1200px・WebP・450KB以内・メタデータ除去）
  - 生成画像の破損チェック（RIFF/WEBPヘッダ＋Pillow全ピクセルデコード検証）
  - 失敗時は既存画像を一切変更せず維持（一時ファイル経由の検証後のみ置換）
  - APIキーは HTTP ヘッダー x-goog-api-key のみで送信し、ログ・エラーへ一切出力しない

使い方:
  python3 -E image_pr.py estimate --dir=POSTS --post=ID [--model=MODEL] [--target=PATH]
  python3 -E image_pr.py generate --dir=POSTS --post=ID --output=FILE [--model=MODEL] [--prompt=TEXT] [--ref-image=FILE]
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import image as base_image  # noqa: E402
import localblog  # noqa: E402

ALLOWED_MODELS: dict[str, dict[str, object]] = {
    "gemini-nano-banana-3": {
        "label": "Gemini Nano Banana 3 (推奨・最新GA)",
        "usd_per_1k_image": 0.0336,
        "jpy_approx": 5,
        "supports_flex": False,
        "shutdown_note": "",
    },
    "gemini-nano-banana-2.1": {
        "label": "Gemini Nano Banana 2.1 (高効率GA)",
        "usd_per_1k_image": 0.0336,
        "jpy_approx": 5,
        "supports_flex": False,
        "shutdown_note": "",
    },
    "gemini-2.5-flash-image": {
        "label": "Gemini 2.5 Flash Image (現行互換・2027-03-15廃止予定)",
        "usd_per_1k_image": 0.039,
        "jpy_approx": 6,
        "supports_flex": False,
        "shutdown_note": "2027-03-15 shutdown予定",
    },
}
DEFAULT_MODEL = "gemini-nano-banana-3"
MAX_PROMPT_CHARS = 3000
MAX_REF_BYTES = 2_000_000
TARGET_REL_RE = re.compile(r"^content/local-blog/images/(\d{4}-\d{2}-\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*)\.webp$")


def redact(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "[REDACTED]")
    return text


def validate_model(model: str) -> str:
    m = (model or DEFAULT_MODEL).strip()
    if m not in ALLOWED_MODELS:
        raise ValueError("unsupported model: " + m + " (allowed: " + ", ".join(ALLOWED_MODELS) + ")")
    return m


def resolve_target_rel(post_id: str, target_path: str = "") -> str:
    """Validate post_id and optional target_path. Only content/local-blog/images/<id>.webp is allowed."""
    if not localblog.ID_RE.match(post_id):
        raise ValueError("invalid post_id: " + post_id)
    rel = (target_path or f"content/local-blog/images/{post_id}.webp").strip().lstrip("/")
    if ".." in rel.split("/"):
        raise ValueError("path traversal is not allowed")
    m = TARGET_REL_RE.match(rel)
    if not m:
        raise ValueError("target_path must match content/local-blog/images/<post-id>.webp")
    return rel


def build_prompt(post: dict, custom_prompt: str = "", has_ref_image: bool = False) -> str:
    custom = " ".join((custom_prompt or "").split()).strip()
    if len(custom) > MAX_PROMPT_CHARS:
        raise ValueError(f"prompt too long ({len(custom)} chars; max {MAX_PROMPT_CHARS})")
    if custom:
        safety = (
            " Wide 16:9 composition. Strictly no text, no letters, no numbers, no watermarks, "
            "no logos, no brand names, and no real shop signage."
        )
        ref_note = (
            " Maintain the facial identity and natural hair of the person shown in the attached reference image."
            if has_ref_image else ""
        )
        return custom + ref_note + safety
    return base_image.prompt(post)


def load_ref_part(ref_path: Path | None) -> dict | None:
    if ref_path is None:
        return None
    if not ref_path.is_file() or ref_path.is_symlink():
        raise ValueError("reference image not found")
    raw = ref_path.read_bytes()
    if not 100 <= len(raw) <= MAX_REF_BYTES:
        raise ValueError("reference image size out of bounds")
    from PIL import Image
    with Image.open(io.BytesIO(raw)) as im:
        fmt = (im.format or "").upper()
        im.load()
    mime_map = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
    if fmt not in mime_map:
        raise ValueError("reference image must be PNG, JPEG or WebP")
    return {"inlineData": {"mimeType": mime_map[fmt], "data": base64.b64encode(raw).decode("ascii")}}


def request_body(prompt_text: str, ref_part: dict | None = None) -> bytes:
    parts: list[dict] = []
    if ref_part is not None:
        parts.append(ref_part)
    parts.append({"text": prompt_text})
    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"aspectRatio": "16:9"},
        },
    }
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def verify_webp_integrity(path: Path) -> tuple[bool, dict]:
    """Strict corruption and spec check: size, header, dimensions, and full pixel decode."""
    if not base_image.valid_file(path):
        return False, {"reason": "failed base WebP validation"}
    raw = path.read_bytes()
    try:
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            w, h = im.size
            if im.format != "WEBP":
                return False, {"reason": "unexpected format"}
            if not (400 <= w <= base_image.WIDTH and 200 <= h <= base_image.WIDTH):
                return False, {"reason": f"unexpected dimensions {w}x{h}"}
            if not (1.2 <= w / h <= 2.4):
                return False, {"reason": f"unexpected aspect ratio {w}x{h}"}
            return True, {"bytes": len(raw), "width": w, "height": h}
    except Exception as exc:  # noqa: BLE001
        return False, {"reason": "corrupt image: " + type(exc).__name__}


def endpoint_for(model: str) -> str:
    return f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def http_call_once(model: str, api_key: str):
    """Single HTTP POST to Gemini API. No retries; key sent only via header."""
    url = endpoint_for(model)

    def call(body: bytes) -> tuple[int, bytes]:
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, r.read(base_image.MAX_RAW * 2)
        except urllib.error.HTTPError as exc:
            return exc.code, b""
        except OSError:
            return 0, b""

    return call


def generate_single(
    posts: dict[str, dict],
    post_id: str,
    output: Path,
    model: str,
    call,
    custom_prompt: str = "",
    ref_path: Path | None = None,
) -> dict:
    """Generate exactly one WebP image with zero automatic retries. Preserves existing output on failure."""
    model = validate_model(model)
    if post_id not in posts:
        return {"ok": False, "error": f"post not found: {post_id}", "calls": 0}
    if output.is_symlink():
        return {"ok": False, "error": "refusing to write to symlink", "calls": 0}

    ref_part = load_ref_part(ref_path)
    prompt_text = build_prompt(posts[post_id], custom_prompt, has_ref_image=ref_part is not None)
    body = request_body(prompt_text, ref_part)

    # Strictly 1 API call; automatic retries are forbidden.
    status, answer = call(body)
    if status != 200:
        return {"ok": False, "error": f"API call failed with HTTP {status} (no retry)", "calls": 1}

    tmp = output.with_name(output.name + ".tmp")
    try:
        raw_img = base_image.extract(answer)
        webp_bytes = base_image.to_webp(raw_img)
        output.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(webp_bytes)
        ok_flag, meta = verify_webp_integrity(tmp)
        if not ok_flag:
            tmp.unlink(missing_ok=True)
            return {"ok": False, "error": "integrity check failed: " + str(meta.get("reason")), "calls": 1}
        tmp.replace(output)
        return {
            "ok": True,
            "calls": 1,
            "model": model,
            "bytes": meta["bytes"],
            "width": meta["width"],
            "height": meta["height"],
            "estimated_usd": ALLOWED_MODELS[model]["usd_per_1k_image"],
            "estimated_jpy": ALLOWED_MODELS[model]["jpy_approx"],
        }
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        return {"ok": False, "error": "image processing failed: " + str(exc), "calls": 1}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["estimate", "generate"])
    ap.add_argument("--dir", action="append", default=[])
    ap.add_argument("--post", required=True)
    ap.add_argument("--target", default="")
    ap.add_argument("--output", default="")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--prompt", default="")
    ap.add_argument("--ref-image", default="")
    args = ap.parse_args(argv)

    try:
        model = validate_model(args.model)
        target_rel = resolve_target_rel(args.post, args.target)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2

    cfg = localblog.load_config()
    posts, _ = localblog.load_posts(args.dir)
    posts = localblog.valid_posts(posts, cfg, log=lambda m: print(m, file=sys.stderr))
    if args.post not in posts:
        print(json.dumps({"ok": False, "error": "valid post not found: " + args.post}, ensure_ascii=False))
        return 1

    ref_path = Path(args.ref_image) if args.ref_image else None
    if args.command == "estimate":
        try:
            prompt_text = build_prompt(posts[args.post], args.prompt, has_ref_image=ref_path is not None)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        info = ALLOWED_MODELS[model]
        print(json.dumps({
            "ok": True,
            "post_id": args.post,
            "title": posts[args.post]["title"],
            "target_rel": target_rel,
            "model": model,
            "model_label": info["label"],
            "estimated_usd": info["usd_per_1k_image"],
            "estimated_jpy": info["jpy_approx"],
            "prompt_chars": len(prompt_text),
            "has_ref_image": ref_path is not None,
        }, ensure_ascii=False, indent=2))
        return 0

    if not args.output:
        print(json.dumps({"ok": False, "error": "--output is required"}, ensure_ascii=False))
        return 2

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print(json.dumps({"ok": False, "error": "GEMINI_API_KEY is not set"}, ensure_ascii=False))
        return 1

    try:
        res = generate_single(
            posts=posts,
            post_id=args.post,
            output=Path(args.output),
            model=model,
            call=http_call_once(model, api_key),
            custom_prompt=args.prompt,
            ref_path=ref_path,
        )
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "error": redact(str(exc), api_key), "calls": 0}
    res["error"] = redact(str(res.get("error", "")), api_key) if "error" in res else None
    if res["error"] is None:
        res.pop("error", None)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
