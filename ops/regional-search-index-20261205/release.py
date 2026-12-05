"""One-region, exact-allowlist search metadata release; no DNS, app, or data writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
import ftplib
import hashlib
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import re
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4
import xml.etree.ElementTree as ET


KY = "kizakihama okuragahama keya aoshima eguchihama koigaura kanegahama hitotsuba hatsu ikuragahama mitoma tategami umegahama".split()
TH = "misawa momoishi shichiri-nagahama taneichi namiita koizumi shobutahama sendai-shinko kitaizumi iwasawa yotsukura miyazawa nishime miyanoura yunohama".split()
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
PROOF = "google10b52f5d3ce8d9fd.html"
PROOF_BYTES = b"google-site-verification: google10b52f5d3ce8d9fd.html"
SITEMAP = "sitemap.xml"
ROBOTS = "robots.txt"
LIMIT = 2_000_000
MISSING = "/__ks_index_scope_probe__"
ALIAS = re.compile(r"(?:[a-z0-9-]+/)*[a-z0-9][a-z0-9._-]*")
ASSETPATH = re.compile(r"/(?:assets|css|js|img|images)/[A-Za-z0-9_./-]+\.(?:css|js|mjs|png|jpg|jpeg|svg|webp|avif|woff|woff2|mp4|ico)")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


@dataclass(frozen=True)
class Site:
    name: str
    paths: tuple[str, ...]
    protected: tuple[str, ...]
    old_rule: bytes

    @property
    def origin(self):
        return "https://" + self.name + ".rss7.net"

    @property
    def root(self):
        return "/" + self.name

    @property
    def html(self):
        return {route[1:] + "index.html": route for route in self.paths}

    @property
    def mutable(self):
        return {*self.html, ROBOTS, PROOF}


SITES = {
    "kyushu": Site("kyushu", ("/", *(f"/spots/{s}/" for s in KY), "/guide/",
                              *(f"/guide/{s}/" for s in KY)), ("/app/",), b"User-agent: *\nDisallow: /"),
    "tohoku": Site("tohoku", ("/", *(f"/spots/{s}/" for s in TH)),
                   ("/ts-install.html",), b"User-agent: *\nAllow: /"),
}


class Head(HTMLParser):
    def __init__(self, raw):
        super().__init__(convert_charrefs=False)
        self.active = False
        self.count = self.ends = 0
        self.robots = []
        self.canonical = []
        self.assets = set()
        self.feed(raw.decode("utf-8"))
        self.close()

    def handle_starttag(self, tag, attributes):
        attrs = {k: (v or "") for k, v in attributes}
        if tag == "head":
            self.active = True
            self.count += 1
        if self.active and tag == "meta":
            if attrs.get("name", "").lower() in {"robots", "googlebot", "bingbot"}:
                self.robots.append((attrs["name"].lower(), set(re.findall(r"[a-z]+", attrs.get("content", "").lower())),
                                    self.get_starttag_text(), self.getpos()))
        if tag == "link":
            rel = set(attrs.get("rel", "").lower().split())
            if self.active and "canonical" in rel:
                self.canonical.append(attrs.get("href"))
            if rel & {"stylesheet", "preload", "modulepreload", "icon"}:
                self.asset(attrs.get("href", ""))
        if tag in {"script", "img", "video", "source"}:
            self.asset(attrs.get("src", ""))
            self.asset(attrs.get("poster", ""))

    def handle_endtag(self, tag):
        if tag == "head":
            self.active = False
            self.ends += 1

    def asset(self, value):
        try:
            u = urlsplit(value)
        except ValueError:
            return
        if (not u.scheme and not u.netloc and ASSETPATH.fullmatch(u.path)
                and ".." not in u.path.split("/") and "//" not in u.path):
            self.assets.add(u.path + ("?" + u.query if re.fullmatch(r"[a-zA-Z0-9=&_.-]+", u.query) else ""))


def rewrite(raw, url):
    parser = Head(raw)
    need(parser.count == parser.ends == 1, "Unexpected HTML head: " + url)
    need(parser.canonical == [] and len(parser.robots) == 1, "Existing metadata differs: " + url)
    name, content, tag, (line, col) = parser.robots[0]
    need(name == "robots" and content == {"noindex", "nofollow"}, "Unexpected robots metadata: " + url)
    string = raw.decode("utf-8")
    offset = sum(len(l) + 1 for l in string.split("\n")[:line - 1]) + col
    need(string[offset:offset + len(tag)] == tag and string.count(tag) == 1, "Robots metadata is not unique: " + url)
    new_tag = '<meta name="robots" content="index,follow"><link rel="canonical" href="' + url + '">'
    updated = (string[:offset] + new_tag + string[offset + len(tag):]).encode("utf-8")
    out = Head(updated)
    need(out.canonical == [url] and len(out.robots) == 1 and out.robots[0][:2] == ("robots", {"index", "follow"}),
         "Canonical/robots validation failed: " + url)
    need(updated.replace(new_tag.encode(), tag.encode(), 1) == raw, "Unrelated HTML bytes changed: " + url)
    return updated, parser.assets


KYUSHU_PUBLIC_FOOTER = "KYUSHU SURFER KS".encode()
KYUSHU_PREVIEW_FOOTER = "KYUSHU SURFER KS · 開発プレビュー".encode()
KYUSHU_PREVIEW_NOTICE = "現在は開発プレビューです。".encode()
KYUSHU_PREVIEW_WORDS = "開発プレビュー".encode()


def open_kyushu_public_copy(raw, path):
    need(raw.count(KYUSHU_PREVIEW_FOOTER) <= 1 and raw.count(KYUSHU_PREVIEW_NOTICE) <= 1,
         "Duplicate preview label: " + path)
    out = raw.replace(KYUSHU_PREVIEW_FOOTER, KYUSHU_PUBLIC_FOOTER, 1)
    out = out.replace(KYUSHU_PREVIEW_NOTICE, b"", 1)
    need(KYUSHU_PREVIEW_WORDS not in out, "Unreviewed preview copy: " + path)
    return out


def make_robots(site, original, assets):
    need(original.replace(b"\r\n", b"\n").strip() == site.old_rule, "Existing robots.txt policy changed")
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    more = []
    if site.name == "kyushu":
        # Every allowance is exact; site-wide refusal remains the fallback.
        more += ["Allow: " + path + "$" for path in (*site.paths, "/" + SITEMAP, "/" + PROOF, *sorted(assets))]
    more += ["Sitemap: " + site.origin + "/" + SITEMAP]
    return original.rstrip(b"\r\n") + newline + newline.join(x.encode("ascii") for x in more) + newline


def validate_sitemap(site, content):
    need(b"<!" not in content, "Unexpected declaration in sitemap")
    root = ET.fromstring(content)
    expected = [site.origin + p for p in site.paths]
    count = 28 if site.name == "kyushu" else 16
    need(root.tag == NS + "urlset" and len(root) == count and len(set(expected)) == count,
         "Sitemap count/scope changed")
    need(all(e.tag == NS + "url" and len(e.findall(NS + "loc")) == 1 for e in root),
         "Unexpected sitemap entries")
    need([e.find(NS + "loc").text for e in root] == expected, "Live sitemap URLs must match the exact allowlist")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class Response:
    status: int
    mime: str
    robots: tuple[str, ...]
    body: bytes


def public(site, path):
    url = site.origin + path
    # Unique cache buster and no redirects; each path was already validated against exact allowlists.
    request = Request(url + "?ks-index-check=" + uuid4().hex, headers={
        "User-Agent": "KSSearchRelease/1.0", "Cache-Control": "no-cache", "Accept-Encoding": "identity",
    })
    for attempt in range(3):
        try:
            with build_opener(NoRedirect).open(request, timeout=17) as r:
                need(r.geturl().split("?", 1)[0] == url, "Wrong public destination: " + path)
                raw = r.read(LIMIT + 1)
                need(len(raw) <= LIMIT, "HTTP response exceeds limit: " + path)
                return Response(r.status, r.headers.get_content_type(), tuple(r.headers.get_all("X-Robots-Tag", [])), raw)
        except HTTPError as e:
            with e:
                return Response(e.code, e.headers.get_content_type(), (), b"")
        except (TimeoutError, URLError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)


def good(response, mimes, path):
    need(response.status == 200 and response.mime in mimes and not response.robots,
         "Unexpected status, MIME or X-Robots-Tag: " + path)
    return response.body


def fetch_site(site, get):
    paths = (*site.paths, "/" + ROBOTS, "/" + SITEMAP, "/" + PROOF, *site.protected, MISSING)
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(paths, pool.map(get, paths)))


def make_plan(site, https, remote):
    xml = good(https["/" + SITEMAP], {"application/xml", "text/xml"}, SITEMAP)
    validate_sitemap(site, xml)
    need(remote.read(SITEMAP) == xml, "FTPS/HTTPS sitemap mismatch")
    old_robots = good(https["/" + ROBOTS], {"text/plain"}, ROBOTS)
    need(remote.read(ROBOTS) == old_robots, "FTPS/HTTPS robots.txt mismatch")
    originals, updates, assets = {}, {}, set()
    for name, path in site.html.items():
        raw = good(https[path], {"text/html"}, path)
        need(remote.read(name) == raw, "FTPS/HTTPS page differs: " + path)
        originals[name] = raw
        updates[name], direct = rewrite(raw, site.origin + path)
        if site.name == "kyushu":
            updates[name] = open_kyushu_public_copy(updates[name], path)
        assets.update(direct)
    for path in site.protected:
        data = https[path]
        need(data.status == 200 and data.mime == "text/html" and
             any("noindex" in words for _, words, _, _ in Head(data.body).robots),
             "Protected app indexing guard differs: " + path)
    expected = remote.read(PROOF, optional=True)
    proof_status = https["/" + PROOF]
    if expected is None:
        need(proof_status.status in {404, 500}, "Public Google proof already exists or is not verifiably absent")
        originals[PROOF] = None
        updates[PROOF] = PROOF_BYTES
    else:
        need(expected == PROOF_BYTES and proof_status.status == 200 and proof_status.body == expected and
             not proof_status.robots, "Unexpected existing Google proof; no overwrite allowed")
    need(https[MISSING].status in {404, 410, 500}, "Missing-route behavior unexpectedly changed")
    # Robots changes go last. Until then Kyushu's old crawl exclusion still applies.
    originals[ROBOTS] = old_robots
    updates[ROBOTS] = make_robots(site, old_robots, assets)
    return originals, updates


def digest(site, https, originals, updates):
    checksum = lambda value: hashlib.sha256(value).hexdigest() if value is not None else None
    fields = {
        "site": site.name,
        "originals": {key: checksum(value) for key, value in originals.items()},
        "updates": {key: checksum(value) for key, value in updates.items()},
        "protected": {p: [https[p].status, https[p].mime, https[p].robots, checksum(https[p].body)]
                      for p in ("/" + SITEMAP, *site.protected, MISSING)},
    }
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Remote:
    def __init__(self, ftp, site):
        self.ftp, self.site = ftp, site
        need(ftp.pwd().rstrip("/") == site.root, "Unexpected FTPS docroot")

    def split(self, name):
        need(isinstance(name, str) and ALIAS.fullmatch(name) and ".." not in name.split("/"),
             "Invalid relative FTPS path")
        directory, _, filename = name.rpartition("/")
        return directory, filename

    def cwd(self, directory):
        target = self.site.root + ("/" + directory if directory else "")
        self.ftp.cwd(target)
        need(self.ftp.pwd().rstrip("/") == target, "Unexpected FTPS subdirectory")

    def read(self, name, optional=False):
        directory, filename = self.split(name)
        self.cwd(directory)
        field = dict(self.ftp.mlsd()).get(filename)
        if field is None and optional:
            return None
        need(field is not None and field.get("type") == "file", "Nonregular or missing FTPS file: " + name)
        out = io.BytesIO()
        def sink(chunk):
            need(out.tell() + len(chunk) <= LIMIT, "FTPS file exceeds size limit: " + name)
            out.write(chunk)
        self.ftp.retrbinary("RETR " + filename, sink)
        return out.getvalue()

    def stage_name(self, target):
        need(target in self.site.mutable, "Not an approved FTPS target: " + target)
        directory, _ = self.split(target)
        return (directory + "/" if directory else "") + ("ksindex-" + uuid4().hex + ".ksstage")

    def stage(self, stage, content):
        directory, filename = self.split(stage)
        need(re.fullmatch(r"ksindex-[0-9a-f]{32}\.ksstage", filename) is not None, "Invalid staging path")
        need(self.read(stage, optional=True) is None, "Unexpected stage collision")
        self.cwd(directory)
        self.ftp.storbinary("STOR " + filename, io.BytesIO(content))
        need(self.read(stage) == content, "Staging readback differs")

    def replace(self, stage, target):
        need(target in self.site.mutable, "Not an approved FTPS target")
        directory, filename = self.split(target)
        stage_dir, stage_file = self.split(stage)
        need(stage_dir == directory and re.fullmatch(r"ksindex-[0-9a-f]{32}\.ksstage", stage_file) is not None,
             "Not a same-directory stage")
        self.cwd(directory)
        self.ftp.rename(stage_file, filename)

    def cleanup(self, name, allow_added_proof=False):
        directory, filename = self.split(name)
        need(re.fullmatch(r"ksindex-[0-9a-f]{32}\.ksstage", filename) is not None or
             (allow_added_proof and name == PROOF), "Refusing FTPS deletion outside owned stages/added proof")
        if self.read(name, optional=True) is not None:
            self.cwd(directory)
            self.ftp.delete(filename)
            need(self.read(name, optional=True) is None, "FTPS cleanup not verified: " + name)


@contextmanager
def connect(site):
    need(os.environ.get("CONFIRM_SITE") == site.name + ".rss7.net", "Exact target confirmation missing")
    user, password = os.environ.get("REGIONAL_FTP_USER"), os.environ.get("REGIONAL_FTP_PASSWORD")
    need(user and password, "Approved regional FTPS credential binding missing")
    ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=18)
    try:
        ftp.connect("ftp.lolipop.jp", 21)
        ftp.login(user, password)
        ftp.prot_p()
        ftp.cwd(site.root)
        yield Remote(ftp, site)
    finally:
        ftp.close()


def backup_to(folder, site, before, originals, fingerprint):
    folder.mkdir(parents=True, exist_ok=False)
    for name, body in originals.items():
        if body is not None:
            file = folder / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(body)
    (folder / SITEMAP).write_bytes(before["/" + SITEMAP].body)
    (folder / "manifest.json").write_text(json.dumps({
        "site": site.name, "fingerprint": fingerprint,
        "originally_absent": [name for name, body in originals.items() if body is None],
    }, indent=2) + "\n")


def verify_public(site, get, before, updates):
    after = fetch_site(site, get)
    need(after["/" + SITEMAP] == before["/" + SITEMAP], "Public sitemap changed unexpectedly")
    for path in (*site.protected, MISSING):
        need(after[path] == before[path], "Protected route changed: " + path)
    for name, path in site.html.items():
        need(good(after[path], {"text/html"}, path) == updates[name], "Public page readback differs: " + path)
        head = Head(after[path].body)
        need(head.canonical == [site.origin + path] and all("noindex" not in a[1] for a in head.robots),
             "Public index controls differ: " + path)
    need(good(after["/" + ROBOTS], {"text/plain"}, ROBOTS) == updates[ROBOTS], "Public robots readback differs")
    r = after["/" + PROOF]
    need(r.status == 200 and r.body == PROOF_BYTES and not r.robots, "Public Google proof readback differs")


def restore(site, factory, get, before, originals, updates, stages, attempted):
    rollback_errors = []
    with factory(site) as r:
        for name in reversed(attempted):
            try:
                actual = r.read(name, optional=originals[name] is None)
                if actual == originals[name]:
                    continue
                need(actual == updates[name] and r.read(stages[name], optional=True) is None,
                     "Concurrent/non-owned file; not overwriting it: " + name)
                if originals[name] is None:
                    r.cleanup(name, allow_added_proof=True)
                else:
                    staged = r.stage_name(name)
                    try:
                        r.stage(staged, originals[name])
                        need(r.read(name) == updates[name], "Concurrent drift before restore: " + name)
                        r.replace(staged, name)
                    finally:
                        r.cleanup(staged)
                need(r.read(name, optional=originals[name] is None) == originals[name], "Rollback readback differs: " + name)
            except Exception as exc:
                rollback_errors.append(f"{name}: {type(exc).__name__}")
        for path in stages.values():
            try:
                r.cleanup(path)
            except Exception as exc:
                rollback_errors.append(f"staging: {type(exc).__name__}")
    need(not rollback_errors, "ROLLBACK INCOMPLETE, inspect backup: " + "; ".join(rollback_errors))
    if attempted:
        after = fetch_site(site, get)
        need(after == before, "Rollback did not reproduce exact HTTPS snapshot; investigate")
    print("Rollback verified: originals and protected responses preserved.", flush=True)


def run(site, mode, approved, folder, factory=connect, getter=public):
    get = lambda path: getter(site, path)
    before = fetch_site(site, get)
    with factory(site) as r:
        originals, updates = make_plan(site, before, r)
        fingerprint = digest(site, before, originals, updates)
        print(f"PREFLIGHT OK {site.name}: {len(site.paths)} HTML routes, exact FTP/HTTPS, "
              f"existing missing-route HTTP {before[MISSING].status}", flush=True)
        print(f"RELEASE_FINGERPRINT={fingerprint}", flush=True)
        if mode == "preflight":
            return fingerprint
        need(re.fullmatch(r"[a-f0-9]{64}", approved or "") and approved == fingerprint,
             "Exact preflight fingerprint required; concurrent drift causes no writes")
        backup_to(folder, site, before, originals, fingerprint)
        stages, attempted = {}, []
        try:
            for name, body in updates.items():
                stage = r.stage_name(name)
                stages[name] = stage
                r.stage(stage, body)
            # Confirm all files still match preflight before the first irreversible rename.
            for name, expected in originals.items():
                need(r.read(name, optional=expected is None) == expected, "FTPS changed before release: " + name)
            need(r.read(SITEMAP) == before["/" + SITEMAP].body, "FTPS sitemap changed before release")
            for name, body in updates.items():
                need(r.read(name, optional=originals[name] is None) == originals[name], "FTPS changed before rename: " + name)
                attempted.append(name)
                r.replace(stages[name], name)
                need(r.read(name) == body, "FTPS publish readback differs: " + name)
            for attempt in range(3):
                try:
                    verify_public(site, get, before, updates)
                    break
                except (ValueError, TimeoutError, URLError):
                    if attempt == 2:
                        raise
                    time.sleep(2 ** attempt)
            scope = "metadata and exact preview labels" if site.name == "kyushu" else "metadata only"
            print(f"PUBLISH OK {site.name}: {len(site.paths)} exact routes ({scope}); "
                  "sitemap, protected routes and Google proof verified.", flush=True)
        except Exception:
            restore(site, factory, get, before, originals, updates, stages, attempted)
            raise
        return fingerprint


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("site", choices=tuple(SITES))
    p.add_argument("mode", choices=("preflight", "publish"))
    p.add_argument("--approved", default="")
    p.add_argument("--backup", type=Path, default=Path("regional-index-backup"))
    args = p.parse_args()
    run(SITES[args.site], args.mode, args.approved, args.backup)
