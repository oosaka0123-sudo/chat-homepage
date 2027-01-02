"""東北サーファーKS 地域ブログ（https://tohoku.rss7.net/local-blog/）の企画・検査・組版。

Python 3 標準ライブラリだけで動く。外部 API・課金なし。

部署との対応（README.md も参照）
  1. 企画部   plan()      その日の地域とカテゴリ、直近45日の題名・出典を出す
  2. 取材・執筆部         毎日の書き手（アンチグラビティ、Web検索）。ROUTINE.md。このファイルは plan・validate だけ使う
  3. 画像部   art_svg()   記事ごとの SVG イラスト（Gemini 画像は image.py、失敗時はこの SVG）
  4. 検査部   validate()  形式・文字数・出典・重複・HTML/URL 混入（--batch で翌週7本まで）
  5. 公開部   build()     一覧・記事・posts.json・CSS・JS を組版（記事の日付の 05:00 JST 以降だけ）
                          ヘッダー・フッターは本番ページ（--shell）か保存した控え（shell.html）から写す
  6. 本番配信 publish.py  ロリポップへバックアップ付きで同期

使い方
  python3 localblog.py plan --dir=DIR [--dir=DIR ...] [--today=YYYY-MM-DD]
  python3 localblog.py validate --dir=DIR [--dir=DIR ...] [--new=FILE ...] [--batch]
  python3 localblog.py build OUTDIR --dir=DIR [--dir=DIR ...] [--images=DIR ...] [--shell=PAGE.html]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_FILE = HERE / "config.json"
JST = dt.timezone(dt.timedelta(hours=9))
POST_SCHEMA = "tohoku-local-blog-post-v1"
INDEX_SCHEMA = "tohoku-local-blog-index-v1"
MAX_FILE = 64_000
SPOTS = [
    ("misawa", "三沢"), ("momoishi", "百石"), ("shichiri-nagahama", "七里長浜"), ("taneichi", "種市"), ("namiita", "浪板"),
    ("koizumi", "小泉"), ("shobutahama", "菖蒲田浜"), ("sendai-shinko", "仙台新港"), ("kitaizumi", "北泉"), ("iwasawa", "岩沢"),
    ("yotsukura", "四倉"), ("miyazawa", "宮沢"), ("nishime", "西目"), ("miyanoura", "宮野浦"), ("yunohama", "湯野浜"),
]
SPOT_NAMES = dict(SPOTS)
WEEKDAYS = "月火水木金土日"
ID_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-([a-z0-9]+(?:-[a-z0-9]+)*)$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAPS_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{20,100}$")
FORBIDDEN_TEXT = re.compile(r"(<|>|https?:|www\.|://|\bjavascript:)", re.I)
SCENES = ("dawn", "day", "sunset", "night")
MOTIFS = ("lights", "food", "town", "flowers", "lanterns", "waves", "shrine")
POST_KEYS = {"schema_version", "date", "slug", "area", "category", "title", "description", "lead",
             "facts", "sections", "sources", "art", "place"}
REQUIRED_KEYS = POST_KEYS - {"facts", "art", "place"}


def load_config(path: Path = CONFIG_FILE) -> dict:
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if cfg.get("schema_version") != "tohoku-local-blog-config-v1":
        raise ValueError("unexpected config schema")
    for key in cfg["rotation"]:
        if key not in cfg["areas"]:
            raise ValueError("rotation names an unknown area: " + key)
    for key, area in cfg["areas"].items():
        if area["region"] not in cfg["regions"]:
            raise ValueError("area has an unknown region: " + key)
        for spot in area["spots"]:
            if spot not in SPOT_NAMES:
                raise ValueError("area names an unknown spot: " + spot)
    covered = {s for a in cfg["areas"].values() for s in a["spots"]}
    if covered != set(SPOT_NAMES):
        raise ValueError("every spot must belong to exactly one area")
    return cfg


def now_jst() -> dt.datetime:
    forced = os.environ.get("TLB_NOW")
    if forced:
        return dt.datetime.fromisoformat(forced).astimezone(JST)
    return dt.datetime.now(JST)


def parse_date(text: str) -> dt.date:
    if not isinstance(text, str) or not DATE_RE.match(text):
        raise ValueError("bad date")
    return dt.date.fromisoformat(text)


def jp_date(day: str) -> str:
    d = parse_date(day)
    return f"{d.year}年{d.month}月{d.day}日（{WEEKDAYS[d.weekday()]}）"


# ---------------------------------------------------------------- loading


def load_posts(dirs: list[str | Path]) -> tuple[dict[str, dict], list[str]]:
    """Read every *.json post. Returns (posts by id, problems). Same id twice is a problem."""
    posts: dict[str, dict] = {}
    problems: list[str] = []
    for directory in dirs:
        base = Path(directory)
        if not base.is_dir():
            continue
        for file in sorted(base.glob("*.json")):
            if file.is_symlink() or not file.is_file():
                problems.append(f"{file.name}: not a regular file")
                continue
            if file.stat().st_size > MAX_FILE:
                problems.append(f"{file.name}: file too large")
                continue
            try:
                post = json.loads(file.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                problems.append(f"{file.name}: not valid JSON ({exc.__class__.__name__})")
                continue
            if not isinstance(post, dict):
                problems.append(f"{file.name}: not an object")
                continue
            post_id = file.stem
            if post_id in posts:
                problems.append(f"{file.name}: the same post exists twice")
                continue
            post["_id"] = post_id
            posts[post_id] = post
    return posts, problems


# ---------------------------------------------------------------- 検査部


def _text(errors: list[str], where: str, value, lo: int, hi: int, single_line: bool = True) -> None:
    if not isinstance(value, str):
        errors.append(f"{where}: must be text")
        return
    n = len(value.strip())
    if n < lo or n > hi:
        errors.append(f"{where}: {n} characters (allowed {lo}-{hi})")
    if value != value.strip():
        errors.append(f"{where}: remove spaces at the start or end")
    if single_line and ("\n" in value or "\r" in value):
        errors.append(f"{where}: must be one line")
    if FORBIDDEN_TEXT.search(value):
        errors.append(f"{where}: no links, URLs or HTML in the text")


def validate_post(post: dict, cfg: dict) -> list[str]:
    errors: list[str] = []
    post_id = post.get("_id", "")
    keys = set(post) - {"_id"}
    for missing in sorted(REQUIRED_KEYS - keys):
        errors.append(f"missing field: {missing}")
    for extra in sorted(keys - POST_KEYS):
        errors.append(f"unknown field: {extra}")
    if post.get("schema_version") != POST_SCHEMA:
        errors.append("schema_version must be " + POST_SCHEMA)
    date, slug = post.get("date"), post.get("slug")
    try:
        parse_date(date)
    except (ValueError, TypeError):
        errors.append("date must be YYYY-MM-DD")
    if not isinstance(slug, str) or not SLUG_RE.match(slug) or not 3 <= len(slug) <= 60:
        errors.append("slug: lowercase English words joined by hyphens, 3-60 characters")
    if post_id and post_id != f"{date}-{slug}":
        errors.append("file name must be DATE-SLUG.json, matching date and slug")
    if post.get("area") not in cfg["areas"]:
        errors.append("area must be one of: " + ", ".join(cfg["areas"]))
    if post.get("category") not in cfg["categories"]:
        errors.append("category must be one of: " + ", ".join(cfg["categories"]))
    _text(errors, "title", post.get("title"), 8, 60)
    _text(errors, "description", post.get("description"), 40, 140)
    _text(errors, "lead", post.get("lead"), 40, 300, single_line=False)

    facts = post.get("facts", [])
    if not isinstance(facts, list) or len(facts) > 8:
        errors.append("facts: a list of at most 8")
        facts = []
    for i, fact in enumerate(facts):
        if not isinstance(fact, dict) or set(fact) != {"label", "value"}:
            errors.append(f"facts[{i}]: needs exactly label and value")
            continue
        _text(errors, f"facts[{i}].label", fact["label"], 1, 20)
        _text(errors, f"facts[{i}].value", fact["value"], 1, 120)

    sections = post.get("sections")
    total = len(post["lead"]) if isinstance(post.get("lead"), str) else 0
    if not isinstance(sections, list) or not 2 <= len(sections) <= 6:
        errors.append("sections: 2-6 sections")
        sections = sections if isinstance(sections, list) else []
    for i, section in enumerate(sections):
        if not isinstance(section, dict) or set(section) != {"heading", "paragraphs"}:
            errors.append(f"sections[{i}]: needs exactly heading and paragraphs")
            continue
        _text(errors, f"sections[{i}].heading", section["heading"], 2, 40)
        paragraphs = section["paragraphs"]
        if not isinstance(paragraphs, list) or not 1 <= len(paragraphs) <= 6:
            errors.append(f"sections[{i}].paragraphs: 1-6 paragraphs")
            continue
        for j, para in enumerate(paragraphs):
            _text(errors, f"sections[{i}].paragraphs[{j}]", para, 20, 420)
            if isinstance(para, str):
                total += len(para)
    if not 600 <= total <= 4000:
        errors.append(f"lead and paragraphs together: {total} characters (allowed 600-4000)")

    sources = post.get("sources")
    if not isinstance(sources, list) or not 1 <= len(sources) <= 5:
        errors.append("sources: 1-5 sources")
        sources = []
    seen = set()
    for i, src in enumerate(sources):
        if not isinstance(src, dict) or set(src) != {"title", "publisher", "url", "checked"}:
            errors.append(f"sources[{i}]: needs exactly title, publisher, url and checked")
            continue
        _text(errors, f"sources[{i}].title", src["title"], 2, 120)
        _text(errors, f"sources[{i}].publisher", src["publisher"], 2, 60)
        url = src["url"]
        if not isinstance(url, str) or not re.match(r"^https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/[^\s\"'<>]*)?$", url) or len(url) > 400:
            errors.append(f"sources[{i}].url: must be an https address without spaces or quotes")
        elif url in seen:
            errors.append(f"sources[{i}].url: listed twice")
        seen.add(url)
        try:
            checked = parse_date(src["checked"])
            if isinstance(date, str) and DATE_RE.match(date):
                gap = (parse_date(date) - checked).days
                limit = int(cfg.get("source_check_max_days", 9))  # the weekly batch is checked on Saturday for up to 8 days ahead
                if gap < 0 or gap > limit:
                    errors.append(f"sources[{i}].checked: must be the post date or up to {limit} days before")
        except (ValueError, TypeError):
            errors.append(f"sources[{i}].checked must be YYYY-MM-DD")

    art = post.get("art")
    if art is not None:
        if not isinstance(art, dict) or not art or set(art) - {"scene", "motif"}:
            errors.append("art: only scene and/or motif")
        else:
            if "scene" in art and art["scene"] not in SCENES:
                errors.append("art.scene must be one of: " + ", ".join(SCENES))
            if "motif" in art and art["motif"] not in MOTIFS:
                errors.append("art.motif must be one of: " + ", ".join(MOTIFS))

    place = post.get("place")
    if place is not None:
        if not isinstance(place, dict) or not {"name", "query"} <= set(place) or set(place) - {"name", "query", "zoom"}:
            errors.append("place: needs name and query (optional zoom)")
        else:
            _text(errors, "place.name", place.get("name"), 1, 40)
            _text(errors, "place.query", place.get("query"), 2, 120)
            if "zoom" in place:
                z = place["zoom"]
                if isinstance(z, bool) or not isinstance(z, int) or not 14 <= z <= 20:
                    errors.append("place.zoom must be an integer 14-20")
    return errors


def recent(posts: dict[str, dict], today: dt.date, days: int = 45, exclude: str = "") -> list[dict]:
    out = []
    for pid, post in posts.items():
        if pid == exclude:
            continue
        try:
            d = parse_date(post.get("date"))
        except (ValueError, TypeError):
            continue
        if 0 <= (today - d).days <= days:
            out.append(post)
    return sorted(out, key=lambda p: p["_id"], reverse=True)


def validate_new(post: dict, posts: dict[str, dict], cfg: dict, batch: bool = False) -> list[str]:
    """Extra checks for a new post against the others.

    A daily post must be dated today (JST, one day of slack). With batch=True (the weekly batch that
    まこ approves on Saturday) it may be dated from today up to batch_max_days_ahead days ahead.
    """
    errors = []
    try:
        day = parse_date(post.get("date"))
    except (ValueError, TypeError):
        return ["date must be YYYY-MM-DD"]
    for other in posts.values():
        if other["_id"] == post["_id"]:
            continue
        if other.get("date") == post.get("date"):
            errors.append("another post already uses this date (one post a day)")
        if other.get("slug") == post.get("slug"):
            errors.append("slug already used by " + other["_id"])
    old = recent(posts, day, 45, exclude=post["_id"])
    titles = {p.get("title") for p in old}
    urls = {s.get("url") for p in old for s in p.get("sources", []) if isinstance(s, dict)}
    if post.get("title") in titles:
        errors.append("the same title was used in the last 45 days")
    for src in post.get("sources", []) if isinstance(post.get("sources"), list) else []:
        if isinstance(src, dict) and src.get("url") in urls:
            errors.append("source used in the last 45 days: " + str(src.get("url")))
    today = now_jst().date()
    if batch:
        ahead = int(cfg.get("batch_max_days_ahead", 8))
        if not 0 <= (day - today).days <= ahead:
            errors.append(f"a batch post must be dated from today up to {ahead} days ahead (JST)")
    elif (day - today).days > 1 or (today - day).days > 1:
        errors.append("a new post must be dated today (JST)")
    return errors


def valid_posts(posts: dict[str, dict], cfg: dict, log=print) -> dict[str, dict]:
    good = {}
    for pid, post in posts.items():
        errs = validate_post(post, cfg)
        if errs:
            log(f"::warning::local blog post skipped: {pid}: " + "; ".join(errs[:5]))
            continue
        good[pid] = post
    return good


def is_visible(post: dict, cfg: dict, now: dt.datetime) -> bool:
    if post.get("slug") in cfg.get("blocked_slugs", []) or post["_id"] in cfg.get("blocked_slugs", []):
        return False
    day = parse_date(post["date"])
    opens = dt.datetime(day.year, day.month, day.day, int(cfg.get("publish_hour_jst", 12)), tzinfo=JST)
    return now >= opens


# ---------------------------------------------------------------- 企画部


def plan(posts: dict[str, dict], cfg: dict, today: dt.date) -> dict:
    rotation = cfg["rotation"]
    last_used: dict[str, str] = {}
    for post in posts.values():
        area, date = post.get("area"), post.get("date")
        if area in rotation and isinstance(date, str) and date <= today.isoformat():
            last_used[area] = max(last_used.get(area, ""), date)
    offset = today.toordinal() % len(rotation)
    order = rotation[offset:] + rotation[:offset]
    by_age = sorted(order, key=lambda a: (last_used.get(a, ""), order.index(a)))
    category = cfg["weekday_categories"][str(today.isoweekday())]
    fallback = [category] + [c for c in cfg["category_fallback_order"] if c != category]
    old = recent(posts, today, 45)
    first = by_age[0]
    area = cfg["areas"][first]
    return {
        "today": today.isoformat(),
        "weekday": WEEKDAYS[today.weekday()],
        "already_posted_today": [p["_id"] for p in posts.values() if p.get("date") == today.isoformat()],
        "first_choice": {"area": first, "name": area["name"], "region": area["region"], "towns": area["towns"],
                          "category": category, "category_name": cfg["categories"][category]},
        "area_fallback_order": by_age[1:],
        "category_fallback_order": fallback[1:],
        "recent_posts_45_days": [f'{p["_id"]} {p.get("title", "")}' for p in old],
        "source_urls_used_45_days": sorted({s.get("url") for p in old for s in p.get("sources", []) if isinstance(s, dict)}),
    }


# ---------------------------------------------------------------- 画像部（SVG）

PALETTES = {
    "dawn": ("#24345f", "#f2a7a0", "#ffd9a8", "#2f6f8f", "#1b4a63"),
    "day": ("#3b8fd0", "#9fd6f0", "#e8f6ff", "#1f7fa8", "#155a7a"),
    "sunset": ("#3a2457", "#e7685a", "#ffc46b", "#3d5f86", "#22405c"),
    "night": ("#05111f", "#123457", "#29507a", "#0e3550", "#082331"),
}
DEFAULT_SCENE = {"event": "night", "gourmet": "day", "town": "day", "season": "dawn", "culture": "sunset", "ocean": "day"}
DEFAULT_MOTIF = {"event": "lanterns", "gourmet": "food", "town": "town", "season": "flowers", "culture": "shrine", "ocean": "waves"}


def _seed(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)


def _landmark(kind: str, ink: str, light: str) -> str:
    g = f'<g fill="{ink}">'
    if kind == "palms":
        trunks = "".join(f'<path d="M{x} 470 q-6 -70 {d} -140" stroke="{ink}" stroke-width="9" fill="none"/>'
                         f'<g transform="translate({x + d},{330})">' + "".join(
                             f'<path d="M0 0 q{a} {b} {a * 2} {b + 30}" stroke="{ink}" stroke-width="7" fill="none"/>'
                             for a, b in ((-40, -10), (40, -10), (-30, 10), (30, 10), (0, -30))) + "</g>"
                         for x, d in ((820, 14), (900, -10), (980, 18)))
        return trunks
    if kind == "island":
        return (g + '<ellipse cx="760" cy="450" rx="170" ry="34"/><path d="M620 450 q140 -120 280 0z"/>'
                + "".join(f'<circle cx="{x}" cy="{y}" r="26"/>' for x, y in ((690, 392), (740, 372), (800, 370), (850, 392)))
                + "</g>" + "".join(f'<rect x="{560 + i * 46}" y="{474 + (i % 2) * 8}" width="30" height="5" rx="2" fill="{light}" opacity=".5"/>' for i in range(12)))
    if kind == "pines":
        return g + "".join(f'<path d="M{x} 470 l26 -80 l26 80z"/><path d="M{x + 6} 420 l20 -60 l20 60z"/>' for x in range(60, 1180, 58)) + "</g>"
    if kind == "cliffs":
        return g + '<path d="M740 470 V330 h30 V310 h34 V340 h30 V300 h36 V330 h40 V470z"/>' + "".join(
            f'<rect x="{748 + i * 34}" y="350" width="3" height="110" fill="{light}" opacity=".35"/>' for i in range(6)) + "</g>"
    if kind == "hills":
        return g + '<path d="M0 470 q200 -120 420 -40 q220 -110 460 -10 q160 -60 320 10 V470z" opacity=".85"/></g>'
    if kind == "rocks":
        return g + '<path d="M120 470 q40 -90 120 -60 q40 -40 90 60z"/><path d="M900 470 q30 -70 90 -50 q60 -10 80 50z"/></g>'
    if kind == "lighthouse":
        return (g + '<path d="M600 470 q260 -170 600 -40 V470z"/></g>'
                f'<path d="M940 360 l10 -90 h22 l10 90z" fill="{light}"/><rect x="944" y="262" width="34" height="14" fill="{ink}"/>'
                f'<path d="M961 268 L1180 230 L1180 300z" fill="{light}" opacity=".25"/>')
    if kind == "basalt":
        cols = "".join(f'<rect x="{640 + i * 26}" y="{330 + (i * 37) % 50}" width="22" height="{140 - (i * 37) % 50}"/>' for i in range(14))
        return g + cols + '</g><path d="M760 470 q30 -70 60 0z" fill="#000" opacity=".55"/>'
    if kind == "dunes":
        return f'<path d="M0 470 q300 -40 600 -10 q300 -40 600 0 V470z" fill="{light}" opacity=".45"/>' + g + "".join(
            f'<rect x="{900 + i * 22}" y="{430 - (i * 29) % 40}" width="16" height="{40 + (i * 29) % 40}" opacity=".6"/>' for i in range(10)) + "</g>"
    if kind == "harbor":
        return (g + '<rect x="560" y="440" width="560" height="16"/><rect x="1080" y="400" width="22" height="56"/></g>'
                + "".join(f'<path d="M{x} 470 h60 l-12 18 h-36z" fill="{ink}"/><path d="M{x + 28} 470 v-40 l20 30z" fill="{light}"/>' for x in (640, 760, 880)))
    if kind == "pillar":
        return g + '<path d="M760 470 L780 280 q22 -20 44 0 L840 470z"/><path d="M700 470 q30 -40 60 0z"/></g>'
    if kind == "sunsetbeach":
        return g + '<path d="M0 470 q600 -30 1200 -12 V470z" opacity=".7"/></g>'
    return g + '<path d="M0 470 q260 -100 520 -30 q300 -90 680 -20 V470z" opacity=".8"/></g>'


def _motif(kind: str, light: str, warm: str, rnd: int) -> str:
    if kind in ("lanterns", "lights"):
        line = '<path d="M60 120 q540 120 1080 0" stroke="#fff" stroke-opacity=".4" stroke-width="2" fill="none"/>'
        dots = "".join(
            (f'<ellipse cx="{x}" cy="{y + 22}" rx="16" ry="22" fill="{warm}"/><ellipse cx="{x}" cy="{y + 22}" rx="34" ry="40" fill="{warm}" opacity=".18"/>'
             if kind == "lanterns" else f'<circle cx="{x}" cy="{y}" r="7" fill="{warm}"/><circle cx="{x}" cy="{y}" r="20" fill="{warm}" opacity=".2"/>')
            for x, y in ((x, 120 + int(120 * (1 - ((x - 600) / 540) ** 2)) - 10) for x in range(120, 1100, 120 if kind == "lanterns" else 70)))
        return line + dots
    if kind == "food":
        steam = "".join(f'<path d="M{x} 520 q-14 -30 0 -60 q14 -30 0 -60" stroke="#fff" stroke-opacity=".55" stroke-width="5" fill="none"/>' for x in (230, 270, 310))
        return (f'<ellipse cx="270" cy="600" rx="170" ry="22" fill="#000" opacity=".25"/>'
                f'<path d="M120 540 h300 q-20 70 -150 70 q-130 0 -150 -70z" fill="{warm}"/><rect x="110" y="532" width="320" height="14" rx="7" fill="{light}"/>' + steam)
    if kind == "town":
        houses = "".join(
            f'<rect x="{x}" y="{560 - h}" width="70" height="{h}" fill="#0b2433"/><path d="M{x - 6} {560 - h} l41 -30 l41 30z" fill="#0b2433"/>'
            f'<rect x="{x + 24}" y="{580 - h}" width="18" height="18" fill="{warm}" opacity=".85"/>'
            for x, h in ((80, 70), (160, 90), (240, 60), (320, 80)))
        return houses
    if kind == "flowers":
        out = []
        for i in range(9):
            x = 80 + i * 120 + (rnd >> i) % 40
            y = 600 - (rnd >> (i + 3)) % 60
            out.append(f'<path d="M{x} 675 q-6 -40 0 -{675 - y}" stroke="#2f7a4f" stroke-width="4" fill="none"/>')
            out.append("".join(f'<circle cx="{x + dx}" cy="{y + dy}" r="11" fill="{warm}"/>' for dx, dy in ((0, -12), (12, 0), (0, 12), (-12, 0))))
            out.append(f'<circle cx="{x}" cy="{y}" r="7" fill="{light}"/>')
        return "".join(out)
    if kind == "shrine":
        return ('<g fill="#c8372d"><rect x="120" y="440" width="260" height="18" rx="4"/><rect x="140" y="470" width="220" height="12"/>'
                '<rect x="165" y="440" width="18" height="170"/><rect x="318" y="440" width="18" height="170"/></g>')
    # waves
    return "".join(f'<path d="M{x} 600 q40 -50 80 0 q-30 -10 -40 20" stroke="#fff" stroke-opacity=".7" stroke-width="5" fill="none"/>' for x in range(60, 1150, 160))


def art_svg(post: dict, cfg: dict) -> str:
    area = cfg["areas"].get(post.get("area"), cfg["areas"]["tohoku"])
    art = post.get("art") or {}
    scene = art.get("scene") or DEFAULT_SCENE.get(post.get("category"), "day")
    motif = art.get("motif") or DEFAULT_MOTIF.get(post.get("category"), "waves")
    sky1, sky2, sun, sea1, sea2 = PALETTES[scene]
    rnd = _seed(post.get("_id", "") + post.get("title", ""))
    ink = "#0c2a3a" if scene != "night" else "#020a12"
    light = "#e9f4f7"
    warm = "#ffb547" if scene in ("night", "sunset") else "#f45d43"
    sun_x = 180 + rnd % 840
    body = "".join([
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 675" width="1200" height="675" role="img" ',
        f'aria-label="{html.escape(area["name"])}の{html.escape(cfg["categories"].get(post.get("category"), ""))}のイメージイラスト">',
        f'<defs><linearGradient id="s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{sky1}"/><stop offset="1" stop-color="{sky2}"/></linearGradient>',
        f'<linearGradient id="w" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{sea1}"/><stop offset="1" stop-color="{sea2}"/></linearGradient></defs>',
        '<rect width="1200" height="675" fill="url(#s)"/>',
        (f'<g fill="#fff">' + "".join(f'<circle cx="{(rnd >> (i % 20)) % 1200 + i * 7 % 50}" cy="{(rnd >> ((i + 5) % 20)) % 260 + 10}" r="{1 + i % 2}" opacity=".7"/>' for i in range(40)) + "</g>"
         if scene == "night" else ""),
        f'<circle cx="{sun_x}" cy="{150 if scene != "sunset" else 330}" r="{46 if scene != "night" else 34}" fill="{sun if scene != "night" else "#f3f0d8"}" opacity=".95"/>',
        f'<circle cx="{sun_x}" cy="{150 if scene != "sunset" else 330}" r="110" fill="{sun}" opacity=".14"/>',
        '<rect y="440" width="1200" height="235" fill="url(#w)"/>',
        "".join(f'<path d="M{(rnd >> (i % 16)) % 1100} {470 + i * 22} h{60 + i * 9}" stroke="#fff" stroke-opacity=".28" stroke-width="3" stroke-linecap="round"/>' for i in range(8)),
        _landmark(area.get("art", "coast"), ink, light),
        '<path d="M0 560 q300 -30 600 -6 q300 22 600 -8 V675 H0z" fill="#e6d3a8" opacity=".9"/>',
        _motif(motif, light, warm, rnd),
        "</svg>",
    ])
    return body


# ---------------------------------------------------------------- 公開部（組版）

E = html.escape
SHELL_FILE = HERE / "shell.html"
LOCAL_ICON = ('<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path fill="currentColor" '
              'd="M3 1.5h10A1.5 1.5 0 0 1 14.5 3v10a1.5 1.5 0 0 1-1.5 1.5H3A1.5 1.5 0 0 1 1.5 13V3A1.5 1.5 0 0 1 3 1.5zm0 1.5v10h10V3zm1.5 1.5h7v1.5h-7zm0 3h7v1.5h-7zm0 3h4.5V12H4.5z"/></svg>')
MENU_LINK = f'<div class="ts-mm-row"><a class="ts-mm-link" href="/local-blog/">{LOCAL_ICON}地域ブログ</a></div>'
FOOTER_LINK = '<a href="/local-blog/">地域ブログ</a>'
GUIDE_ROW_RE = re.compile(r'<div class="ts-mm-row"><a class="ts-mm-link" href="/guides/">.*?</a></div>', re.S)
FOOTER_GUIDE_RE = re.compile(r'<a href="/guides/">サーフガイド</a>')
ASSET_VER_RE = re.compile(r'(?:\.\./|\./|/)*(styles\.css|ts-scroll-motion\.css|ts-scroll-motion\.js|ts-share\.js)\?v=([0-9a-f]{6,40})"')
RELATIVE_RE = re.compile(r'\b(href|src)="(?:\./|(?:\.\./)+)')
INDEX_RE = re.compile(r'\b(href)="(/[^"#?]*?)index\.html(?=["#?])')
UNSAFE_SHELL_RE = re.compile(r"<script|<iframe|<form|<object|<embed|<style|\son[a-z]+\s*=|javascript:", re.I)


def asset_version(*parts: bytes) -> str:
    return hashlib.sha256(b"".join(parts)).hexdigest()[:10]


def _absolute(segment: str) -> str:
    segment = RELATIVE_RE.sub(r'\1="/', segment)
    return INDEX_RE.sub(r'\1="\2', segment).replace(' aria-current="page"', "")


def extract_shell(page: str) -> dict | None:
    """The site's own header and footer, taken from one of its pages one level deep (live or the saved copy).

    Relative links become absolute so they work from /local-blog/ and /local-blog/<id>/.
    「地域ブログ」 is added after サーフポイントガイド in the menu and after サーフガイド in the footer,
    unless the site already carries it.
    """
    hdr = re.search(r"<header>.*?</header>", page, re.S)
    ftr = re.search(r"<footer>.*?</footer>", page, re.S)
    if not hdr or not ftr:
        return None
    header, footer = _absolute(hdr.group(0)), _absolute(ftr.group(0))
    if ('<details class="ts-menu">' not in header
            or ("東北サーファーTS" not in header and "東北サーファーKS" not in header)
            or 'href="/"' not in header
            or 'aria-label="フッターメニュー"' not in footer
            or UNSAFE_SHELL_RE.search(header + footer)):
        return None
    if 'href="/local-blog/"' not in header:
        m = GUIDE_ROW_RE.search(header)
        if not m:
            return None
        header = header[: m.end()] + MENU_LINK + header[m.end():]
    if 'href="/local-blog/"' not in footer:
        m = FOOTER_GUIDE_RE.search(footer)
        if not m:
            return None
        footer = footer[: m.end()] + FOOTER_LINK + footer[m.end():]
    versions = dict(ASSET_VER_RE.findall(page))
    if not versions.get("styles.css"):
        return None
    return {"header": header, "footer": footer, "extra": "",
            "css": versions["styles.css"], "motion_css": versions.get("ts-scroll-motion.css", ""),
            "motion_js": versions.get("ts-scroll-motion.js", ""),
            "share_js": versions.get("ts-share.js", "")}


def load_shell(path: str | Path | None = None, log=print) -> dict:
    if path:
        try:
            shell = extract_shell(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            shell = None
        if shell:
            shell["source"] = "live"
            return shell
        log("::warning::the live page could not be used for the header and footer; the saved copy is used")
    shell = extract_shell(SHELL_FILE.read_text(encoding="utf-8"))
    if not shell:
        raise ValueError("the saved header and footer copy is broken")
    shell["source"] = "saved"
    return shell


def _share() -> str:
    return ('<div class="tlb-share" data-tlb-share><button class="tlb-share-button" type="button" data-tlb-share-button>'
            '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            'stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/>'
            '<circle cx="18" cy="19" r="3"/><path d="m8.6 10.5 6.8-4M8.6 13.5l6.8 4"/></svg> このページを共有</button>'
            '<span data-tlb-share-status role="status" aria-live="polite"></span></div>')


def _page(cfg: dict, shell: dict, title: str, description: str, canonical: str, body: str, version: str,
          og_image: str = "", og_type: str = "website") -> str:
    og = (f'<meta property="og:type" content="{og_type}"><meta property="og:site_name" content="東北サーファーTS">'
          f'<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(description)}">'
          f'<meta property="og:url" content="{E(canonical)}"><meta property="og:locale" content="ja_JP">')
    og += (f'<meta property="og:image" content="{E(og_image)}"><meta name="twitter:card" content="summary_large_image">'
           if og_image else '<meta name="twitter:card" content="summary">')
    return ("<!doctype html>\n"
            '<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            '<meta name="theme-color" content="#061220"><meta name="robots" content="index,follow">'
            f'<meta name="description" content="{E(description)}"><link rel="canonical" href="{E(canonical)}">' + og +
            f"<title>{E(title)}</title>"
            f'<link rel="stylesheet" href="/styles.css?v={shell["css"]}">'
            + (f'<link rel="stylesheet" href="/ts-scroll-motion.css?v={shell["motion_css"]}">' if shell.get("motion_css") else "")
            + (f'<script defer src="/ts-scroll-motion.js?v={shell["motion_js"]}"></script>' if shell.get("motion_js") else "")
            + (f'<script defer src="/ts-share.js?v={shell["share_js"]}"></script>' if shell.get("share_js") else "")
            + '<link rel="manifest" href="/ts-app-manifest.json"><link rel="apple-touch-icon" sizes="180x180" href="/ts-app-180.png">'
            '<link rel="icon" type="image/svg+xml" sizes="any" href="/ts-favicon.svg">'
            + f'<link rel="stylesheet" href="/local-blog/local-blog.css?v={version}"><script src="/local-blog/local-blog.js?v={version}" defer></script>'
            '</head><body class="tlb-body">' + shell["header"] +
            '<main id="main" tabindex="-1">' + body + "</main>" + shell["footer"] + shell["extra"] + "</body></html>\n")


def _image_url(post: dict, images: dict[str, bytes]) -> str:
    pid = post["_id"]
    base = f"/local-blog/{pid}/"
    if pid in images:
        ver = hashlib.sha256(images[pid]).hexdigest()[:8]
        return f"{base}hero.webp?v={ver}"
    return base + "art.svg"


def _card(post: dict, cfg: dict, images: dict[str, bytes], heading: str = "h2") -> str:
    area = cfg["areas"][post["area"]]
    region_slug = cfg["regions"][area["region"]]
    return (f'<li class="tlb-item" data-region="{region_slug}"><a class="tlb-card" href="/local-blog/{post["_id"]}/">'
            f'<img src="{_image_url(post, images)}" alt="" width="1200" height="675" loading="lazy" decoding="async">'
            f'<span class="tlb-card-body"><span class="tlb-meta"><span class="tlb-tag">#{E(area["region"])}</span>'
            f'<span class="tlb-cat">{E(cfg["categories"][post["category"]])}</span><time datetime="{post["date"]}">{E(jp_date(post["date"]))}</time></span>'
            f'<{heading} class="tlb-card-title">{E(post["title"])}</{heading}><span class="tlb-desc">{E(post["description"])}</span></span></a></li>')


def index_json(posts: list[dict], cfg: dict, images: dict[str, bytes], version: str = "") -> bytes:
    items = []
    for p in posts:
        area = cfg["areas"][p["area"]]
        items.append({
            "id": p["_id"], "date": p["date"], "title": p["title"], "description": p["description"],
            "area": p["area"], "area_name": area["name"], "region": area["region"],
            "region_slug": cfg["regions"][area["region"]], "spots": area["spots"],
            "category": p["category"], "category_name": cfg["categories"][p["category"]],
            "url": f'/local-blog/{p["_id"]}/', "image": _image_url(p, images), "date_label": jp_date(p["date"]),
        })
    doc = {"schema": INDEX_SCHEMA, "version": version, "latest": items[0]["id"] if items else "", "posts": items}
    return (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")



# Keep this index-only style out of the shared asset version. The list uses
# Kanto's three-column desktop cards and left thumbnail (40%) on phones.
INDEX_CARD_STYLE = """<style id="tlb-index-card-style">
[data-tlb-list]{grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}
[data-tlb-list] .tlb-item{min-width:0}
[data-tlb-list] .tlb-card{position:relative;border-radius:12px}
[data-tlb-list] .tlb-card:hover,[data-tlb-list] .tlb-card:focus-visible{border-color:var(--teal-pale,#88b1b6)}
[data-tlb-list] .tlb-card-body{min-width:0;padding:12px 14px 16px;gap:6px}
[data-tlb-list] .tlb-meta{gap:4px 8px;font-size:11px;line-height:1.6}
[data-tlb-list] .tlb-meta time{order:-1}
[data-tlb-list] .tlb-tag,[data-tlb-list] .tlb-cat{border:1px solid rgba(136,177,182,.35);border-radius:99px;padding:0 8px}
[data-tlb-list] .tlb-card-title{font-size:16px;line-height:1.5;font-weight:700;overflow-wrap:anywhere}
[data-tlb-list] .tlb-desc{font-size:12px;line-height:1.7;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}
@media(max-width:720px){
  [data-tlb-list]{grid-template-columns:minmax(0,1fr);gap:10px}
  [data-tlb-list] .tlb-card{display:grid;grid-template-columns:40% minmax(0,1fr);min-height:96px}
  [data-tlb-list] .tlb-card img{position:absolute;inset:0 auto 0 0;width:40%;height:100%;aspect-ratio:auto;object-fit:cover}
  [data-tlb-list] .tlb-card-body{grid-column:2;padding:8px 10px;gap:4px}
  [data-tlb-list] .tlb-card-title{font-size:14px;margin:4px 0 0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
  [data-tlb-list] .tlb-desc{display:none}
}
</style>"""


def render_index(posts: list[dict], cfg: dict, images: dict[str, bytes], version: str, shell: dict) -> str:
    used = {cfg["areas"][p["area"]]["region"] for p in posts}
    regions = [r for r in cfg["regions"] if r != "東北全域"] + (["東北全域"] if "東北全域" in used else [])
    buttons = '<a class="tlb-filter" href="/local-blog/" data-region="" aria-pressed="true">すべて</a>' + "".join(
        f'<a class="tlb-filter" href="/local-blog/?region={cfg["regions"][r]}" data-region="{cfg["regions"][r]}" aria-pressed="false">#{E(r)}</a>'
        for r in regions)
    cards = "".join(_card(p, cfg, images) for p in posts)
    empty = '' if posts else '<p class="tlb-empty">最初の記事を準備しています。</p>'
    ids = ",".join(p["_id"] for p in posts)
    body = ('<div class="tlb">'
            '<nav class="tlb-crumbs" aria-label="現在地"><a href="/">東北サーファーTS</a> › <span>地域ブログ</span></nav>'
            '<section class="tlb-hero"><p class="tlb-kicker">TOHOKU SURFER TS · LOCAL</p><h1>東北の地域ブログ</h1>'
            '<p>東北6県・15地点のまわりの、イベント・グルメ・街の話題・季節の見どころを毎日1本お届けします。波情報ではなく、海上がりに寄れる地域の話題です。地域は「三陸・南部」「宮城」「福島・いわき」「日本海」の4つで絞り込めます。</p></section>'
            '<nav class="tlb-filters" aria-label="地域で絞り込む">' + buttons + "</nav>"
            '<p class="tlb-status" data-tlb-status role="status" aria-live="polite"></p>'
            f'<ul class="tlb-list" data-tlb-list data-ids="{E(ids)}">' + cards + "</ul>" + empty +
            '<p class="tlb-note">記事は公式サイト・自治体・観光協会のページで確かめた内容です。日時や料金は変わることがあるので、お出かけ前に各記事の出典で最新情報を確認してください。</p>'
            + _share() + "</div>")
    page = _page(cfg, shell, "東北の地域ブログ｜イベント・グルメ・季節の話題｜東北サーファーTS",
                 "三沢・仙台新港・四倉・湯野浜など東北15地点のまわりの地域の話題。イベント、グルメ、街のニュース、季節の見どころを毎日1本。",
                 cfg["site"] + "/local-blog/", body, version)

    # Inject only on this list page; generated articles and shared assets remain byte-identical.
    return page.replace("</head>", INDEX_CARD_STYLE + "</head>", 1)


def _render_map(post: dict, maps_key: str) -> str:
    place = post.get("place")
    if not place:
        return ""
    q = urllib.parse.quote(place["query"], safe="")
    zoom = int(place.get("zoom", 18))
    dir_url = f"https://www.google.com/maps/dir/?api=1&destination={q}"
    if maps_key and MAPS_KEY_RE.match(maps_key):
        embed_url = (
            "https://www.google.com/maps/embed/v1/place"
            f"?key={urllib.parse.quote(maps_key, safe='')}"
            f"&q={q}&maptype=satellite&zoom={zoom}&language=ja&region=JP"
        )
        iframe = (
            f'<iframe src="{E(embed_url)}" width="100%" height="320" style="border:0" allowfullscreen '
            f'loading="lazy" referrerpolicy="strict-origin-when-cross-origin" '
            f'title="{E(place["name"])}の航空写真マップ"></iframe>'
        )
    else:
        iframe = ""
    btn = (
        f'<a class="tlb-map-go" href="{E(dir_url)}" target="_blank" '
        f'rel="nofollow noopener noreferrer">🚗 {E(place["name"])}へ行く</a>'
    )
    return f'<div class="tlb-map">{iframe}{btn}</div>'


def _writer() -> str:
    return ('<aside class="tlb-writer" aria-labelledby="tlb-writer-name">'
            '<a class="tlb-writer-avatar" href="/profile/" aria-label="佐藤雪乃のプロフィール">'
            '<img src="/local-blog/writer-yukino.webp" width="240" height="240" alt="佐藤雪乃のプロフィール画像" loading="lazy" decoding="async"></a>'
            '<div class="tlb-writer-copy">'
            '<p class="tlb-writer-label">この記事のライター</p>'
            '<h2 id="tlb-writer-name"><a href="/profile/">佐藤 雪乃</a><span lang="en">YUKINO SATO</span></h2>'
            '<p class="tlb-writer-role">東北サーファーTS 専属モデル・ライター</p>'
            '<p class="tlb-writer-bio">宮城県仙台市出身、仙台新港をホームポイントにするサーフィン歴10年のローカルライター。愛車のフォレスターで東北の海を巡り、温泉・カフェ・ご当地グルメをサーファー目線でお届けします。</p>'
            '<a class="tlb-writer-more" href="/profile/">プロフィールを見る →</a>'
            '</div></aside>')


def render_post(post: dict, posts: list[dict], cfg: dict, images: dict[str, bytes], version: str, shell: dict,
                maps_key: str = "") -> str:
    area = cfg["areas"][post["area"]]
    region_slug = cfg["regions"][area["region"]]
    facts = ""
    if post.get("facts"):
        facts = '<dl class="tlb-facts">' + "".join(f'<div><dt>{E(f["label"])}</dt><dd>{E(f["value"])}</dd></div>' for f in post["facts"]) + "</dl>"
    map_html = _render_map(post, maps_key)
    lead = "".join(f"<p>{E(x)}</p>" for x in post["lead"].split("\n") if x.strip())
    sections = "".join(f'<section><h2>{E(s["heading"])}</h2>' + "".join(f"<p>{E(p)}</p>" for p in s["paragraphs"]) + "</section>" for s in post["sections"])
    sources = "".join(
        f'<li><a href="{E(s["url"])}" rel="nofollow noopener noreferrer" target="_blank">{E(s["title"])}</a>'
        f'<span>（{E(s["publisher"])}、{E(jp_date(s["checked"]).split("（")[0])}確認）</span></li>' for s in post["sources"])
    spot_links = "".join(f'<a href="/spots/{s}/">{E(SPOT_NAMES[s])}の地点情報</a><a href="/guides/{s}/">{E(SPOT_NAMES[s])}のサーフガイド</a>' for s in area["spots"])
    others = [p for p in posts if p["_id"] != post["_id"]]
    others.sort(key=lambda p: (cfg["areas"][p["area"]]["region"] != area["region"], p["area"] != post["area"], [-ord(c) for c in p["_id"]]))
    related = "".join(_card(p, cfg, images, "h3") for p in others[:4])
    related_html = ('<section class="tlb-related" aria-labelledby="tlb-related-title"><h2 id="tlb-related-title">関連記事</h2>'
                    f'<p class="tlb-block-lead"><a href="/local-blog/?region={region_slug}">#{E(area["region"])}</a> の話題を中心に並べています。</p>'
                    f'<ul class="tlb-list">{related}</ul></section>') if related else ""
    img = _image_url(post, images)
    body = ('<div class="tlb tlb-article-main">'
            f'<nav class="tlb-crumbs" aria-label="現在地"><a href="/">東北サーファーTS</a> › <a href="/local-blog/">地域ブログ</a> › <span>{E(area["name"])}</span></nav>'
            '<article class="tlb-article">'
            f'<figure class="tlb-figure"><img src="{img}" alt="{E(area["name"])}の話題のイメージ" width="1200" height="675"></figure>'
            f'<p class="tlb-meta"><a class="tlb-tag" href="/local-blog/?region={region_slug}">#{E(area["region"])}</a>'
            f'<span class="tlb-cat">{E(cfg["categories"][post["category"]])}</span><time datetime="{post["date"]}">{E(jp_date(post["date"]))}</time></p>'
            f'<h1>{E(post["title"])}</h1><div class="tlb-lead">{lead}</div>{facts}{map_html}{sections}'
            '<aside class="tlb-note">日時・料金・駐車場などは変わることがあります。お出かけ前に下の出典（公式情報）で最新の案内を確認してください。</aside>'
            f'<section class="tlb-sources"><h2>出典</h2><ol>{sources}</ol></section>'
            + (f'<nav class="tlb-spot-links" aria-label="この地域のポイント">{spot_links}</nav>' if spot_links else "") +
            "</article>" + _writer() + _share() +
            '<p class="tlb-back"><a href="/local-blog/">地域ブログの一覧へ →</a></p>' + related_html + "</div>")
    og_image = cfg["site"] + img if img.split("?", 1)[0].endswith(".webp") else ""
    return _page(cfg, shell, f'{post["title"]}｜東北の地域ブログ｜東北サーファーTS', post["description"],
                 f'{cfg["site"]}/local-blog/{post["_id"]}/', body, version, og_image, "article")


def sitemap_xml(ordered: list[dict], cfg: dict) -> bytes:
    """The local blog's own sitemap: the list page and every post that is shown (newest first)."""
    urls = [cfg["site"] + "/local-blog/"] + [f'{cfg["site"]}/local-blog/{p["_id"]}/' for p in ordered]
    body = "".join(f"  <url><loc>{E(u)}</loc></url>\n" for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + body + "</urlset>\n").encode("utf-8")


def build(posts: dict[str, dict], cfg: dict, images: dict[str, bytes], now: dt.datetime | None = None, log=print,
          shell: dict | None = None, maps_key: str | None = None) -> dict[str, bytes]:
    """All files under local-blog/ (paths relative to the site root)."""
    now = now or now_jst()
    shell = shell or load_shell(None, log)
    key = os.environ.get("KS_GUIDE_MAPS_BROWSER_KEY", "").strip() if maps_key is None else maps_key.strip()
    css = (HERE / "local-blog.css").read_bytes()
    js = (HERE / "local-blog.js").read_bytes()
    version = asset_version(css, js)
    good = valid_posts(posts, cfg, log)
    shown = [p for p in good.values() if is_visible(p, cfg, now)] if cfg.get("enabled", True) else []
    shown.sort(key=lambda p: p["_id"], reverse=True)
    # One post a day: if two share a date, keep the first by id order and warn.
    seen_dates, ordered = set(), []
    for p in shown:
        if p["date"] in seen_dates:
            log(f"::warning::second post on the same day skipped: {p['_id']}")
            continue
        seen_dates.add(p["date"])
        ordered.append(p)
    img = {k: v for k, v in images.items() if k in {p["_id"] for p in ordered}}
    files: dict[str, bytes] = {
        "local-blog/local-blog.css": css,
        "local-blog/local-blog.js": js,
        "local-blog/writer-yukino.webp": (HERE / "writer-yukino.webp").read_bytes(),
        "local-blog/posts.json": index_json(ordered, cfg, img, version),
        "local-blog/cards.js": (HERE / "cards.js").read_bytes(),
        "local-blog/index.html": render_index(ordered, cfg, img, version, shell).encode("utf-8"),
        "local-blog/sitemap.xml": sitemap_xml(ordered, cfg),
    }
    for p in ordered:
        files[f'local-blog/{p["_id"]}/index.html'] = render_post(p, ordered, cfg, img, version, shell, key).encode("utf-8")
        files[f'local-blog/{p["_id"]}/art.svg'] = art_svg(p, cfg).encode("utf-8")
        if p["_id"] in img:
            files[f'local-blog/{p["_id"]}/hero.webp'] = img[p["_id"]]
    return files


def load_images(dirs: list[str | Path]) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for directory in dirs:
        base = Path(directory)
        if not base.is_dir():
            continue
        for file in sorted(base.glob("*.webp")):
            if file.is_symlink() or not ID_RE.match(file.stem):
                continue
            raw = file.read_bytes()
            if 1000 < len(raw) <= 450_000 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
                out[file.stem] = raw
    return out




# ---------------------------------------------------------------- CLI


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["plan", "validate", "build"])
    ap.add_argument("outdir", nargs="?")
    ap.add_argument("--dir", action="append", default=[])
    ap.add_argument("--images", action="append", default=[])
    ap.add_argument("--new", action="append", default=[])
    ap.add_argument("--batch", action="store_true", help="the new posts are a week batch dated ahead (up to 7)")
    ap.add_argument("--shell", help="an HTML page of the live site to take the header and footer from")
    ap.add_argument("--today")
    args = ap.parse_args(argv)
    cfg = load_config()
    posts, problems = load_posts(args.dir)
    if args.command == "plan":
        today = parse_date(args.today) if args.today else now_jst().date()
        print(json.dumps(plan(posts, cfg, today), ensure_ascii=False, indent=2))
        return 0
    if args.command == "validate":
        bad = list(problems)
        for pid, post in sorted(posts.items()):
            bad += [f"{pid}: {e}" for e in validate_post(post, cfg)]
        if len(args.new) > 1 and not args.batch:
            bad.append("more than one --new needs --batch")
        if args.batch and len(args.new) > 7:
            bad.append("a batch holds at most 7 posts")
        new_ids = [Path(n).stem for n in args.new]
        if len(set(new_ids)) != len(new_ids):
            bad.append("the same new file was named twice")
        for new_id in new_ids:
            if new_id not in posts:
                bad.append(f"{new_id}: the new file was not found in the given folders")
            else:
                bad += [f"{new_id}: {e}" for e in validate_new(posts[new_id], posts, cfg, batch=args.batch)]
        if bad:
            print("LOCAL_BLOG_NG")
            print("\n".join(bad))
            return 1
        print(f"LOCAL_BLOG_OK {len(posts)} posts")
        return 0
    if not args.outdir:
        ap.error("build needs OUTDIR")
    for p in problems:
        print("::warning::" + p)
    shell = load_shell(args.shell)
    files = build(posts, cfg, load_images(args.images), shell=shell)
    out = Path(args.outdir)
    for rel, data in files.items():
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    print(f"BUILT {len(files)} files, {sum(1 for k in files if k.endswith('/index.html')) - 1} posts, header and footer from the {shell['source']} page")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
