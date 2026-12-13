#!/usr/bin/env python3
"""PHOTO REEL static site checks (no browser, no network unless --external).

Checks every *.html under the site root:
  - required head tags (lang, viewport, title, description; canonical + OGP unless noindex)
  - internal links / src / poster / srcset point to files that exist
  - <img> has alt and width/height (prevents layout shift)
  - <video>: poster, preload none|metadata, autoplay needs muted + playsinline
And every media file under the site root:
  - video <= 4 MB, mp4 (H.264) or webm only, samples are vertical 9:16 and <= 60 s
  - image <= 1 MB (warning above 500 KB)

Usage: python3 check_static.py SITE_DIR [--external] [--report FILE]
Exit code 1 when any error is found.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urlsplit, unquote

VIDEO_MAX = 4 * 1024 * 1024
IMAGE_MAX = 1024 * 1024
IMAGE_WARN = 500 * 1024
VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v", ".avi"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif", ".svg"}
LINK_ATTRS = {"href", "src", "poster", "data-src"}


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []  # (tag, attrs dict, line)
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, {k: (v if v is not None else "") for k, v in attrs}, self.getpos()[0]))
        if tag == "title":
            self._in_title = True

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def is_internal(url):
    if not url or url.startswith(("#", "mailto:", "tel:", "data:", "javascript:", "sms:")):
        return False
    parts = urlsplit(url)
    return not parts.scheme and not parts.netloc


def resolve(site, page_path, url):
    path = unquote(urlsplit(url).path)
    if not path:
        return None
    if path.startswith("/"):
        target = os.path.join(site, path.lstrip("/"))
    else:
        target = os.path.join(os.path.dirname(page_path), path)
    target = os.path.normpath(target)
    if os.path.isdir(target) or path.endswith("/"):
        target = os.path.join(target, "index.html")
    return target


def ffprobe(path):
    if not shutil.which("ffprobe"):
        return None
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=codec_name,width,height:format=duration", "-of", "json", path],
            capture_output=True, text=True, timeout=60, check=True).stdout
        data = json.loads(out)
        s = (data.get("streams") or [{}])[0]
        return {"codec": s.get("codec_name"), "width": s.get("width"), "height": s.get("height"),
                "duration": float(data.get("format", {}).get("duration") or 0)}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def check_external(url, cache):
    if url in cache:
        return cache[url]
    result = None
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=method, headers={"User-Agent": "photo-reel-link-check"})
            with urllib.request.urlopen(req, timeout=15) as r:
                result = ("ok", r.status)
                break
        except urllib.error.HTTPError as e:
            result = ("http", e.code)
            if e.code not in (403, 405, 501):
                break
        except Exception as e:  # noqa: BLE001
            result = ("net", str(e))
    cache[url] = result
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("site")
    ap.add_argument("--external", action="store_true", help="also check external links (CI)")
    ap.add_argument("--report", help="write JSON report here")
    args = ap.parse_args()
    site = os.path.abspath(args.site)
    errors, warnings, info = [], [], []

    def err(where, msg):
        errors.append(f"{where}: {msg}")

    def warn(where, msg):
        warnings.append(f"{where}: {msg}")

    html_files, media_files = [], []
    for root, dirs, files in os.walk(site):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            p = os.path.join(root, f)
            ext = os.path.splitext(f)[1].lower()
            if ext == ".html":
                html_files.append(p)
            elif ext in VIDEO_EXT or ext in IMAGE_EXT:
                media_files.append(p)

    if not os.path.isfile(os.path.join(site, "index.html")):
        err("site", "index.html がありません")

    ext_cache = {}
    for page_path in sorted(html_files):
        rel = os.path.relpath(page_path, site)
        with open(page_path, encoding="utf-8") as fh:
            src = fh.read()
        page = Page()
        page.feed(src)
        tags = page.tags
        by = lambda name: [a for t, a, _ in tags if t == name]  # noqa: E731
        metas = by("meta")
        meta_name = {m.get("name", "").lower(): m.get("content", "") for m in metas if m.get("name")}
        meta_prop = {m.get("property", "").lower(): m.get("content", "") for m in metas if m.get("property")}
        noindex = "noindex" in meta_name.get("robots", "").lower()

        html_tag = by("html")
        if not html_tag or html_tag[0].get("lang") != "ja":
            err(rel, '<html lang="ja"> がありません')
        if "width=device-width" not in meta_name.get("viewport", ""):
            err(rel, "meta viewport (width=device-width) がありません")
        if not page.title.strip():
            err(rel, "<title> が空です")
        if not meta_name.get("description", "").strip():
            err(rel, "meta description がありません")
        if not noindex:
            if not any(l.get("rel", "").lower() == "canonical" and l.get("href") for l in by("link")):
                err(rel, "canonical がありません")
            for prop in ("og:title", "og:description", "og:image", "og:url", "og:type"):
                if not meta_prop.get(prop):
                    err(rel, f"{prop} がありません")

        for tag, attrs, line in tags:
            where = f"{rel}:{line}"
            urls = [attrs[a] for a in LINK_ATTRS if attrs.get(a)]
            if attrs.get("srcset"):
                urls += [c.strip().split()[0] for c in attrs["srcset"].split(",") if c.strip()]
            for u in urls:
                if is_internal(u):
                    target = resolve(site, page_path, u)
                    if target and not os.path.exists(target):
                        err(where, f"リンク切れ: {u}")
                    elif target and not target.startswith(site):
                        err(where, f"サイトの外を指しています: {u}")
                elif args.external and u.startswith(("http://", "https://")) and tag in ("a", "img", "source", "video"):
                    res = check_external(u, ext_cache)
                    if res and res[0] == "http" and res[1] in (404, 410):
                        err(where, f"外部リンク切れ ({res[1]}): {u}")
                    elif res and res[0] != "ok":
                        warn(where, f"外部リンクを確認できず ({res[1]}): {u}")
            if tag == "img":
                if "alt" not in attrs:
                    err(where, f"img に alt がありません: {attrs.get('src')}")
                if not (attrs.get("width") and attrs.get("height")):
                    warn(where, f"img に width/height がありません（レイアウトずれの原因）: {attrs.get('src')}")
            if tag == "video":
                if not attrs.get("poster"):
                    err(where, "video に poster がありません")
                if attrs.get("preload", "auto") not in ("none", "metadata"):
                    err(where, 'video は preload="none" か "metadata" にしてください')
                if "autoplay" in attrs and not ("muted" in attrs and "playsinline" in attrs):
                    err(where, "自動再生の video には muted と playsinline が必要です")
            if tag == "a" and attrs.get("target") == "_blank" and "noopener" not in attrs.get("rel", ""):
                warn(where, 'target="_blank" には rel="noopener" を付けてください')

    for p in sorted(media_files):
        rel = os.path.relpath(p, site)
        size = os.path.getsize(p)
        ext = os.path.splitext(p)[1].lower()
        if ext in VIDEO_EXT:
            if ext not in (".mp4", ".webm"):
                err(rel, f"動画は mp4 か webm にしてください ({ext})")
            if size > VIDEO_MAX:
                err(rel, f"動画が {size / 1048576:.1f}MB あります（上限 4MB）")
            probe = ffprobe(p)
            if probe and "error" not in probe:
                info.append(f"{rel}: {probe['codec']} {probe['width']}x{probe['height']} {probe['duration']:.1f}s {size / 1048576:.2f}MB")
                if ext == ".mp4" and probe["codec"] != "h264":
                    err(rel, f"mp4 は H.264 にしてください（いまは {probe['codec']}、iPhoneで再生できない恐れ）")
                if rel.startswith(os.path.join("media", "samples")):
                    w, h = probe["width"] or 0, probe["height"] or 0
                    if not (h and abs(w / h - 9 / 16) < 0.02):
                        err(rel, f"サンプル動画は縦 9:16 にしてください（いまは {w}x{h}）")
                    if probe["duration"] > 60:
                        err(rel, f"サンプル動画が {probe['duration']:.0f} 秒あります（上限 60 秒）")
            elif probe:
                err(rel, f"動画を読めません: {probe['error']}")
        else:
            if size > IMAGE_MAX:
                err(rel, f"画像が {size / 1024:.0f}KB あります（上限 1MB）")
            elif size > IMAGE_WARN:
                warn(rel, f"画像が {size / 1024:.0f}KB あります（500KB 以下推奨）")

    for line in info:
        print("INFO ", line)
    for line in warnings:
        print("WARN ", line)
    for line in errors:
        print("ERROR", line)
    print(f"static check: {len(html_files)} pages, {len(media_files)} media, {len(errors)} errors, {len(warnings)} warnings")
    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump({"errors": errors, "warnings": warnings, "info": info}, fh, ensure_ascii=False, indent=2)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
