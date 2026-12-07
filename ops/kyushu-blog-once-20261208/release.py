"""One-time Kyushu release: blog entrypoint and Kizakihama link only."""
import ftplib
import hashlib
from html.parser import HTMLParser
import io
import os
from pathlib import Path
import re
import ssl
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

ROOT = "/kyushu"
ORIGIN = "https://kyushu.rss7.net"
BLOG = "blog/index.html"
SPOT = "spots/kizakihama/index.html"
PATHS = {BLOG: "/blog/", SPOT: "/spots/kizakihama/"}
PROTECTED = ("/", "/robots.txt", "/sitemap.xml")
OLD = '<div class="forecast-shell"><p class="pending">今日：予報記事の準備中</p><p class="pending">明日：予報記事の準備中</p></div>'.encode()
NEW = '<div class="forecast-shell" data-kyushu-forecast-blog><p>朝9時の沖合モデルをもとに、今日・明日の波と風を解説します。</p><a class="external" href="/blog/?spot=kizakihama">木崎浜の予報記事を読む →</a></div>'.encode()
BLOG_BODY = Path(__file__).with_name("blog.html")
JST = timezone(timedelta(hours=9))
LIMIT = 2_000_000
SHA = hashlib.sha256


def require(test, reason):
    if not test:
        raise RuntimeError(reason)


def page_ok(raw, rel):
    url = (ORIGIN + PATHS[rel]).encode()
    robot = re.findall(rb'<meta name="robots" content="([^"]+)">', raw)
    acceptable = (b"noindex,nofollow",) if rel == BLOG else (b"index,follow", b"noindex,nofollow")
    return raw.count(b'rel="canonical" href="' + url + b'"') == 1 and len(robot) == 1 and robot[0] in acceptable


def patch(raw):
    require(page_ok(raw, SPOT), "Wrong spot page or missing search guard")
    require(raw.count(OLD) == 1 and b"data-kyushu-forecast-blog" not in raw, "Live article slot changed")
    section = re.search(rb'<section\b[^>]*\bid="articles"[^>]*>.*?</section>', raw, re.S)
    require(section and OLD in section.group(), "Expected exact article slot")
    return raw.replace(OLD, NEW, 1)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def http(route):
    url = ORIGIN + route
    request = Request(url + "?ks-blog-verify=" + uuid4().hex, headers={
        "Cache-Control": "no-cache", "Accept-Encoding": "identity", "User-Agent": "KyushuBlogRelease/1.0"
    })
    try:
        with build_opener(NoRedirect).open(request, timeout=15) as response:
            content = response.read(LIMIT + 1)
            require(len(content) <= LIMIT, "Oversize HTTPS file")
            return response.status, content
    except HTTPError as error:
        return error.code, b""


def go(ftp, suffix=""):
    directory = ROOT + ("/" + suffix if suffix else "")
    ftp.cwd(directory)
    require(ftp.pwd().rstrip("/") == directory, "Wrong FTPS folder")


def entries(ftp, suffix=""):
    go(ftp, suffix)
    return dict(ftp.mlsd())


def read_name(ftp, name):
    require(re.fullmatch(r"index\.html|ks-blog-[a-f0-9]{32}\.stage", name), "Unexpected FTPS filename")
    data = io.BytesIO()
    def chunk(part):
        require(data.tell() + len(part) <= LIMIT, "Oversize FTPS file")
        data.write(part)
    ftp.retrbinary("RETR " + name, chunk)
    return data.getvalue()


def current(ftp, rel):
    directory, leaf = rel.rsplit("/", 1)
    entries_here = entries(ftp, directory)
    if leaf not in entries_here:
        return None
    require(entries_here[leaf].get("type") == "file", "Destination is not a regular file")
    return read_name(ftp, leaf)


def replace(ftp, rel, old, new):
    directory, leaf = rel.rsplit("/", 1)
    require(current(ftp, rel) == old, "FTPS destination changed since preflight: " + rel)
    temp = "ks-blog-" + uuid4().hex + ".stage"
    try:
        ftp.storbinary("STOR " + temp, io.BytesIO(new))
        require(read_name(ftp, temp) == new, "Uploaded temporary file failed byte verification")
        require(current(ftp, rel) == old, "Destination changed before rename")
        ftp.rename(temp, leaf)
    finally:
        if temp in entries(ftp, directory):
            ftp.delete(temp)


def wait_public(route, raw, getter):
    for i in range(6):
        if getter(route) == (200, raw):
            return
        if i < 5:
            time.sleep(3)
    raise RuntimeError("HTTPS did not match exactly: " + route)


def execute(ftp, get, blog, publish, backup):
    require(page_ok(blog, BLOG) and b'id="spot-picker"' in blog and blog.count(b'<option value=') == 13,
            "Invalid blog build")
    protection = {route: get(route) for route in PROTECTED}
    require(all(p[0] == 200 for p in protection.values()), "Protected routes unavailable")
    require(b"Disallow: /" in protection["/robots.txt"][1], "Search policy changed")
    dirs = entries(ftp)
    require(dirs.get("index.html", {}).get("type") == "file" and
            read_name(ftp, "index.html") == protection["/"][1], "FTPS and HTTPS root differ")
    existed_dir = "blog" in dirs
    if existed_dir:
        require(dirs["blog"].get("type") == "dir", "Blog path is not a directory")
        listing = entries(ftp, "blog")
        require(not (set(listing) - {"index.html", ".", ".."}), "Existing blog directory contains other files")
        old_blog = current(ftp, BLOG)
    else:
        old_blog = None
    old_spot = current(ftp, SPOT)
    require(old_spot is not None and get(PATHS[SPOT]) == (200, old_spot), "FTPS and HTTPS spot differ")
    if old_blog == blog and page_ok(old_spot, SPOT) and old_spot.count(NEW) == 1 and OLD not in old_spot:
        require(get(PATHS[BLOG]) == (200, blog), "Previously uploaded blog is not served")
        print("ALREADY VERIFIED: exact blog and linked spot; no writes")
        return
    require(old_blog is None and get(PATHS[BLOG])[0] in (403,404,500), "Refusing to overwrite existing blog")
    new_spot = patch(old_spot)
    spot_digest = SHA(old_spot).hexdigest()
    print("PREFLIGHT OK: blog index absent, spot update limited to one block, protected paths intact")
    print("Spot base SHA-256:", spot_digest)
    if not publish:
        return
    require(os.environ.get("EXPECTED_SPOT_SHA256") == spot_digest, "Spot SHA differs from approved preflight")
    backup.mkdir(parents=True, exist_ok=False)
    (backup / "kizakihama-before.html").write_bytes(old_spot)
    (backup / "scope.txt").write_text(f"{SPOT} {spot_digest}\n{BLOG} previously absent\n")
    new_directory = False
    blog_attempted = spot_attempted = False
    try:
        if not existed_dir:
            go(ftp)
            require("blog" not in dict(ftp.mlsd()), "Blog directory appeared")
            ftp.mkd("blog")
            new_directory = True
        blog_attempted = True
        replace(ftp, BLOG, None, blog)
        wait_public(PATHS[BLOG], blog, get)
        spot_attempted = True
        replace(ftp, SPOT, old_spot, new_spot)
        wait_public(PATHS[SPOT], new_spot, get)
        require(all(get(route) == expected for route, expected in protection.items()), "Protected pages changed during release")
        print("PASS: both public HTML files verified byte-for-byte; top, robots and sitemap unchanged")
    except Exception:
        errors = []
        if spot_attempted:
            try:
                current_spot = current(ftp, SPOT)
                if current_spot == new_spot:
                    replace(ftp, SPOT, new_spot, old_spot)
                    wait_public(PATHS[SPOT], old_spot, get)
                else:
                    require(current_spot == old_spot, "Unexpected updated spot; did not overwrite")
            except Exception as e:
                errors.append(str(e))
        if blog_attempted:
            try:
                current_blog = current(ftp, BLOG)
                if current_blog == blog:
                    go(ftp, "blog")
                    ftp.delete("index.html")
                else:
                    require(current_blog is None, "Unexpected updated blog; did not delete")
                if new_directory and not (set(entries(ftp, "blog")) - {".", ".."}):
                    go(ftp)
                    ftp.rmd("blog")
            except Exception as e:
                errors.append(str(e))
        if errors:
            raise RuntimeError("Guarded rollback requires inspection: " + "; ".join(errors))
        print("Rollback verified at FTPS; publish failed")
        raise


def test(blog):
    original = (b'<link rel="canonical" href="https://kyushu.rss7.net/spots/kizakihama/"><meta name="robots" content="index,follow">'
                b'<section id="articles">' + OLD + b'</section><svg data-chart></svg>')
    assert patch(original) == original.replace(OLD, NEW)
    for invalid in [original + OLD, original.replace(b'articles', b'other'), original.replace(b'index,follow', b'unknown')]:
        try:
            patch(invalid)
        except RuntimeError:
            continue
        raise AssertionError("Invalid spot page accepted")
    assert page_ok(blog, BLOG) and blog.count(b'<option value=') == 13
    assert '写真'.encode() not in blog and b'data-kizakihama' not in blog
    print("PASS: exact slot, changed/duplicate slot rejection, and fixed 13-spot blog")


if __name__ == "__main__":
    mode = sys.argv[1]
    blog = BLOG_BODY.read_bytes()
    if mode == "test":
        test(blog)
    else:
        require(mode in ("preflight", "publish"), "Invalid release mode")
        require(datetime.now(JST).date().isoformat() == "2026-12-08", "One-time release date expired")
        require(os.environ.get("CONFIRM_KYUSHU") == "kyushu.rss7.net", "Wrong approved destination")
        with ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=20) as ftp:
            ftp.connect("ftp.lolipop.jp",21)
            ftp.login(os.environ["KYUSHU_FTP_USER"],os.environ["KYUSHU_FTP_PASSWORD"])
            ftp.prot_p()
            execute(ftp,http,blog,mode == "publish",Path(os.environ["RUNNER_TEMP"])/"kyushu-blog-recovery-backup")
