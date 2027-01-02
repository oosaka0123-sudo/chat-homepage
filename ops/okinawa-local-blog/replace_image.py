"""沖縄サーファーOS 地域ブログ: 1記事・1枚限定・自動再試行なしの Gemini 画像差し替えツール。

既存 ops/okinawa-local-blog/image.py（週次バッチ・Flex・最大2回呼び出し）を変更せず、
workflow_dispatch（および Antigravity / スマホ GitHub 画面）から安全に1枚だけ生成・
検証し、既存画像を保ったまま専用PRブランチへ出力するための補助スクリプト。

セキュリティ・課金ガード:
  - API キーは環境変数 GEMINI_API_KEY から読み、HTTP ヘッダ x-goog-api-key にのみ渡す
  - HTTP リダイレクト（301/302/303/307/308）を完全禁止し、キー転送リスクを排除
  - キー値・応答ヘッダ・生の例外/エラー本文は標準出力/標準エラー/メタデータに出さない
  - replace-ledger.json により run_id / run_attempt==1 を事前予約し、再実行による重複課金を防止
  - 月間上限（既定30枚）および月間概算費用（USD/JPY）を自動集計
  - 1実行につき1記事・最大1回の HTTP 呼び出し（429/503 でも自動再試行しない）
  - 失敗・破損・サイズ超過時は既存 .webp を一切変更しない
  - dry-run ではネットワーク/API を一切呼ばず、対象記事・モデル・概算料金・当月集計のみ表示
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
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
import image as existing_image  # noqa: E402
import localblog  # noqa: E402

ALLOWED_MODELS: dict[str, dict[str, str]] = {
    "gemini-3.1-flash-lite-image": {
        "label": "Gemini 3.1 Flash Lite Image (Nano Banana 2 Lite)",
        "est_usd_1k": "0.0336",
        "est_jpy_note": "約5円前後（1ドル150円換算・入力トークン微増）",
        "status": "recommended",
    },
    "gemini-2.5-flash-image": {
        "label": "Gemini 2.5 Flash Image (Nano Banana, legacy)",
        "est_usd_1k": "0.0390",
        "est_jpy_note": "約6円前後（1ドル150円換算・2027-03-15終了予定）",
        "status": "deprecated-soon",
    },
}
DEFAULT_MODEL = "gemini-3.1-flash-lite-image"
LEDGER_FILENAME = "replace-ledger.json"
DEFAULT_MONTHLY_LIMIT = 30
USD_TO_JPY_EST = 150.0
MAX_PROMPT_CHARS = 4000
MAX_BYTES = existing_image.MAX_BYTES
WIDTH = 1200
HEIGHT = 675
RUN_ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Disallow all HTTP redirects so x-goog-api-key can never follow to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            "redirect blocked",
            headers,
            None,
        )


def sanitize_text(text: str, secret: str = "") -> str:
    """Redact API key substrings and cap message length for safe logging."""
    cleaned = str(text or "")
    if secret:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED]", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned[:200]


def sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def current_month_jst() -> str:
    return localblog.now_jst().strftime("%Y-%m")


def validate_inputs(post_id: str, model: str, prompt: str, posts: dict) -> tuple[str, str, str]:
    pid = (post_id or "").strip()
    if not localblog.ID_RE.match(pid):
        raise ValueError("post_id format is invalid (expected YYYY-MM-DD-slug)")
    if pid not in posts:
        raise ValueError(f"post_id not found in valid posts: {pid}")
    mdl = (model or DEFAULT_MODEL).strip()
    if mdl not in ALLOWED_MODELS:
        allowed = ", ".join(ALLOWED_MODELS)
        raise ValueError(f"model is not allowed: {mdl} (allowed: {allowed})")
    text = (prompt or "").strip()
    if not text:
        raise ValueError("prompt must not be empty")
    if len(text) > MAX_PROMPT_CHARS:
        raise ValueError(f"prompt exceeds {MAX_PROMPT_CHARS} characters")
    return pid, mdl, text


def load_ledger(images_dir: Path) -> dict:
    path = images_dir / LEDGER_FILENAME
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("replace-ledger is not a JSON object")
    return data


def save_ledger(images_dir: Path, ledger: dict) -> None:
    images_dir.mkdir(parents=True, exist_ok=True)
    # Keep ~18 months of entries (or latest 500 runs).
    keep = dict(sorted(ledger.items())[-500:])
    tmp = images_dir / f".{LEDGER_FILENAME}.tmp"
    tmp.write_text(json.dumps(keep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(images_dir / LEDGER_FILENAME)


def summarize_month(ledger: dict, month: str, monthly_limit: int = DEFAULT_MONTHLY_LIMIT) -> dict:
    if not MONTH_RE.match(month):
        raise ValueError(f"invalid month format: {month}")
    total_reserved = 0
    succeeded = 0
    failed = 0
    est_usd = 0.0
    for entry in ledger.values():
        if not isinstance(entry, dict) or entry.get("month") != month:
            continue
        total_reserved += 1
        status = entry.get("status")
        if status == "ok":
            succeeded += 1
        elif status == "failed":
            failed += 1
        try:
            est_usd += float(entry.get("est_usd", 0.0))
        except (TypeError, ValueError):
            pass
    return {
        "month": month,
        "reserved_or_called": total_reserved,
        "succeeded": succeeded,
        "failed": failed,
        "estimated_usd_total": round(est_usd, 4),
        "estimated_jpy_total": round(est_usd * USD_TO_JPY_EST),
        "monthly_limit": monthly_limit,
        "remaining": max(0, monthly_limit - total_reserved),
    }


def reserve_run(
    images_dir: Path,
    run_id: str,
    run_attempt: int,
    pid: str,
    model: str,
    month: str | None = None,
    monthly_limit: int = DEFAULT_MONTHLY_LIMIT,
) -> dict:
    """Reserve exactly one paid call for a run_id (must be attempt 1 and under monthly cap)."""
    if not RUN_ID_RE.match(run_id or ""):
        raise ValueError("invalid run_id")
    if int(run_attempt) != 1:
        raise ValueError("re-run blocked (run_attempt must be 1 to prevent duplicate billing)")
    if model not in ALLOWED_MODELS:
        raise ValueError(f"model is not allowed: {model}")
    target_month = month or current_month_jst()
    ledger = load_ledger(images_dir)
    key = f"run:{run_id}"
    if key in ledger:
        raise ValueError(f"run_id already reserved ({ledger[key].get('status')}); duplicate billing blocked")
    summary = summarize_month(ledger, target_month, monthly_limit)
    if summary["reserved_or_called"] >= monthly_limit:
        raise ValueError(f"monthly limit reached ({summary['reserved_or_called']}/{monthly_limit} for {target_month})")
    now_iso = localblog.now_jst().isoformat(timespec="seconds")
    entry = {
        "run_id": run_id,
        "run_attempt": int(run_attempt),
        "post_id": pid,
        "model": model,
        "month": target_month,
        "status": "reserved",
        "calls": 0,
        "est_usd": float(ALLOWED_MODELS[model]["est_usd_1k"]),
        "reserved_at": now_iso,
    }
    ledger[key] = entry
    save_ledger(images_dir, ledger)
    return {
        "ok": True,
        "reserved": entry,
        "month_summary": summarize_month(ledger, target_month, monthly_limit),
    }


def build_request_body(prompt: str, ref_paths: list[Path] | None = None) -> bytes:
    """Single-image 16:9 request body with optional reference images (max 3)."""
    import base64

    parts: list[dict] = []
    refs = list(ref_paths or [])
    if len(refs) > 3:
        raise ValueError("at most 3 reference images are supported")
    mime_map = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    for ref in refs:
        if not ref.is_file():
            raise ValueError(f"reference image not found: {ref.name}")
        mime = mime_map.get(ref.suffix.lower())
        if not mime:
            raise ValueError(f"unsupported reference image type: {ref.suffix}")
        raw = ref.read_bytes()
        if len(raw) > 8_000_000:
            raise ValueError(f"reference image too large: {ref.name}")
        parts.append({"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode("ascii")}})
    parts.append({"text": prompt})
    return json.dumps(
        {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {"aspectRatio": "16:9"},
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")


def endpoint_for(model: str) -> str:
    if model not in ALLOWED_MODELS:
        raise ValueError(f"model is not allowed: {model}")
    return f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def to_site_webp(raw: bytes) -> bytes:
    """Convert generated bytes to Okinawa Local Blog compliant 1200x675 WebP (<=450KB)."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(raw)) as im:
        im.verify()
    with Image.open(io.BytesIO(raw)) as im:
        if im.format not in ("PNG", "JPEG", "WEBP"):
            raise ValueError("generated file is not PNG, JPEG, or WebP")
        w, h = im.size
        if w < 512 or h < 256 or w > 8000 or h > 8000:
            raise ValueError(f"unexpected generated image size: {w}x{h}")
        if not 1.2 <= (w / h) <= 2.4:
            raise ValueError(f"unexpected aspect ratio: {w}x{h}")
        fitted = ImageOps.fit(im.convert("RGB"), (WIDTH, HEIGHT), method=Image.LANCZOS)

    for q in (82, 76, 70, 62, 54, 46):
        buf = io.BytesIO()
        fitted.save(buf, "WEBP", quality=q, method=6)
        data = buf.getvalue()
        if 1000 < len(data) <= MAX_BYTES:
            return data
    raise ValueError(f"generated WebP exceeded {MAX_BYTES} bytes even at quality=46")


def verify_webp_bytes(data: bytes) -> tuple[int, int, int]:
    """Check RIFF/WEBP header, byte bounds, and full Pillow pixel decode."""
    from PIL import Image

    if not 1000 < len(data) <= MAX_BYTES:
        raise ValueError(f"WebP size out of bounds: {len(data)}")
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("invalid WebP header")
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        if im.format != "WEBP":
            raise ValueError(f"unexpected format: {im.format}")
        if im.size != (WIDTH, HEIGHT):
            raise ValueError(f"unexpected WebP dimensions: {im.size}")
        return im.width, im.height, len(data)


def http_call_once(model: str, api_key: str):
    """Perform at most one HTTP POST with redirects blocked and key strictly in header."""
    url = endpoint_for(model)
    opener = urllib.request.build_opener(NoRedirectHandler())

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
            with opener.open(req, timeout=180) as resp:
                return resp.status, resp.read(existing_image.MAX_RAW * 2)
        except urllib.error.HTTPError as exc:
            # Never return raw response body or headers to avoid secret/echo leaks.
            return exc.code, b""
        except Exception:  # noqa: BLE001
            # Never propagate raw urllib/SSL exceptions that may contain URLs or credentials.
            return 0, b""

    return call


def plan_report(
    pid: str,
    model: str,
    prompt: str,
    images_dir: Path,
    monthly_limit: int = DEFAULT_MONTHLY_LIMIT,
    month: str | None = None,
) -> dict:
    target = images_dir / f"{pid}.webp"
    meta = ALLOWED_MODELS[model]
    target_month = month or current_month_jst()
    ledger = load_ledger(images_dir)
    return {
        "mode": "dry-run",
        "post_id": pid,
        "model": model,
        "model_label": meta["label"],
        "estimated_cost_usd": meta["est_usd_1k"],
        "estimated_cost_jpy_note": meta["est_jpy_note"],
        "max_api_calls": 1,
        "auto_retry": False,
        "redirects_allowed": False,
        "prompt_chars": len(prompt),
        "target_path": str(target),
        "existing_image_present": target.is_file(),
        "existing_image_bytes": target.stat().st_size if target.is_file() else 0,
        "existing_image_sha256": sha256_file(target),
        "month_summary": summarize_month(ledger, target_month, monthly_limit),
    }


def compose_with_overlay(raw_img: bytes, title: str, badge: str, position: str) -> bytes:
    """Composite title & badge overlay using compose_webp.py into a 1200x675 WebP."""
    import tempfile
    import compose_webp

    clean_title = title.replace("\\n", "\n")
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "src.png"
        dst = Path(td) / "out.webp"
        from PIL import Image
        import io as _io

        with Image.open(_io.BytesIO(raw_img)) as im:
            im.convert("RGB").save(src, "PNG")
        compose_webp.compose(src, dst, clean_title, badge, position, None)
        return dst.read_bytes()


def generate_and_replace(
    pid: str,
    model: str,
    prompt: str,
    images_dir: Path,
    call,
    run_id: str | None = None,
    api_key_for_scrub: str = "",
    monthly_limit: int = DEFAULT_MONTHLY_LIMIT,
    ref_paths: list[Path] | None = None,
    title: str = "",
    badge: str = "",
    position: str = "top-left",
) -> dict:
    """Call API strictly once; if run_id is supplied, enforce a fresh reservation in replace-ledger.json."""
    target = images_dir / f"{pid}.webp"
    existed_before = target.is_file()
    prev_bytes = target.stat().st_size if existed_before else 0
    prev_sha = sha256_file(target)

    ledger: dict | None = None
    entry: dict | None = None
    key = f"run:{run_id}" if run_id else ""
    if run_id:
        ledger = load_ledger(images_dir)
        entry = ledger.get(key)
        if (
            not isinstance(entry, dict)
            or entry.get("run_id") != run_id
            or entry.get("post_id") != pid
            or entry.get("status") != "reserved"
            or int(entry.get("calls", 0)) != 0
        ):
            return {
                "ok": False,
                "post_id": pid,
                "model": model,
                "http_status": 0,
                "error": "missing fresh reservation for run_id; API call blocked",
                "existing_image_kept": existed_before,
                "existing_image_sha256": prev_sha,
            }
        entry["calls"] = 1
        entry["called_at"] = localblog.now_jst().isoformat(timespec="seconds")
        ledger[key] = entry
        save_ledger(images_dir, ledger)  # record call BEFORE making the network request

    try:
        req_body = build_request_body(prompt, ref_paths=ref_paths)
        status, answer = call(req_body)
    except Exception:  # noqa: BLE001
        status, answer = 0, b""

    def finalize(result: dict) -> dict:
        if ledger is not None and entry is not None:
            entry["status"] = "ok" if result.get("ok") else "failed"
            entry["http_status"] = int(result.get("http_status", 200 if result.get("ok") else 0))
            entry["note"] = sanitize_text(result.get("error", "ok"), api_key_for_scrub)
            entry["completed_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            ledger[key] = entry
            save_ledger(images_dir, ledger)
            result["month_summary"] = summarize_month(ledger, entry["month"], monthly_limit)
        return result

    if status != 200:
        return finalize(
            {
                "ok": False,
                "post_id": pid,
                "model": model,
                "http_status": status,
                "error": f"API call failed with status {status} (no retry performed; existing image kept)",
                "existing_image_kept": existed_before,
                "existing_image_sha256": prev_sha,
            }
        )

    try:
        raw_img = existing_image.extract(answer)
        if title.strip():
            webp = compose_with_overlay(raw_img, title.strip(), badge.strip(), position)
        else:
            webp = to_site_webp(raw_img)
        w, h, size = verify_webp_bytes(webp)
    except Exception as exc:  # noqa: BLE001
        return finalize(
            {
                "ok": False,
                "post_id": pid,
                "model": model,
                "http_status": 200,
                "error": f"image validation failed ({sanitize_text(str(exc), api_key_for_scrub)}); existing image kept",
                "existing_image_kept": existed_before,
                "existing_image_sha256": prev_sha,
            }
        )

    images_dir.mkdir(parents=True, exist_ok=True)
    tmp = images_dir / f".{pid}.webp.tmp"
    try:
        tmp.write_bytes(webp)
        if not existing_image.valid_file(tmp):
            raise ValueError("existing_image.valid_file rejected output")
        tmp.replace(target)
    except Exception as exc:  # noqa: BLE001
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        return finalize(
            {
                "ok": False,
                "post_id": pid,
                "model": model,
                "http_status": 200,
                "error": f"failed to write output ({sanitize_text(str(exc), api_key_for_scrub)}); existing image kept",
                "existing_image_kept": existed_before,
                "existing_image_sha256": prev_sha,
            }
        )

    new_sha = sha256_file(target)
    meta = ALLOWED_MODELS[model]
    return finalize(
        {
            "ok": True,
            "post_id": pid,
            "model": model,
            "model_label": meta["label"],
            "estimated_cost_usd": meta["est_usd_1k"],
            "estimated_cost_jpy_note": meta["est_jpy_note"],
            "refs_used": len(ref_paths or []),
            "overlay_title": bool(title.strip()),
            "width": w,
            "height": h,
            "bytes": size,
            "new_sha256": new_sha,
            "previous_bytes": prev_bytes,
            "previous_sha256": prev_sha,
        }
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Safe single-image Gemini replacement for Okinawa local blog")
    ap.add_argument("command", choices=["dry-run", "reserve", "generate"])
    ap.add_argument("--dir", action="append", required=True, help="Posts directory")
    ap.add_argument("--images", required=True, help="Images directory")
    ap.add_argument("--post", required=True, help="Target post ID (YYYY-MM-DD-slug)")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="Allowlisted Gemini image model")
    ap.add_argument("--prompt", default="", help="Prompt text (or pass via IMAGE_PROMPT env var)")
    ap.add_argument("--ref", action="append", default=[], help="Reference image path (max 3)")
    ap.add_argument("--badge", default="", help="Optional overlay badge text")
    ap.add_argument("--title", default="", help="Optional overlay title text (\\n for line break)")
    ap.add_argument(
        "--position",
        choices=("top-left", "top-right", "bottom-left", "bottom-right"),
        default="top-left",
        help="Overlay corner",
    )
    ap.add_argument("--run-id", default="", help="Unique workflow run ID for duplicate-billing guard")
    ap.add_argument("--run-attempt", type=int, default=1, help="Workflow run attempt (must be 1)")
    ap.add_argument("--monthly-limit", type=int, default=DEFAULT_MONTHLY_LIMIT, help="Max images per month")
    ap.add_argument("--confirm-paid-run", default="", help="Must be YES_1_IMAGE for generate")
    ap.add_argument("--report", default="", help="Optional path to write JSON report (no secrets)")
    args = ap.parse_args(argv)

    prompt = args.prompt or os.environ.get("IMAGE_PROMPT", "")
    title = args.title or os.environ.get("OVERLAY_TITLE", "")
    badge = args.badge or os.environ.get("OVERLAY_BADGE", "")
    ref_paths = [Path(p) for p in args.ref]

    cfg = localblog.load_config()
    posts, _ = localblog.load_posts(args.dir)
    posts = localblog.valid_posts(posts, cfg, log=lambda m: print(m, file=sys.stderr))

    try:
        pid, model, clean_prompt = validate_inputs(args.post, args.model, prompt, posts)
    except ValueError as exc:
        print(f"ERROR: {sanitize_text(str(exc))}", file=sys.stderr)
        return 2

    images_dir = Path(args.images)
    if args.command == "dry-run":
        report = plan_report(pid, model, clean_prompt, images_dir, monthly_limit=args.monthly_limit)
        report["refs_used"] = len(ref_paths)
        report["overlay_title"] = bool(title.strip())
        out = json.dumps(report, ensure_ascii=False, indent=2)
        if args.report:
            Path(args.report).write_text(out + "\n", encoding="utf-8")
        print(out)
        return 0

    if args.command == "reserve":
        try:
            report = reserve_run(
                images_dir,
                run_id=args.run_id,
                run_attempt=args.run_attempt,
                pid=pid,
                model=model,
                monthly_limit=args.monthly_limit,
            )
        except ValueError as exc:
            print(f"ERROR: {sanitize_text(str(exc))}", file=sys.stderr)
            return 2
        out = json.dumps(report, ensure_ascii=False, indent=2)
        if args.report:
            Path(args.report).write_text(out + "\n", encoding="utf-8")
        print(out)
        return 0

    if args.confirm_paid_run != "YES_1_IMAGE":
        print("ERROR: --confirm-paid-run=YES_1_IMAGE is required for paid generate mode", file=sys.stderr)
        return 2
    if args.run_attempt != 1:
        print("ERROR: re-run blocked (run_attempt must be 1)", file=sys.stderr)
        return 2

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("ERROR: GEMINI_API_KEY is not set; existing image kept", file=sys.stderr)
        return 1

    report = generate_and_replace(
        pid,
        model,
        clean_prompt,
        images_dir,
        http_call_once(model, api_key),
        run_id=args.run_id or None,
        api_key_for_scrub=api_key,
        monthly_limit=args.monthly_limit,
        ref_paths=ref_paths,
        title=title,
        badge=badge,
        position=args.position,
    )
    out = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        Path(args.report).write_text(out + "\n", encoding="utf-8")
    print(out)
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
