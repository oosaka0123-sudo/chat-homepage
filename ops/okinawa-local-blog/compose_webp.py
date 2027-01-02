#!/usr/bin/env python3
"""Compose a clean Japanese short title and optional region/category badge onto a 1200x675 WebP hero image."""
from __future__ import annotations

import argparse
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

WIDTH = 1200
HEIGHT = 675
MAX_BYTES = 450_000
MIN_BYTES = 1_000

BADGE_FONT_PATH = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
TITLE_FONT_PATH = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"

NAVY = (11, 29, 42)
SHADOW_INK = (5, 17, 31, 230)
CREAM = (250, 246, 238, 255)
CREAM_SOFT = (242, 234, 217, 255)
CORAL = (240, 124, 100, 255)
OUTLINE = (242, 234, 217, 150)


def make_scrim(position: str) -> Image.Image:
    """Create a smooth dark-navy vertical+horizontal gradient overlay for any of the 4 corners."""
    alpha_img = Image.new("L", (WIDTH, HEIGHT), 0)
    px = alpha_img.load()
    is_top = position.startswith("top-")
    is_right = position.endswith("-right")
    if is_top:
        max_y = 270
        for y in range(max_y):
            v = ((1.0 - y / max_y) ** 1.6) * 185.0
            for x in range(WIDTH):
                h = (0.55 + 0.45 * (x / WIDTH)) if is_right else (1.0 - 0.45 * (x / WIDTH))
                px[x, y] = int(v * h)
    else:
        start_y = 415
        span = HEIGHT - start_y
        for y in range(start_y, HEIGHT):
            v = (((y - start_y) / span) ** 1.6) * 200.0
            for x in range(WIDTH):
                h = (0.55 + 0.45 * (x / WIDTH)) if is_right else (1.0 - 0.45 * (x / WIDTH))
                px[x, y] = int(v * h)
    scrim = Image.new("RGBA", (WIDTH, HEIGHT), (*NAVY, 0))
    scrim.putalpha(alpha_img)
    return scrim


def fit_title_font(draw: ImageDraw.ImageDraw, lines: list[str], max_width: int = 1040) -> tuple[ImageFont.FreeTypeFont, int]:
    """Pick the largest Noto Serif CJK JP Bold size in [38..58] so every line fits."""
    for size in range(58, 37, -2):
        font = ImageFont.truetype(TITLE_FONT_PATH, size, index=0)
        widest = max(
            draw.textbbox((0, 0), line, font=font, stroke_width=2)[2]
            - draw.textbbox((0, 0), line, font=font, stroke_width=2)[0]
            for line in lines
        )
        if widest <= max_width:
            return font, size
    font = ImageFont.truetype(TITLE_FONT_PATH, 38, index=0)
    return font, 38


def measure_badge(draw: ImageDraw.ImageDraw, badge: str, font: ImageFont.FreeTypeFont) -> tuple[list[tuple[str, tuple[int, int, int, int]]], int, int, int]:
    parts = badge.split(None, 1)
    if len(parts) == 2 and parts[0].startswith("#"):
        segments = [(parts[0], CORAL), ("  " + parts[1].strip(), CREAM_SOFT)]
    else:
        segments = [(badge, CREAM_SOFT)]
    total_w = 0
    min_y, max_y = 0, 0
    first = True
    for text, _color in segments:
        adv = draw.textlength(text, font=font)
        total_w += adv
        bb = draw.textbbox((0, 0), text, font=font)
        if first:
            min_y, max_y = bb[1], bb[3]
            first = False
        else:
            min_y = min(min_y, bb[1])
            max_y = max(max_y, bb[3])
    return segments, int(round(total_w)), min_y, max_y


def compose(src: Path, dst: Path, title: str, badge: str = "", position: str = "top-left", preview_png: Path | None = None) -> tuple[int, int]:
    lines = [ln.strip() for ln in title.replace("\\n", "\n").splitlines() if ln.strip()]
    if not lines:
        raise ValueError("title must not be empty")

    is_top = position.startswith("top-")
    is_right = position.endswith("-right")

    with Image.open(src) as im:
        base = im.convert("RGB").resize((WIDTH, HEIGHT), Image.LANCZOS).convert("RGBA")

    # Dark-navy gradient scrim for legibility.
    base = Image.alpha_composite(base, make_scrim(position))

    measure_draw = ImageDraw.Draw(base)
    badge_font = ImageFont.truetype(BADGE_FONT_PATH, 24, index=0)
    title_font, title_size = fit_title_font(measure_draw, lines, max_width=1040)
    line_gap = int(round(title_size * 0.24))

    # Measure title line metrics using actual rendered glyph bboxes.
    line_metrics = []
    for line in lines:
        bb = measure_draw.textbbox((0, 0), line, font=title_font, stroke_width=2)
        line_metrics.append((line, bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1]))
    total_title_h = sum(m[4] for m in line_metrics) + line_gap * (len(line_metrics) - 1)

    pad_x, pad_y = 20, 10
    badge_h = 0
    badge_info = None
    if badge.strip():
        segments, bw, b_top, b_bot = measure_badge(measure_draw, badge.strip(), badge_font)
        bh = (b_bot - b_top) + pad_y * 2
        badge_h = bh
        badge_info = (segments, bw, b_top, b_bot, bh)

    left_x = 48
    right_x = WIDTH - 48

    if is_top:
        cur_y = 42
        badge_y = cur_y
        if badge_info is not None:
            cur_y += badge_h + 16
        title_top_y = cur_y
    else:
        bottom_margin = 44
        title_top_y = HEIGHT - bottom_margin - total_title_h
        badge_y = title_top_y - 14 - badge_h

    # Optional badge pill.
    if badge_info is not None:
        segments, bw, b_top, _b_bot, bh = badge_info
        pill_w = bw + pad_x * 2
        pill_left = (right_x - pill_w) if is_right else left_x
        pill_right = pill_left + pill_w
        pill_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        pd = ImageDraw.Draw(pill_layer)
        pd.rounded_rectangle(
            [pill_left, badge_y, pill_right, badge_y + bh],
            radius=20,
            fill=(*NAVY, 210),
            outline=OUTLINE,
            width=2,
        )
        tx = pill_left + pad_x
        ty = badge_y + pad_y - b_top
        for seg_text, seg_color in segments:
            pd.text((tx, ty), seg_text, font=badge_font, fill=seg_color)
            tx += pd.textlength(seg_text, font=badge_font)
        base = Image.alpha_composite(base, pill_layer)

    # Blurred drop shadow layer for title text.
    shadow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow_layer)
    y_cursor = title_top_y
    positions = []
    for line, x_off, top_off, line_w, lh in line_metrics:
        draw_x = ((right_x - 20) - line_w - x_off) if is_right else (left_x + 20)
        draw_y = y_cursor - top_off
        positions.append((line, draw_x, draw_y))
        sd.text((draw_x, draw_y + 4), line, font=title_font, fill=SHADOW_INK, stroke_width=2, stroke_fill=SHADOW_INK)
        y_cursor += lh + line_gap
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=7))
    base = Image.alpha_composite(base, shadow_layer)

    # Coral vertical accent bar and crisp title foreground.
    fg_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fg_layer)
    bar_pad = 3
    bar_left = (right_x - 6) if is_right else left_x
    fd.rounded_rectangle(
        [bar_left, title_top_y + bar_pad, bar_left + 6, title_top_y + total_title_h - bar_pad],
        radius=3,
        fill=CORAL,
    )
    for line, draw_x, draw_y in positions:
        fd.text((draw_x, draw_y), line, font=title_font, fill=CREAM, stroke_width=2, stroke_fill=(*NAVY, 220))
    base = Image.alpha_composite(base, fg_layer)

    final_rgb = base.convert("RGB")
    if preview_png is not None:
        preview_png.parent.mkdir(parents=True, exist_ok=True)
        final_rgb.save(preview_png, "PNG")

    dst.parent.mkdir(parents=True, exist_ok=True)
    saved_q = 0
    saved_len = 0
    for q in (82, 76, 70, 62, 54):
        buf = io.BytesIO()
        final_rgb.save(buf, "WEBP", quality=q, method=6)
        out = buf.getvalue()
        if MIN_BYTES < len(out) <= MAX_BYTES:
            dst.write_bytes(out)
            saved_q = q
            saved_len = len(out)
            break
    else:
        raise SystemExit(f"WebP exceeded {MAX_BYTES} bytes even at quality=54")

    raw = dst.read_bytes()
    assert MIN_BYTES < len(raw) <= MAX_BYTES and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP", "invalid WebP header/size"
    with Image.open(dst) as check:
        assert check.format == "WEBP" and check.size == (WIDTH, HEIGHT), f"unexpected output {check.format} {check.size}"
    print(f"VERIFIED: WEBP ({WIDTH}, {HEIGHT}) {saved_len} bytes quality={saved_q} -> {dst}")
    return saved_len, saved_q


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--title", required=True)
    ap.add_argument("--badge", default="")
    ap.add_argument("--position", choices=("top-left", "top-right", "bottom-left", "bottom-right"), default="top-left")
    ap.add_argument("--preview-png", type=Path, default=None)
    args = ap.parse_args()
    compose(args.input, args.output, args.title, args.badge, args.position, args.preview_png)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
