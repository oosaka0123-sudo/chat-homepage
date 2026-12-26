"""3. 画像部: 記事ごとに1枚の画像を Google Gemini で作る（有料。毎週まこの「はい」のあとだけ）。

関東サーファーKSの scripts/local_blog_image.php（PR 162・164）と同じ決まりを守る:
  - モデル gemini-2.5-flash-image、Flex 枠（service_tier "flex"、1枚およそ3円）
  - 1記事1枚。週のまとめで1回に7枚まで（まこが週の確認で「はい」と答えた記事だけ）
  - API を呼ぶ前に ledger.json に記事ごとの予約（キー post:記事ID）を書き、ワークフローがその予約を
    コンテンツブランチに push してから呼ぶ（やり直しや異常終了で二重に払わない）
  - 1枚あたりの呼び出しは2回まで。2回目は 429/503（画像が返らない答え）のあと60秒待ってからだけ。200 の答えは、
    画像が使えなくても二度と呼ばない
  - 失敗したとき、または GEMINI_API_KEY が無いときは何も作らず、記事は SVG のイラストのまま
  - 入力画像は送らず、記事の場所・時間帯・季節・題名と要約から、新しくセミリアル（写実とアニメ背景の中間）の絵を描く
  - 人・顔・文字・ロゴ・実在の店先は描かない
ワークフローは自動では呼ばない（workflow_dispatch で記事IDを渡したときだけ）。

  python3 -E image.py reserve-batch --dir=POSTS --images=IMAGES --posts=ID,ID,...   予約した記事IDを1行ずつ出力
  python3 -E image.py generate      --dir=POSTS --images=IMAGES --post=ID           GEMINI_API_KEY が必要
  python3 -E image.py prompt        --dir=POSTS --post=ID                           送る文を表示（API は呼ばない）
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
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
MAX_BATCH = 7
WIDTH = 1200

SCENES = {
    "sunabe": "the Sunabe seawall promenade in Chatan with a calm turquoise lagoon and coral reef",
    "maeda": "the rugged limestone cliffs of Cape Maeda in Onna with deep blue clear water",
    "zanpa": "the high cliffs of Cape Zanpa in Yomitan with a white lighthouse above the East China Sea",
    "toguchi": "a small sandy beach with a rocky reef at Toguchi in Yomitan",
    "ikei": "the small island of Ikei reached by a long causeway over shallow emerald water",
    "tengan": "a gentle sandy cove at Tengan in Uruma with low green hills",
    "ishikawa": "the calm bay of Ishikawa in Uruma with a small harbor and green hills",
    "suicide": "the rocky coast at Komesu in Itoman with jagged coral rocks and deep blue sea",
    "odo": "the coral reef flats of Odo beach in Itoman at low tide with rock pools",
    "aha": "a quiet river mouth beach at Aha in the subtropical Yanbaru forest",
    "kochan": "the high limestone cliffs of Cape Hedo at the northern tip of Okinawa with a grassy headland",
    "yona": "a long quiet beach at Yona backed by the green Yanbaru forest",
    "okinawa": "the Okinawa coastline with coral reefs, turquoise water and green subtropical hills",
}
THEMES = {
    "event": "the place and the things of the local event the article describes, ready and waiting, with no crowd",
    "gourmet": "the local food the article describes, beautifully arranged on a wooden table outdoors by the sea, no shop front",
    "town": "the seaside town streets and red-tiled roofs the article describes, no readable signs",
    "season": "the seasonal subtropical nature by the sea the article describes",
    "culture": "the historic place by the sea the article describes, such as a gusuku stone wall or an old stone path",
    "ocean": "the clean sea, coral reef and beach the article describes",
}
TIMES = {
    "dawn": "at dawn just after sunrise, the sun already above the horizon, a bright clear sky and fresh morning light, everything well lit",
    "day": "in bright daytime midday sunshine under a deep clear blue sky with a few white clouds, strong sunlight and crisp shadows",
    "sunset": "at sunset, but brightly exposed: the sun still above the horizon, a glowing golden and orange sky, the whole scene well lit and colorful",
    "night": "in the evening blue hour just after sunset, the sky still a bright deep blue rather than black, many warm lights glowing, the scene brightly lit and easy to see",
}
CLOCK_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3])[:：][0-5]\d")


def season(date: str) -> str:
    m = int(date[5:7])
    return "spring" if 3 <= m <= 5 else "summer" if 6 <= m <= 8 else "autumn" if 9 <= m <= 11 else "winter"


def time_of_day(post: dict) -> str:
    """The post's art.scene if set, else the first clock time in its facts or lead, else daytime."""
    art = post.get("art") if isinstance(post.get("art"), dict) else {}
    if art.get("scene") in TIMES:
        return TIMES[art["scene"]]
    text = " ".join(str(f.get("value", "")) for f in post.get("facts") or [] if isinstance(f, dict)) + " " + str(post.get("lead", ""))
    m = CLOCK_RE.search(text)
    if m:
        h = int(m.group(1))
        return TIMES["night" if h < 4 else "dawn" if h < 8 else "day" if h < 16 else "sunset" if h < 18 else "night"]
    return TIMES["day"]


def _clean(value) -> str:
    return " ".join(str(value or "").replace('"', "").replace("“", "").replace("”", "").split())


def prompt(post: dict) -> str:
    scene = SCENES.get(post.get("area"), SCENES["okinawa"])
    theme = THEMES.get(post.get("category"), THEMES["ocean"])
    about = _clean(post.get("title")) + " / " + _clean(post.get("description"))
    return ("Create a brand-new picture for a local blog article. Do not draw a flat vector illustration, an icon, "
            "a cartoon or a simple shapes drawing. "
            "Style: exactly halfway between ultra-detailed photorealism and high-quality Japanese anime background art "
            "(semi-real), like a richly painted anime film background with photographic detail: real materials and "
            "textures, natural depth, luminous light and sparkling reflections. "
            "Bright and cheerful: high-key bright exposure, vivid saturated colors, clear air with no gloom, no dark "
            "or murky areas, no heavy shadows and no dull haze; even sunset and evening scenes stay bright and colorful. "
            "Very high resolution and razor-sharp fine detail everywhere, from the foreground to the far horizon. "
            "Shot with a wide-angle lens: a broad, open view that shows a lot of the landscape and sky. "
            f'What the article is about (in Japanese; use it only to choose what to show, never write it): "{about}". '
            f"Main subject, large and close in the foreground: {theme}. "
            f"Time: {time_of_day(post)}, in {season(post['date'])}. "
            f"Place: the seaside of Okinawa Island near {scene}; that landmark may appear small in the far background or be left out. "
            "Wide 16:9 landscape, wide-angle. "
            "Strictly no people, no faces, no human figures, no animals in focus, no text, no letters, no numbers, "
            "no signs, no logos, no brand names, no flags, and no realistic depiction of any real shop or building front.")


def request_body(text: str) -> bytes:
    """The prompt alone: no input picture."""
    return json.dumps({
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "16:9"}},
        "service_tier": "flex",
    }, ensure_ascii=False).encode("utf-8")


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


def reserve_batch(posts: dict, images: Path, wanted: list[str], today: str) -> tuple[list[str], list[str]]:
    """Reserve one image for each named post (the week まこ approved). Returns (reserved ids, notes)."""
    if len(wanted) > MAX_BATCH:
        return [], [f"at most {MAX_BATCH} posts in one batch"]
    ledger = load_ledger(images)
    reserved, notes = [], []
    day = localblog.parse_date(today)
    for pid in wanted:
        post = posts.get(pid)
        if not post:
            notes.append(f"{pid}: not a valid post")
            continue
        ahead = (localblog.parse_date(post["date"]) - day).days
        if not 0 <= ahead <= 8:
            notes.append(f"{pid}: not dated in the coming week")
            continue
        if (images / f"{pid}.webp").exists():
            notes.append(f"{pid}: already has an image")
            continue
        if "post:" + pid in ledger:
            notes.append(f"{pid}: already tried ({ledger['post:' + pid].get('status')})")
            continue
        ledger["post:" + pid] = {"post": pid, "status": "reserved", "calls": 0, "model": MODEL, "tier": "flex", "reserved": today}
        reserved.append(pid)
    if reserved:
        save_ledger(images, ledger)
    return reserved, notes


def generate(posts: dict, pid: str, images: Path, call, sleep) -> str:
    ledger = load_ledger(images)
    key = "post:" + pid
    entry = ledger.get(key)
    if not isinstance(entry, dict) or entry.get("post") != pid or entry.get("status") != "reserved" or int(entry.get("calls", 0)) != 0:
        return f"failed: no fresh reservation for {pid}"
    if pid not in posts:
        return "failed: post not found"
    body = request_body(prompt(posts[pid]))
    result = "failed: no answer"
    for n in range(1, MAX_CALLS + 1):
        entry["calls"] = n
        ledger[key] = entry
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
    ledger[key] = entry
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
    ap.add_argument("command", choices=["reserve-batch", "generate", "prompt"])
    ap.add_argument("--dir", action="append", default=[])
    ap.add_argument("--images")
    ap.add_argument("--post", default="")
    ap.add_argument("--posts", default="")
    ap.add_argument("--today")
    args = ap.parse_args(argv)
    cfg = localblog.load_config()
    posts, _ = localblog.load_posts(args.dir)
    posts = localblog.valid_posts(posts, cfg, log=lambda m: print(m, file=sys.stderr))
    today = args.today or localblog.now_jst().date().isoformat()
    if args.command == "prompt":
        if args.post not in posts:
            print("post not found", file=sys.stderr)
            return 1
        print(prompt(posts[args.post]))
        return 0
    if not args.images:
        print("--images is required", file=sys.stderr)
        return 2
    images = Path(args.images)
    if args.command == "reserve-batch":
        wanted = [x for x in re.split(r"[\s,]+", args.posts) if x]
        if not all(localblog.ID_RE.match(x) for x in wanted):
            print("--posts must be post ids", file=sys.stderr)
            return 2
        reserved, notes = reserve_batch(posts, images, wanted, today)
        for n in notes:
            print("No image: " + n, file=sys.stderr)
        print("\n".join(reserved))
        return 0
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        print("GEMINI_API_KEY is not set; keeping the SVG.", file=sys.stderr)
        print("failed: no key")
        return 0
    print(generate(posts, args.post, images, http_call(key), time.sleep))
    return 0  # a failed image never fails the blog: the SVG stays


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
