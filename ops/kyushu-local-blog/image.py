"""3. 画像部: 記事ごとに1枚の画像を Google Gemini で作る（有料、まこ承認 2026-12-11）。

関東サーファーKSの scripts/local_blog_image.php と同じ決まりを守る:
  - モデル gemini-2.5-flash-image、Flex 枠（service_tier "flex"、1枚およそ6円）
  - 1記事1枚、日本時間の1日に1枚まで。API を呼ぶ前に ledger.json に日付を予約し、
    ワークフローがその予約をコンテンツブランチに push してから呼ぶ（やり直しや異常終了で二重に払わない）
  - 1日の呼び出しは2回まで。2回目は 429/503（画像が返らない答え）のあと60秒待ってからだけ。200 の答えは、
    画像が使えなくても二度と呼ばない
  - 失敗したとき、または GEMINI_API_KEY が無いときは何も作らず、記事は SVG のイラストのまま
  - 記事の SVG を入力画像として送り、構図を保ったまま「写実とアニメ背景の中間」の幻想的な絵にする
  - 人・顔・文字・ロゴ・実在の店先は描かない。プロンプトは記事の地域・カテゴリ・季節・題名だけから作る
1日1枚を超える、または別のモデルに変えるときは、まこに確認してから。

  python3 -E image.py reserve  --dir=POSTS --images=IMAGES [--today=YYYY-MM-DD]   予約した記事IDを出力（無ければ空）
  python3 -E image.py svg      --dir=POSTS --post=ID                                入力にする SVG を出力
  python3 -E image.py generate --dir=POSTS --images=IMAGES --post=ID [--input=PNG]  GEMINI_API_KEY が必要
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import localblog  # noqa: E402

MODEL = "gemini-2.5-flash-image"
ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
MAX_CALLS = 2
MAX_BYTES = 450_000
MAX_RAW = 12_000_000
MAX_INPUT = 4_000_000
WIDTH = 1200

SCENES = {
    "kizakihama": "a long sandy beach south of Miyazaki city with phoenix palm trees along the shore",
    "aoshima": "the small green island of Aoshima surrounded by washboard-like wave-cut rocks, with subtropical trees",
    "hitotsuba": "a long straight beach backed by a deep black pine forest north of Miyazaki city",
    "hyuga": "the steep columnar sea cliffs of Hyuga and a wide sandy bay next to them",
    "ikuragahama": "a wide quiet beach with low green hills and fields behind it on the Miyazaki coast",
    "umegahama": "a rocky cove on the Nichinan coast with green subtropical hills",
    "koigaura": "a small cove near Cape Toi with grassy hills and a white lighthouse on the cape",
    "keya": "dark basalt sea columns and a sea cave on the Itoshima coast with clear blue water",
    "mitoma": "a wide sandy beach on Genkai Sea near Fukuoka with low dunes and pine trees",
    "hatsu": "a small fishing harbor and breakwater on the Genkai coast with low green hills",
    "tategami": "a tall natural stone pillar standing in the sea off the Karatsu coast",
    "eguchihama": "a long sandy beach on the Kagoshima coast at sunset over the East China Sea",
    "kyushu": "the coastline of Kyushu with green hills meeting a blue sea",
}
THEMES = {
    "event": "a seaside festival mood with paper lanterns and string lights, no crowd",
    "gourmet": "local seaside food such as fresh seafood on a wooden table outdoors, no shop front",
    "town": "the small seaside town streets and roofs near the beach, no shop signs",
    "season": "the seasonal colors of nature by the sea",
    "culture": "a quiet historic shrine or old stone path near the sea",
    "ocean": "clean waves and a tidy beach, the beauty of the ocean",
}


def season(date: str) -> str:
    m = int(date[5:7])
    return "spring" if 3 <= m <= 5 else "summer" if 6 <= m <= 8 else "autumn" if 9 <= m <= 11 else "winter"


def prompt(post: dict, with_input: bool = True) -> str:
    scene = SCENES.get(post.get("area"), SCENES["kyushu"])
    theme = THEMES.get(post.get("category"), THEMES["ocean"])
    title = str(post.get("title", "")).replace('"', "").replace("\n", " ").replace("\r", " ")
    style = ("in a style exactly halfway between ultra-detailed photorealism and high-quality Japanese anime background art "
             "(semi-real): finely detailed natural textures of sand, water and sky, luminous light, a glowing sky, soft haze "
             "and sparkling reflections, with a fantastical and mysterious atmosphere")
    start = (f"Transform the attached illustration {style}. Keep its composition and its subjects: the same layout, "
             "the same horizon, and the same objects in the same places and shapes. "
             if with_input else f"A wide picture of the Japanese coast for a local blog, {style}. ")
    return (start + f"Place: {scene}, in {season(post['date'])}. Mood: {theme}. "
            f'The article is titled "{title}" (use it only as a mood; do not write it). Wide 16:9 landscape. '
            "Strictly no people, no faces, no human figures, no animals in focus, no text, no letters, no numbers, "
            "no signs, no logos, no brand names, no flags, and no realistic depiction of any real shop or building front.")


def request_body(text: str, input_png: bytes = b"") -> bytes:
    parts = [{"text": text}]
    if input_png:
        parts.append({"inlineData": {"mimeType": "image/png", "data": base64.b64encode(input_png).decode()}})
    return json.dumps({
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "16:9"}},
        "service_tier": "flex",
    }, ensure_ascii=False).encode("utf-8")


def read_input(path: str) -> bytes:
    if not path:
        return b""
    p = Path(path)
    if not p.is_file() or p.is_symlink():
        return b""
    raw = p.read_bytes()
    if len(raw) > MAX_INPUT or raw[:8] != b"\x89PNG\r\n\x1a\n":
        return b""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            if im.format != "PNG" or not 400 <= im.width <= 2000:
                return b""
    except Exception:
        return b""
    return raw


def extract(answer: bytes) -> bytes:
    data = json.loads(answer)
    for part in (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []):
        inline = part.get("inlineData") or part.get("inline_data")
        if not isinstance(inline, dict):
            continue
        mime = inline.get("mimeType") or inline.get("mime_type") or ""
        if mime not in ("image/png", "image/jpeg", "image/webp"):
            continue
        b64 = inline.get("data") or ""
        if not b64 or len(b64) > MAX_RAW * 4 / 3 + 16:
            raise ValueError("image missing or too large")
        return base64.b64decode(b64, validate=True)
    raise ValueError("answer holds no image")


def to_webp(raw: bytes) -> bytes:
    from PIL import Image
    with Image.open(io.BytesIO(raw)) as im:
        if im.format not in ("PNG", "JPEG", "WEBP"):
            raise ValueError("not a PNG, JPEG or WebP image")
        w, h = im.size
        if w < 512 or h < 256 or w > 8000 or h > 8000:
            raise ValueError(f"unexpected image size {w}x{h}")
        if not 1.2 <= w / h <= 2.4:
            raise ValueError("image is not a wide landscape")
        nw = min(WIDTH, w)
        nh = round(h * nw / w)
        img = im.convert("RGB").resize((nw, nh), Image.LANCZOS)
    for q in (80, 70, 60, 50):
        buf = io.BytesIO()
        img.save(buf, "WEBP", quality=q, method=6)  # a fresh image: no metadata is carried over
        out = buf.getvalue()
        if out and len(out) <= MAX_BYTES:
            return out
    raise ValueError("image too large even at low quality")


def valid_file(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    raw = path.read_bytes()
    if not 1000 <= len(raw) <= MAX_BYTES or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
        return False
    try:
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            return im.format == "WEBP" and 400 <= im.width <= 2000 and im.height >= 200
    except Exception:
        return False


def load_ledger(images: Path) -> dict:
    f = images / "ledger.json"
    if not f.is_file():
        return {}
    data = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("ledger is not an object")
    return data


def save_ledger(images: Path, ledger: dict) -> None:
    images.mkdir(parents=True, exist_ok=True)
    keep = dict(sorted(ledger.items())[-120:])  # about four months
    tmp = images / "ledger.json.tmp"
    tmp.write_text(json.dumps(keep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(images / "ledger.json")


def reserve(posts: dict, images: Path, today: str) -> tuple[str, str]:
    ledger = load_ledger(images)
    if today in ledger:
        return "", f"today's image is already used ({ledger[today].get('status')})"
    for pid, post in sorted(posts.items()):
        if post.get("date") != today:
            continue
        if (images / f"{pid}.webp").exists():
            return "", f"{pid} already has an image"
        ledger[today] = {"post": pid, "status": "reserved", "calls": 0, "model": MODEL, "tier": "flex"}
        save_ledger(images, ledger)
        return pid, ""
    return "", "no post dated today"


def generate(posts: dict, pid: str, images: Path, today: str, call, sleep, input_png: bytes = b"") -> str:
    ledger = load_ledger(images)
    entry = ledger.get(today)
    if not isinstance(entry, dict) or entry.get("post") != pid or entry.get("status") != "reserved" or int(entry.get("calls", 0)) != 0:
        return f"failed: no fresh reservation for {pid} today"
    if pid not in posts:
        return "failed: post not found"
    body = request_body(prompt(posts[pid], bool(input_png)), input_png)
    result = "failed: no answer"
    for n in range(1, MAX_CALLS + 1):
        entry["calls"] = n
        ledger[today] = entry
        save_ledger(images, ledger)  # count the call before it is made
        status, answer = call(body)
        if status == 200:
            try:
                webp = to_webp(extract(answer))
                out = images / f"{pid}.webp"
                tmp = images / f"{pid}.webp.tmp"
                tmp.write_bytes(webp)
                tmp.replace(out)
                if not valid_file(out):
                    out.unlink()
                    raise ValueError("saved image failed validation")
                result = "ok"
            except Exception as exc:  # noqa: BLE001
                result = "failed: " + str(exc)
            break  # a 200 answer may be billed: never ask again
        result = f"failed: HTTP {status}"
        if status not in (429, 503) or n == MAX_CALLS:
            break
        sleep(60)
    entry["status"] = "ok" if result == "ok" else "failed"
    entry["note"] = result[:160]
    entry["input"] = "svg" if input_png else "none"
    ledger[today] = entry
    save_ledger(images, ledger)
    return result


def http_call(key: str):
    def call(body: bytes):
        # The key goes in a header, never in the URL, so it cannot show up in logs.
        req = urllib.request.Request(ENDPOINT, data=body, method="POST", headers={
            "Content-Type": "application/json", "x-goog-api-key": key, "X-Server-Timeout": "600"})
        try:
            with urllib.request.urlopen(req, timeout=660) as r:  # Flex requests can wait in a queue
                return r.status, r.read(MAX_RAW * 2)
        except urllib.error.HTTPError as exc:
            return exc.code, b""
        except OSError:
            return 0, b""
    return call


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["reserve", "svg", "generate"])
    ap.add_argument("--dir", action="append", default=[])
    ap.add_argument("--images")
    ap.add_argument("--post", default="")
    ap.add_argument("--input", default="")
    ap.add_argument("--today")
    args = ap.parse_args(argv)
    cfg = localblog.load_config()
    posts, _ = localblog.load_posts(args.dir)
    posts = localblog.valid_posts(posts, cfg, log=lambda m: print(m, file=sys.stderr))
    today = args.today or localblog.now_jst().date().isoformat()
    if args.command == "svg":
        if args.post not in posts:
            print("post not found", file=sys.stderr)
            return 1
        sys.stdout.write(localblog.art_svg(posts[args.post], cfg))
        return 0
    images = Path(args.images or "")
    if not args.images:
        print("--images is required", file=sys.stderr)
        return 2
    if args.command == "reserve":
        pid, reason = reserve(posts, images, today)
        if not pid:
            print("No image today: " + reason, file=sys.stderr)
        print(pid)
        return 0
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        print("GEMINI_API_KEY is not set; keeping the SVG.", file=sys.stderr)
        print("failed: no key")
        return 0
    input_png = read_input(args.input)
    if not input_png:
        print("No usable input picture; asking for the style in words only.", file=sys.stderr)
    print(generate(posts, args.post, images, today, http_call(key), time.sleep, input_png))
    return 0  # a failed image never fails the blog: the SVG stays


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
