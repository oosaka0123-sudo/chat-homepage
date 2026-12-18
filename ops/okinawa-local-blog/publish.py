"""6. 本番配信部: 沖縄サーファーOSの地域ブログをロリポップ（https://okinawa.rss7.net/）へ同期する。

  python3 -E publish.py plan BUILD_DIR      読むだけ（HTTPSのみ、秘密情報なし）。PRの検査で使う
  python3 -E publish.py publish BUILD_DIR   本番へ書く（FTPS、CONFIRM_OKINAWA=okinawa.rss7.net が必要）
  python3 -E publish.py publish BUILD_DIR --no-pages   local-blog/ だけ書く（既存ページには触れない）

書くのは次だけ:
  - local-blog/ 以下（一覧・記事・posts.json・sitemap.xml・CSS・JS・SVG・WebP）。ページは検索に出す（index,follow）
  - 既存ページ29枚（ホーム・サイト情報5枚・地点12枚・ガイド12枚）への追記: メニューとフッターの「ブログ」の
    すぐ後ろに「地域ブログ」、地点・ガイドページのフッター手前にカード欄。予報ブログ（/blog/）には触れない。
    追記は目印つきで、外すと元のページと1バイトも違わないことを確かめる。
削除はしない。書く前に元のファイルをバックアップし、途中で失敗したら、こちらが書いたままのページだけを元に戻す
（波の配信が先に書き直したページは、新しい方を残す）。
波の配信（Deploy Okinawa only / Okinawa cloud schedule）が動いている間は既存ページに書かない（最大10分待ち、
それでも動いていれば local-blog/ だけ書く）。波の配信はページを上書きするので、終わったあとにこのワークフローが追記し直す。
ページが読むサイト内のファイル（CSS・JS・画像・リンク先）が本番にも今回の書き込みにも無ければ、何も書かずに止まる。
"""
from __future__ import annotations

import argparse
import ftplib
import io
import os
import re
import ssl
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import localblog  # noqa: E402

HOME = "https://okinawa.rss7.net/"
HOST = "ftp.lolipop.jp"
ROOT = "/okinawa"
SPOTS = [s for s, _ in localblog.SPOTS]
SITE_PAGES = ["index.html", "about/index.html", "contact/index.html", "privacy/index.html", "writer/index.html"]
SPOT_PAGES = [f"spots/{s}/index.html" for s in SPOTS]
GUIDE_PAGES = [f"guides/{s}/index.html" for s in SPOTS]
TARGETS = SITE_PAGES + SPOT_PAGES + GUIDE_PAGES
CARD_PAGES = {p: p.split("/")[1] for p in SPOT_PAGES + GUIDE_PAGES}
MENU_LINK = localblog.MENU_LINK
LEGAL_LINK = localblog.LEGAL_LINK
BLOCK_RE = localblog.CARDS_RE
FOOTERS = ('<footer class="site-footer">', "<footer>")
INDEXED = 'content="index,follow"'
UA = "OkinawaLocalBlogSync/1.0"
BUSY_WORKFLOWS = ("okinawa-only-publish.yml", "okinawa-cloud-schedule.yml")


class Stop(Exception):
    pass


def check(cond, msg):
    if not cond:
        raise Stop(msg)


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- HTTPS


def route(path: str) -> str:
    return path[: -len("index.html")] if path.endswith("index.html") else path


def public(path: str, allow_missing: bool = False):
    url = HOME + route(path)
    req = Request(url + ("&" if "?" in url else "?") + "olb=" + str(time.time_ns()),
                  headers={"Cache-Control": "no-cache", "User-Agent": UA})
    for attempt in range(3):
        try:
            with urlopen(req, timeout=20) as r:
                check(r.status == 200 and r.geturl().split("?")[0] == url, "Unexpected HTTPS target: " + path)
                raw = r.read(3_000_001)
                check(len(raw) <= 3_000_000, "Oversized HTTPS response: " + path)
                return raw
        except HTTPError as exc:
            if exc.code in (403, 404, 410, 500) and allow_missing:  # the site answers 500 for a missing file
                return None
            if exc.code < 500 or attempt == 2:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(3)
    return None


# ---------------------------------------------------------------- patching pages


def strip(text: str) -> str:
    return BLOCK_RE.sub("", text).replace(MENU_LINK, "").replace(LEGAL_LINK, "")


MENU_RES = (re.compile(r'<nav class="site-menu"[^>]*>.*?</nav>', re.S),
            re.compile(r'<details class="guide-site-menu">.*?</details>', re.S))
LEGAL_RES = (re.compile(r'<nav class="trust-links"[^>]*>.*?</nav>', re.S),
             re.compile(r'<nav class="guide-footer-links guide-info-links"[^>]*>.*?</nav>', re.S))


def _add_link(text: str, containers, link: str) -> tuple[str, bool]:
    for container in containers:
        m = container.search(text)
        if not m:
            continue
        seg, ok = localblog.add_after_blog_link(m.group(0), link)
        if ok:
            return text[: m.start()] + seg + text[m.end():], True
    return text, False


def patch_page(path: str, raw: bytes, cfg: dict, version: str) -> tuple[bytes, list[str]]:
    """Return the page with our additions, and notes on any addition that could not be placed."""
    notes = []
    text = raw.decode("utf-8")
    base = strip(text)
    check(base.count("</head>") == 1 and base.count("<body") == 1, "Unexpected page markup: " + path)
    out, ok = _add_link(base, MENU_RES, MENU_LINK)
    if not ok:
        notes.append(f"{path}: no menu with a blog link found, menu link not added")
    out, ok = _add_link(out, LEGAL_RES, LEGAL_LINK)
    if not ok:
        notes.append(f"{path}: no footer link row with a blog link found, footer link not added")
    if path in CARD_PAGES:
        spot = CARD_PAGES[path]
        area = next((k for k, a in cfg["areas"].items() if spot in a["spots"]), "")
        footer = next((f for f in FOOTERS if out.count(f) == 1), None)
        if footer and sum(out.count(f) for f in FOOTERS) == 1:
            out = out.replace(footer, localblog.card_block(cfg, area, version) + footer, 1)
        else:
            notes.append(f"{path}: footer not found once, cards not added")
    check(strip(out) == base, "Additions would change other content: " + path)
    check(out.count(MENU_LINK) <= 1 and out.count(LEGAL_LINK) <= 1 and out.count("<!--os-local-blog-cards-->") <= 1,
          "Duplicate additions: " + path)
    return out.encode("utf-8"), notes


# ---------------------------------------------------------------- the wave deploys


def okinawa_busy() -> list[str]:
    """Names of Okinawa wave deploys that are queued or running now (needs GITHUB_TOKEN and GITHUB_REPOSITORY).

    Without them (a local run) nothing is known, so the answer is "busy" and pages are not touched.
    """
    import json
    token, repo = os.environ.get("GITHUB_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if not token or not re.match(r"^[\w.-]+/[\w.-]+$", repo):
        return ["unknown (no GitHub token)"]
    busy = []
    for wf in BUSY_WORKFLOWS:
        for status in ("in_progress", "queued", "waiting", "pending", "requested"):
            url = f"https://api.github.com/repos/{repo}/actions/workflows/{wf}/runs?status={status}&per_page=5"
            req = Request(url, headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                                        "User-Agent": UA, "X-GitHub-Api-Version": "2022-11-28"})
            try:
                with urlopen(req, timeout=20) as r:
                    if json.loads(r.read(2_000_000)).get("total_count", 0):
                        busy.append(f"{wf} ({status})")
            except Exception as exc:  # noqa: BLE001
                busy.append(f"{wf} (could not check: {type(exc).__name__})")
    return busy


def wait_until_quiet(max_wait: int, sleep=time.sleep, busy_check=None) -> bool:
    busy_check = busy_check or okinawa_busy
    waited = 0
    while True:
        busy = busy_check()
        if not busy:
            return True
        if waited >= max_wait:
            log("::warning::Okinawa wave deploy still busy (" + ", ".join(busy) + "); pages are left as they are this time.")
            return False
        log("Waiting for the Okinawa wave deploy to finish: " + ", ".join(busy))
        sleep(30)
        waited += 30


# ---------------------------------------------------------------- asset check

REF_RE = re.compile(r'\s(?:src|href)="([^"]*)"')


def same_site_refs(html_bytes: bytes) -> set[str]:
    refs = set()
    for url in REF_RE.findall(html_bytes.decode("utf-8", "replace")):
        url = url.replace("&amp;", "&")
        if url.startswith(HOME):
            url = "/" + url[len(HOME):]
        if not url.startswith("/") or url.startswith("//"):
            continue
        path = url.split("#", 1)[0].split("?", 1)[0]
        if not path:
            continue
        path = path.lstrip("/")
        if path == "" or path.endswith("/"):
            path += "index.html"
        refs.add(path)
    return refs


def missing_refs(pages: dict[str, bytes], uploads: dict[str, bytes], live_exists,
                 workers: int = 6) -> dict[str, list[str]]:
    """Same-site files the pages load that are neither uploaded now nor live.

    workers must be 1 when live_exists uses the single FTPS connection:
    one FTP control connection cannot carry several commands at once.
    """
    wanted: dict[str, set[str]] = {}
    for page, raw in pages.items():
        if page.endswith(".html"):
            for ref in same_site_refs(raw):
                wanted.setdefault(ref, set()).add(page)
    missing = {}
    unknown = sorted(r for r in wanted if r not in uploads)
    if workers <= 1:
        results = [live_exists(r) for r in unknown]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(live_exists, unknown))
    for ref, ok in zip(unknown, results):
        if not ok:
            missing[ref] = sorted(wanted[ref])
    return missing


def https_exists(path: str) -> bool:
    try:
        return public(path, allow_missing=True) is not None
    except Exception:
        return False


# ---------------------------------------------------------------- FTPS


def connect():
    check(os.environ.get("CONFIRM_OKINAWA") == "okinawa.rss7.net", "Unexpected domain")
    f = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=40)
    f.connect(HOST, 21)
    f.login(os.environ["CHAT_FTP_USER"], os.environ["CHAT_FTP_PASSWORD"])
    f.prot_p()
    return f


def safe_path(path: str) -> PurePosixPath:
    p = PurePosixPath(path)
    check(not p.is_absolute() and ".." not in p.parts and p.parts, "Unsafe path: " + path)
    return p


def allowed_write(path: str) -> bool:
    if ".." in path.split("/"):
        return False
    return path in TARGETS or (path.startswith("local-blog/") and re.match(r"^local-blog/[a-z0-9\-/.]+$", path) is not None)


class Remote:
    def __init__(self, ftp):
        self.ftp = ftp
        self.listing: dict[str, dict | None] = {}

    def cd(self, directory: str) -> bool:
        target = str(PurePosixPath(ROOT) / directory) if directory not in ("", ".") else ROOT
        try:
            self.ftp.cwd(target)
        except ftplib.error_perm:
            return False
        check(self.ftp.pwd().rstrip("/") == target.rstrip("/"), "Unexpected FTPS directory")
        return True

    def entries(self, directory: str):
        if directory not in self.listing:
            self.listing[directory] = dict(self.ftp.mlsd(facts=["type", "size"])) if self.cd(directory) else None
        return self.listing[directory]

    def read(self, path: str):
        p = safe_path(path)
        found = self.entries(str(p.parent))
        if found is None or p.name not in found:
            return None
        check(found[p.name].get("type") == "file", "Not a file: " + path)
        self.cd(str(p.parent))
        buf = io.BytesIO()
        self.ftp.retrbinary("RETR " + p.name, buf.write)
        return buf.getvalue()

    def fresh_read(self, path: str):
        self.listing.pop(str(safe_path(path).parent), None)
        return self.read(path)

    def ensure_dir(self, directory: str):
        parts = safe_path(directory).parts
        for i in range(1, len(parts) + 1):
            sub = "/".join(parts[:i])
            parent = "/".join(parts[: i - 1])
            found = self.entries(parent)
            if found is not None and parts[i - 1] in found:
                check(found[parts[i - 1]].get("type") == "dir", "Expected a folder: " + sub)
                continue
            check(self.cd(parent), "Missing parent folder: " + parent)
            self.ftp.mkd(parts[i - 1])
            self.listing.pop(parent, None)
            self.listing.pop(sub, None)
            check(self.cd(sub), "Could not create folder: " + sub)

    def store(self, path: str, data: bytes):
        check(allowed_write(path), "Write not allowed: " + path)
        p = safe_path(path)
        self.ensure_dir(str(p.parent)) if str(p.parent) != "." else None
        check(self.cd(str(p.parent)), "Missing folder: " + str(p.parent))
        stage = f"{p.name}.{uuid4().hex[:12]}.olb-stage"
        self.ftp.storbinary("STOR " + stage, io.BytesIO(data))
        self.listing.pop(str(p.parent), None)
        check(self.read(str(p.parent / stage)) == data, "Staged bytes differ: " + path)
        self.cd(str(p.parent))
        try:
            self.ftp.rename(stage, p.name)
        except ftplib.error_perm:
            # This run's own staging file is replaced by a direct write.
            self.ftp.storbinary("STOR " + p.name, io.BytesIO(data))
            self.ftp.delete(stage)
        self.listing.pop(str(p.parent), None)
        check(self.read(path) == data, "Written bytes differ: " + path)
        check(stage not in (self.entries(str(p.parent)) or {}), "Staging file left behind: " + path)


# ---------------------------------------------------------------- main flow


def load_build(build_dir: Path) -> dict[str, bytes]:
    files = {}
    root = build_dir.resolve()
    for f in sorted(root.rglob("*")):
        if f.is_symlink():
            raise Stop("Symlink in build output")
        if f.is_file():
            rel = f.relative_to(root).as_posix()
            check(rel.startswith("local-blog/") and allowed_write(rel), "Unexpected build file: " + rel)
            files[rel] = f.read_bytes()
    for need in ("local-blog/index.html", "local-blog/posts.json", "local-blog/sitemap.xml", "local-blog/local-blog.css", "local-blog/local-blog.js"):
        check(need in files, "Build output is missing " + need)
    for rel, raw in files.items():
        if rel.endswith(".html"):
            check(raw.count(INDEXED.encode()) == 1, "Generated page must be search-visible once: " + rel)
    return files


def version_of(files: dict[str, bytes]) -> str:
    return localblog.asset_version(files["local-blog/local-blog.css"], files["local-blog/local-blog.js"])


def plan_changes(files, before_pages, cfg):
    version = version_of(files)
    patched, notes = {}, []
    for path, raw in before_pages.items():
        if raw is None:
            notes.append(f"{path}: page not on the site, skipped")
            continue
        try:
            new, n = patch_page(path, raw, cfg, version)
        except (Stop, UnicodeDecodeError) as exc:
            notes.append(f"{path}: skipped ({exc})")
            continue
        notes += n
        patched[path] = new
    return patched, notes


ID_DIR = re.compile(r"^local-blog/(\d{4}-\d{2}-\d{2})-[a-z0-9-]+/")


def remote_size(remote, path):
    p = safe_path(path)
    found = remote.entries(str(p.parent)) or {}
    try:
        return int(found.get(p.name, {}).get("size", -1))
    except ValueError:
        return -1


def run(mode: str, build_dir: Path, pages: bool = True, max_wait: int = 600) -> int:
    cfg = localblog.load_config()
    files = load_build(build_dir)
    if mode == "plan":
        before_pages = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            for path, raw in zip(TARGETS, pool.map(lambda p: public(p, allow_missing=True), TARGETS)):
                before_pages[path] = raw
        patched, notes = plan_changes(files, before_pages, cfg)
        missing = missing_refs({**files, **patched}, files, https_exists)
        for n in notes:
            log("::warning::" + n)
        changed = [p for p in patched if patched[p] != before_pages[p]]
        live_files = {p: public(p, allow_missing=True) for p in ("local-blog/posts.json", "local-blog/index.html")}
        new_blog = [p for p, d in files.items() if p in live_files and live_files[p] != d] + [p for p in files if p not in live_files]
        log(f"PLAN: {len(files)} local-blog files, {len(changed)} of {len(patched)} pages would get the menu, footer and card additions.")
        if missing:
            for ref, pages in sorted(missing.items()):
                log(f"::error::missing on the live site: /{ref} (used by {', '.join(pages[:3])})")
            log("PLAN NG: publishing would stop because pages would load files that are not live.")
            return 1
        log("PLAN OK: every same-site file the pages use is live or part of this upload. Nothing was written.")
        return 0

    if pages and not wait_until_quiet(max_wait):
        pages = False
    ftp = connect()
    remote = Remote(ftp)
    # The FTPS folder must be the folder that serves okinawa.rss7.net.
    for probe in ("index.html", "spots/sunabe/index.html"):
        check(remote.read(probe) == public(probe), "FTPS and HTTPS disagree: " + probe)
    before_pages = {p: remote.read(p) for p in TARGETS} if pages else {}
    patched, notes = plan_changes(files, before_pages, cfg)
    for n in notes:
        log("::warning::" + n)

    def live_exists(path):
        try:
            p = safe_path(path)
        except Stop:
            return False
        found = remote.entries(str(p.parent))
        return bool(found and p.name in found and found[p.name].get("type") == "file")

    # One FTPS connection: check the files one at a time.
    missing = missing_refs({**files, **patched}, files, live_exists, workers=1)
    if missing:
        for ref, pages in sorted(missing.items()):
            log(f"::error::missing on the live site: /{ref} (used by {', '.join(pages[:3])})")
        raise Stop("Not published: pages would load files that are not on the live site.")

    before_blog = {}
    recent_cut = (localblog.now_jst().date().toordinal() - 3)
    for p, d in files.items():
        m = ID_DIR.match(p)
        if m and localblog.parse_date(m.group(1)).toordinal() < recent_cut and remote_size(remote, p) == len(d):
            before_blog[p] = d  # an older post file of the same size: treat as unchanged, no download
            continue
        before_blog[p] = remote.read(p)
    uploads = {p: d for p, d in files.items() if before_blog[p] != d}
    page_writes = {p: d for p, d in patched.items() if before_pages[p] != d}
    live_posts = remote.entries("local-blog") or {}
    built_posts = {p.split("/")[1] for p in files if p.count("/") == 2}
    stale = sorted(n for n, m in live_posts.items() if m.get("type") == "dir" and n not in built_posts)
    if stale:
        log("::warning::post pages still on the live site but no longer listed (removal needs まこ's approval): " + ", ".join(stale))
    if not uploads and not page_writes:
        log("PUBLISH OK: the live site already matches. Nothing to write.")
        return 0

    backup = Path(os.environ.get("OLB_BACKUP_DIR", "okinawa-local-blog-backup"))
    backup.mkdir(parents=True, exist_ok=True)
    for path, data in list(before_blog.items()) + list(before_pages.items()):
        if data is not None and (path in uploads or path in page_writes):
            target = backup / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    order = sorted(uploads, key=lambda p: (p in ("local-blog/posts.json", "local-blog/index.html"), p == "local-blog/index.html", p))
    touched_pages = []
    try:
        for path in order:
            remote.store(path, uploads[path])
        for path in sorted(page_writes, key=lambda p: (p == "index.html", p)):
            check(remote.fresh_read(path) == before_pages[path], "Page changed while publishing: " + path)
            touched_pages.append(path)
            remote.store(path, page_writes[path])
        time.sleep(2)
        for path, data in {**uploads, **page_writes}.items():
            got = public(path)
            check(got == data, "HTTPS shows different bytes: " + path)
    except Exception:
        log("::error::publishing failed; restoring the pages that were changed")
        failed = []
        try:
            ftp.voidcmd("NOOP")
            fix = remote
        except ftplib.all_errors:
            fix = Remote(connect())
        for path in reversed(touched_pages):
            try:
                now = fix.fresh_read(path)
                if now == page_writes[path]:
                    fix.store(path, before_pages[path])
                    check(fix.fresh_read(path) == before_pages[path], "restore not verified")
                elif now != before_pages[path]:
                    log(f"::warning::{path} was rewritten by someone else meanwhile; the newer page is kept")
            except Exception:
                failed.append(path)
        log("ROLLBACK " + ("needs review: " + ", ".join(failed) if failed else "verified for " + str(len(touched_pages)) + " pages")
            + ". New local-blog files were left in place (nothing links to them after the restore).")
        raise
    finally:
        try:
            ftp.quit()
        except Exception:
            pass
    posts = sum(1 for p in files if p.endswith("/index.html")) - 1
    log(f"PUBLISH OK: {len(uploads)} local-blog files and {len(page_writes)} pages written and checked over HTTPS; {posts} posts listed.")
    return 0


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["plan", "publish"])
    ap.add_argument("build_dir")
    ap.add_argument("--no-pages", action="store_true", help="write local-blog/ only, leave the site's pages alone")
    ap.add_argument("--max-wait", type=int, default=600, help="seconds to wait for a running wave deploy")
    args = ap.parse_args(argv)
    try:
        return run(args.mode, Path(args.build_dir), pages=not args.no_pages, max_wait=args.max_wait)
    except Stop as exc:
        log("::error::" + str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
