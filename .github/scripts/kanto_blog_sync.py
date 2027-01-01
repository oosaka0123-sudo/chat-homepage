#!/usr/bin/env python3
"""Publish the Kanto local blog (/blog/), model profile (/model/) and LINE community to Lolipop.

Source: the newest successful Kanto Pages build of the current kanto-surfer-ks main.
Scope: blog/** (post pages and each post's optional hero.webp illustration), model/index.html, three model photos and the profile-card portrait, the share-button assets
(page-share.css/js), the app manifest these pages link (kanto.webmanifest) the
optional line/index.html and media/line-community.jpg, and blog/model/LINE lines of sitemap.xml. Nothing else on the live site is read for writing or changed.

Safety:
- Never deletes a remote file or directory (only this run's own temporary files).
- Every existing file is backed up first; FTPS bytes and public HTTPS bytes must
  match before writing and after writing. Any failure restores the backed-up files.
- A post that disappears from the source (kill switch / blocked_slugs) is replaced
  by a small noindex "withdrawn" page, at most three per run.
- Shares the existing Kanto Lolipop lock so it never races other publishers.
"""
import ftplib
import io
import json
import posixpath
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import datetime as dt

import kanto_model_sync as model

BASE = model.TARGET  # https://kanto.rss7.net/
ROOT = "/kanto"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
POST = re.compile(r"blog/(\d{4}-\d{2}-\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*)/index\.html")
# A post's generated illustration (kanto-surfer-ks scripts/local_blog_image.php), next to its page.
HERO = re.compile(r"blog/(\d{4}-\d{2}-\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*)/hero\.webp")
MAX_HERO = 500_000
LINE_PAGE = "line/index.html"
LINE_IMAGE = "media/line-community.jpg"
MODEL_PAGE = "model/index.html"
MODEL_PHOTOS = ("media/model-cafe.jpg", "media/model-sea.jpg", "media/model-wax.jpg")
# Transparent cut-out on the profile card (kanto-surfer-ks PR #215).
MODEL_PORTRAIT = "media/model-portrait-front.webp"
SHARE_ASSETS = ("page-share.css", "page-share.js")
MANIFEST = "kanto.webmanifest"
ICON = re.compile(r"/app-icons/icon-\d{2,4}\.png")
BLOG_INDEX = "blog/index.html"
SITEMAP = "sitemap.xml"
MAX_POSTS = 500
MAX_WITHDRAW = 3
MAX_BYTES = 3_000_000
MAX_SOURCE_AGE = dt.timedelta(days=7)


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


def managed_rel(rel):
    """Only these remote paths may ever be written by this publisher."""
    return (rel in (BLOG_INDEX, MODEL_PAGE, LINE_PAGE, LINE_IMAGE, SITEMAP) or rel in MODEL_PHOTOS
            or rel == MODEL_PORTRAIT or rel in SHARE_ASSETS or rel == MANIFEST or POST.fullmatch(rel) is not None
            or HERO.fullmatch(rel) is not None)


def route(rel):
    return rel.removesuffix("index.html") if rel.endswith("index.html") else rel


# ---------------------------------------------------------------- source

def select_source(api=model.api, now=None):
    """Newest successful non-PR Pages run built from the exact current main commit."""
    now = now or dt.datetime.now(dt.timezone.utc)
    main_sha = api("commits/main")["sha"]
    runs = api("actions/workflows/deploy-pages.yml/runs?branch=main&per_page=30")["workflow_runs"]
    for r in sorted(runs, key=lambda x: x["created_at"], reverse=True):
        started = dt.datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
        if (r.get("status") == "completed" and r.get("conclusion") == "success"
                and r.get("head_branch") == "main" and r.get("event") != "pull_request"
                and r.get("head_sha") == main_sha
                and r.get("path", "").split("@")[0] == ".github/workflows/deploy-pages.yml"
                and dt.timedelta(0) <= now - started <= MAX_SOURCE_AGE):
            return r
    return None


def read_source(run):
    wanted = {}
    with model.source_artifact(run) as archive:
        for m in archive.getmembers():
            rel = m.name[2:] if m.name.startswith("./") else m.name
            if (rel.startswith("blog/") or rel in (MODEL_PAGE, LINE_PAGE, LINE_IMAGE, SITEMAP) or rel in MODEL_PHOTOS
                    or rel == MODEL_PORTRAIT or rel in SHARE_ASSETS or rel == MANIFEST):
                if m.isdir():
                    continue
                need(m.isfile(), "Unexpected non-file in Pages artifact: " + rel)
                need(rel not in wanted, "Duplicate Pages artifact member: " + rel)
                wanted[rel] = archive.extractfile(m).read()
    return wanted


def sitemap_urls(data):
    root = ET.fromstring(data)
    need(root.tag == NS + "urlset", "Invalid sitemap root")
    values = [x.findtext(NS + "loc") for x in root.findall(NS + "url")]
    need(all(values) and len(values) == len(set(values)), "Duplicate or empty sitemap URL")
    return values


def validate_source(files):
    """Return the ordered list of post URLs after checking every source file."""
    for rel, data in files.items():
        need(len(data) <= MAX_BYTES, "Source file too large: " + rel)
    need(BLOG_INDEX in files and MODEL_PAGE in files and SITEMAP in files,
         "Pages build lacks blog index, model page or sitemap")
    for rel in files:
        if rel.startswith("blog/") and rel != BLOG_INDEX:
            need(POST.fullmatch(rel) is not None or HERO.fullmatch(rel) is not None,
                 "Unexpected file under blog/: " + rel)
    posts = sorted(rel for rel in files if POST.fullmatch(rel))
    for rel in files:
        if HERO.fullmatch(rel):
            data = files[rel]
            need(rel.rsplit("/", 1)[0] + "/index.html" in files, "Image without its post: " + rel)
            need(1000 <= len(data) <= MAX_HERO and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
                 "Missing, oversized or non-WebP post image: " + rel)
    need(len(posts) <= MAX_POSTS, "Too many blog posts")

    def html(rel, canonical):
        page = files[rel]
        text = page.decode("utf-8")
        need(f'<link rel="canonical" href="{canonical}">' in text, "Wrong canonical: " + rel)
        need(text.lstrip().lower().startswith("<!doctype html") and "</html>" in text,
             "Incomplete HTML: " + rel)
        return text

    html(BLOG_INDEX, BASE + "blog/")
    html(MODEL_PAGE, BASE + "model/")
    for rel in posts:
        text = html(rel, BASE + route(rel))
        need('"@type":"BlogPosting"' in text, "Post lacks BlogPosting data: " + rel)
    for rel in MODEL_PHOTOS:
        need(rel in files and files[rel][:3] == b"\xff\xd8\xff", "Missing or non-JPEG model photo: " + rel)
    portrait = files.get(MODEL_PORTRAIT, b"")
    need(1000 <= len(portrait) <= MAX_HERO and portrait[:4] == b"RIFF" and portrait[8:12] == b"WEBP",
         "Missing, oversized or non-WebP model portrait")
    for rel in SHARE_ASSETS:
        need(rel in files and files[rel].startswith(b"/*") and b"\0" not in files[rel],
             "Missing or unexpected share asset: " + rel)
        files[rel].decode("utf-8")
    need(MANIFEST in files, "Pages build lacks " + MANIFEST)
    data = json.loads(files[MANIFEST].decode("utf-8"))
    need(isinstance(data, dict) and data.get("start_url") == "/" and data.get("scope") == "/"
         and isinstance(data.get("icons"), list) and data["icons"]
         and all(isinstance(i, dict) and isinstance(i.get("src"), str) and ICON.fullmatch(i["src"])
                 for i in data["icons"]), "Unexpected app manifest")

    urls = sitemap_urls(files[SITEMAP])
    has_line = LINE_PAGE in files
    need(has_line == (LINE_IMAGE in files) == (BASE + "line/" in urls), "Incomplete LINE release")
    if has_line:
        text = html(LINE_PAGE, BASE + "line/")
        invites = re.findall(r'href="https://line[.]me/ti/g2/([A-Za-z0-9_-]+)(?:[?][^"]*)?"', text)
        need(len(invites) == len(set(invites)) == 4 and LINE_IMAGE in text, "Invalid LINE page")
        image = files[LINE_IMAGE]
        need(image.startswith(b"\xff\xd8\xff") and 1000 <= len(image) <= 1000000, "Invalid LINE image")
    source_posts = [u for u in urls if u.startswith(BASE + "blog/") and u != BASE + "blog/"]
    need(BASE + "blog/" in urls and BASE + "model/" in urls, "Source sitemap lacks blog or model")
    need(sorted(source_posts) == sorted(BASE + route(rel) for rel in posts),
         "Source sitemap and blog pages disagree")
    return source_posts


ASSET_TAG = re.compile(r'<(?:link|script|img|source)\b[^>]*?\b(?:href|src)="([^"]+)"', re.I)


def local_assets(rel, html):
    """Same-site files (CSS, JS, images, manifest) that a page needs to render."""
    out = set()
    for ref in ASSET_TAG.findall(html):
        ref = ref.split("#", 1)[0].split("?", 1)[0]
        if not ref or ref.startswith(("http:", "https:", "//", "data:", "mailto:")):
            continue
        joined = ref.lstrip("/") if ref.startswith("/") else posixpath.join(posixpath.dirname(rel), ref)
        path = posixpath.normpath(joined)
        need(path not in ("", ".") and not path.startswith(("..", "/")), "Asset path escapes site root: " + ref)
        if ref.endswith("/") or "." not in posixpath.basename(path):
            continue  # a page link (e.g. canonical), not a file
        out.add(path)
    return out


def missing_assets(stage, exists):
    """Every same-site asset of a staged page must be staged too or already live."""
    needed = set()
    for rel, data in stage.items():
        if rel.endswith(".html"):
            needed |= local_assets(rel, data.decode("utf-8"))
        elif rel == MANIFEST:
            needed |= {i["src"].lstrip("/") for i in json.loads(data)["icons"]}
    return sorted(p for p in needed if p not in stage and not exists(p))


# ---------------------------------------------------------------- plan

def is_managed_url(url):
    return url in (BASE + "model/", BASE + "line/") or url.startswith(BASE + "blog/")


def patch_sitemap(live, post_urls, include_line=False):
    """Rewrite only the blog/model/LINE lines; every other live line stays byte-identical."""
    before = sitemap_urls(live)
    keep = [u for u in before if not is_managed_url(u)]
    community = [BASE + "line/"] if include_line or BASE + "line/" in before else []
    desired = keep + community + [BASE + "model/", BASE + "blog/"] + list(post_urls)
    if before == desired:
        return live
    out = live
    for u in before:
        if is_managed_url(u):
            line = b"  <url><loc>" + u.encode() + b"</loc></url>\n"
            need(out.count(line) == 1, "Unexpected sitemap line format: " + u)
            out = out.replace(line, b"", 1)
    need(out.count(b"</urlset>") == 1, "Sitemap closing tag not unique")
    extra = b"".join(b"  <url><loc>" + u.encode() + b"</loc></url>\n"
                     for u in desired if is_managed_url(u))
    out = out.replace(b"</urlset>", extra + b"</urlset>", 1)
    need(sitemap_urls(out) == desired, "Sitemap preservation failed")
    return out


def withdrawn_page():
    return ("<!doctype html>\n<html lang=\"ja\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<meta name=\"robots\" content=\"noindex,follow\">"
            "<title>この記事は公開を終了しました｜関東サーファーKS</title>"
            "<link rel=\"canonical\" href=\"" + BASE + "blog/\"></head>"
            "<body style=\"font-family:sans-serif;padding:24px;line-height:1.8\">"
            "<p>この記事は公開を終了しました。</p>"
            "<p><a href=\"/blog/\">地域ブログの一覧へ</a></p></body></html>\n").encode("utf-8")


def plan(files, post_urls, live_sitemap):
    """Stage every managed path. Returns {rel: bytes}."""
    stage = {BLOG_INDEX: files[BLOG_INDEX], MODEL_PAGE: files[MODEL_PAGE]}
    for rel in MODEL_PHOTOS + (MODEL_PORTRAIT,) + SHARE_ASSETS + (MANIFEST,):
        stage[rel] = files[rel]
    for url in post_urls:
        stage[url[len(BASE):] + "index.html"] = files[url[len(BASE):] + "index.html"]
        hero = url[len(BASE):] + "hero.webp"
        if hero in files:
            stage[hero] = files[hero]
    live_posts = [u for u in sitemap_urls(live_sitemap)
                  if u.startswith(BASE + "blog/") and u != BASE + "blog/"]
    gone = [u for u in live_posts if u not in post_urls]
    need(len(gone) <= MAX_WITHDRAW,
         f"{len(gone)} live posts would be withdrawn at once; refusing (limit {MAX_WITHDRAW})")
    for url in gone:
        rel = url[len(BASE):] + "index.html"
        need(POST.fullmatch(rel) is not None, "Unexpected live blog URL: " + url)
        stage[rel] = withdrawn_page()
    if LINE_PAGE in files:
        stage[LINE_IMAGE] = files[LINE_IMAGE]
        stage[LINE_PAGE] = files[LINE_PAGE]
    stage[SITEMAP] = patch_sitemap(live_sitemap, post_urls, LINE_PAGE in files)
    need(all(managed_rel(rel) for rel in stage), "Stage outside allowlist")
    return stage


def upload_order(rels):
    """Content first, then the blog index, the sitemap last."""
    def rank(rel):
        if rel in SHARE_ASSETS or rel in (LINE_IMAGE, MODEL_PORTRAIT, MANIFEST) or HERO.fullmatch(rel):
            return 0
        return {LINE_PAGE: 1, BLOG_INDEX: 3, SITEMAP: 4}.get(rel, 2)

    return sorted(rels, key=lambda rel: (rank(rel), rel))


# ---------------------------------------------------------------- live I/O

def public(rel, allow=None):
    """Public bytes, or None when the path is a 404."""
    need((allow or managed_rel)(rel), "HTTP path outside allowlist")
    expected = BASE + route(rel)
    req = urllib.request.Request(expected + "?ks_blog_sync=" + str(time.time_ns()), headers={
        "User-Agent": "KS-blog-sync/1.0", "Cache-Control": "no-cache, no-store",
        "Pragma": "no-cache", "Accept-Encoding": "identity"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                final = urllib.parse.urlsplit(response.url)._replace(query="", fragment="").geturl()
                need(response.status == 200 and final == expected, "Unexpected public response: " + rel)
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code < 500 or attempt == 2:
                raise RuntimeError("HTTP " + str(exc.code) + ": " + rel) from None
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise RuntimeError("HTTP connection failed: " + rel) from None
        time.sleep(2 * (attempt + 1))


def public_exists(path):
    """Read-only HEAD of any same-site path; True only for a direct 200."""
    expected = BASE + path
    req = urllib.request.Request(expected, method="HEAD", headers={
        "User-Agent": "KS-blog-sync/1.0", "Cache-Control": "no-cache"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                final = urllib.parse.urlsplit(response.url)._replace(query="", fragment="").geturl()
                return response.status == 200 and final == expected
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt == 2:
                return False
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise RuntimeError("HTTP connection failed: " + path) from None
        time.sleep(2 * (attempt + 1))


class Store:
    """Explicit FTPS with certificate verification and an encrypted data channel."""

    def __init__(self, allow=None):
        self.allow = allow or managed_rel

    def __enter__(self):
        self.ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=35)
        self.ftp.connect("ftp.lolipop.jp", 21)
        self.ftp.login(model.FTP_USER, model.FTP_PASSWORD)
        self.ftp.prot_p()
        self.ftp.set_pasv(True)
        return self

    def __exit__(self, *args):
        try:
            self.ftp.quit()
        except (OSError, ftplib.Error):
            self.ftp.close()

    def entries(self, directory):
        # A listing failure is never treated as absence: MLSD must succeed.
        return {name: facts.get("type", "").lower() for name, facts in self.ftp.mlsd(directory)
                if facts.get("type", "").lower() not in ("cdir", "pdir")}

    def directory(self, relative, create=False):
        current = ROOT
        for part in relative.split("/") if relative else []:
            listing = self.entries(current)
            path = current + "/" + part
            if part not in listing:
                if not create:
                    return None
                self.ftp.mkd(path)
            else:
                need(listing[part] == "dir", "Unexpected directory type: " + path)
            current = path
        return current

    def read(self, rel):
        need(self.allow(rel), "FTP path outside allowlist")
        parent, name = posixpath.split(rel)
        directory = self.directory(parent)
        if directory is None:
            return None
        listing = self.entries(directory)
        if name not in listing:
            return None
        need(listing[name] == "file", "Unexpected file type: " + rel)
        out = io.BytesIO()
        self.ftp.retrbinary("RETR " + directory + "/" + name, out.write)
        return out.getvalue()

    def put(self, rel, data):
        need(self.allow(rel), "FTP path outside allowlist")
        parent, name = posixpath.split(rel)
        directory = self.directory(parent, create=True)
        tmp = ".ks-blog-" + uuid.uuid4().hex + ".tmp"
        need(tmp not in self.entries(directory), "Temporary name collision")
        temp_path = directory + "/" + tmp
        try:
            self.ftp.storbinary("STOR " + temp_path, io.BytesIO(data))
            out = io.BytesIO()
            self.ftp.retrbinary("RETR " + temp_path, out.write)
            need(out.getvalue() == data, "FTPS temporary verification failed: " + rel)
            self.ftp.rename(temp_path, directory + "/" + name)
        finally:
            # Only this invocation's own temporary file is ever removed.
            if tmp in self.entries(directory):
                self.ftp.delete(temp_path)


def snapshot(store, rels, fetch=public):
    before = {}
    for rel in rels:
        raw = store.read(rel)
        need(fetch(rel) == raw, "HTTP/FTPS mismatch: " + rel)
        before[rel] = raw
    return before


def transaction(store_factory, fetch, before, stage):
    changed = upload_order(rel for rel in stage if before[rel] != stage[rel])
    if not changed:
        print(f"PASS: all {len(stage)} managed paths already current")
        return []
    attempted = []
    try:
        with store_factory() as store:
            need(snapshot(store, stage, fetch) == before, "Production changed after backup")
            for rel in changed:
                attempted.append(rel)
                store.put(rel, stage[rel])
                need(store.read(rel) == stage[rel], "FTPS verification failed: " + rel)
            need(snapshot(store, stage, fetch) == stage, "Public verification failed")
        print(f"PASS: uploaded {len(changed)} of {len(stage)} paths; all public bytes verified")
        return changed
    except Exception:
        if attempted:
            try:
                with store_factory() as store:
                    for rel in reversed(attempted):
                        if before[rel] is not None and store.read(rel) != before[rel]:
                            store.put(rel, before[rel])
                    for rel in attempted:
                        if before[rel] is not None:
                            need(store.read(rel) == before[rel], "Rollback verification failed: " + rel)
                print("ROLLBACK: existing files restored; files that were new are left unlinked "
                      "(no remote deletes)", file=sys.stderr)
            except Exception:
                print("CRITICAL: rollback could not be verified; inspect production", file=sys.stderr)
        raise


def main():
    import test_kanto_blog_sync
    test_kanto_blog_sync.run()
    if sys.argv[1:] == ["--self-test"]:
        return
    need(model.TOKEN and model.FTP_USER and model.FTP_PASSWORD, "Action token and FTPS secrets required")
    run = select_source()
    if run is None:
        print("::notice::No successful Pages build of the current Kanto main yet; nothing published.")
        return
    print("Using Kanto Pages run", run["id"], "commit", run["head_sha"][:12])
    files = read_source(run)
    post_urls = validate_source(files)
    with Store() as store:
        live_sitemap = store.read(SITEMAP)
        need(live_sitemap is not None and public(SITEMAP) == live_sitemap, "Live sitemap unreadable")
        stage = plan(files, post_urls, live_sitemap)
        missing = missing_assets(stage, public_exists)
        need(not missing, "Pages would load files missing on the live site: " + ", ".join(missing))
        before = snapshot(store, stage)
    transaction(Store, public, before, stage)
    print(f"Blog posts live: {len(post_urls)}")


if __name__ == "__main__":
    main()
