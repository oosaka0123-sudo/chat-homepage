"""6. 本番配信部: 東北サーファーKSの地域ブログをロリポップ（https://tohoku.rss7.net/）へ同期する。

  python3 -E publish.py plan BUILD_DIR      読むだけ（HTTPSのみ、秘密情報なし）。PRの検査で使う
  python3 -E publish.py publish BUILD_DIR   本番へ書く（FTPS、CONFIRM_TOHOKU=tohoku.rss7.net が必要）

書くのは local-blog/ 以下だけ（一覧・記事・posts.json・sitemap.xml・CSS・JS・SVG・WebP。ページは検索に出す index,follow）。東北サイトの既存ページ
（トップ・地点・ガイド・記事一覧など）には触れない。メニュー・フッターの「地域ブログ」と、地点・ガイドページの
フッター手前の「関連記事」欄は、東北のリポジトリ（tohoku-surfer-ks）のページ側にあり、cards.js が posts.json を読んで埋める。
削除はしない。書く前に元のファイルをバックアップし、書いたあとは HTTPS で同じ中身か確かめる。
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

HOME = "https://tohoku.rss7.net/"
HOST = "ftp.lolipop.jp"
ROOT = "/tohoku"
INDEXED = 'content="index,follow"'
UA = "TohokuLocalBlogSync/1.0"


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
    req = Request(url + ("&" if "?" in url else "?") + "tlb=" + str(time.time_ns()),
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
    check(os.environ.get("CONFIRM_TOHOKU") == "tohoku.rss7.net", "Unexpected domain")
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
    return path.startswith("local-blog/") and re.match(r"^local-blog/[a-z0-9\-/.]+$", path) is not None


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
        stage = f"{p.name}.{uuid4().hex[:12]}.tlb-stage"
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
    for need in ("local-blog/index.html", "local-blog/posts.json", "local-blog/sitemap.xml", "local-blog/local-blog.css", "local-blog/local-blog.js",
                 "local-blog/cards.js"):
        check(need in files, "Build output is missing " + need)
    for rel, raw in files.items():
        if rel.endswith(".html"):
            check(raw.count(INDEXED.encode()) == 1, "Generated page must be search-visible once: " + rel)
    return files


ID_DIR = re.compile(r"^local-blog/(\d{4}-\d{2}-\d{2})-[a-z0-9-]+/")


def remote_size(remote, path):
    p = safe_path(path)
    found = remote.entries(str(p.parent)) or {}
    try:
        return int(found.get(p.name, {}).get("size", -1))
    except ValueError:
        return -1


def run(mode: str, build_dir: Path) -> int:
    localblog.load_config()
    files = load_build(build_dir)
    if mode == "plan":
        missing = missing_refs(files, files, https_exists)
        live_files = {p: public(p, allow_missing=True) for p in ("local-blog/posts.json", "local-blog/index.html")}
        changed = [p for p in live_files if live_files[p] != files[p]]
        log(f"PLAN: {len(files)} local-blog files; {len(changed)} of the list files differ from the live site. Existing pages are not touched.")
        if missing:
            for ref, pages in sorted(missing.items()):
                log(f"::error::missing on the live site: /{ref} (used by {', '.join(pages[:3])})")
            log("PLAN NG: publishing would stop because pages would load files that are not live.")
            return 1
        log("PLAN OK: every same-site file the pages use is live or part of this upload. Nothing was written.")
        return 0

    ftp = connect()
    remote = Remote(ftp)
    # The FTPS folder must be the folder that serves tohoku.rss7.net.
    for probe in ("robots.txt", "styles.css"):
        check(remote.read(probe) == public(probe), "FTPS and HTTPS disagree: " + probe)

    def live_exists(path):
        try:
            p = safe_path(path)
        except Stop:
            return False
        found = remote.entries(str(p.parent))
        return bool(found and p.name in found and found[p.name].get("type") == "file")

    # One FTPS connection: check the files one at a time.
    missing = missing_refs(files, files, live_exists, workers=1)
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
    live_posts = remote.entries("local-blog") or {}
    built_posts = {p.split("/")[1] for p in files if p.count("/") == 2}
    stale = sorted(n for n, m in live_posts.items() if m.get("type") == "dir" and n not in built_posts)
    if stale:
        log("::warning::post pages still on the live site but no longer listed (removal needs まこ's approval): " + ", ".join(stale))
    if not uploads:
        ftp.quit()
        log("PUBLISH OK: the live site already matches. Nothing to write.")
        return 0

    backup = Path(os.environ.get("TLB_BACKUP_DIR", "tohoku-local-blog-backup"))
    backup.mkdir(parents=True, exist_ok=True)
    for path, data in before_blog.items():
        if data is not None and path in uploads:
            target = backup / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    # Posts and assets first, the list and posts.json last, so a list never points at a missing page.
    order = sorted(uploads, key=lambda p: (p in ("local-blog/posts.json", "local-blog/index.html"), p == "local-blog/index.html", p))
    try:
        for path in order:
            remote.store(path, uploads[path])
        time.sleep(2)
        for path, data in uploads.items():
            check(public(path) == data, "HTTPS shows different bytes: " + path)
    finally:
        try:
            ftp.quit()
        except Exception:
            pass
    posts = sum(1 for p in files if p.endswith("/index.html")) - 1
    log(f"PUBLISH OK: {len(uploads)} local-blog files written and checked over HTTPS; {posts} posts listed.")
    return 0


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["plan", "publish"])
    ap.add_argument("build_dir")
    args = ap.parse_args(argv)
    try:
        return run(args.mode, Path(args.build_dir))
    except Stop as exc:
        log("::error::" + str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
