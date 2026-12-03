"""Add only Kanto home-screen app metadata to exact live HTML, never deploy Pages forecasts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import struct
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import kanto_guide_release as g
import kanto_model_sync as m

PAGES = ("index.html",) + g.SPOTS + g.GUIDES + tuple(
    f"{p}/index.html" for p in ("about", "contact", "privacy", "contact/thanks")
) + ("404.html",)
ICONS = tuple(f"app-icons/icon-{size}.png" for size in (180, 192, 512))
NEW = ICONS + ("kanto-app-manifest.json", "app/index.html")
PROTECTED = tuple(m.DATA) + ("styles.css", "app.js", "robots.txt", "sitemap.xml",
                            "favicon.svg", "scroll-effects.css", "scroll-effects.js")
HEAD = (b'<link rel="manifest" href="/kanto-app-manifest.json">'
        b'<link rel="apple-touch-icon" sizes="180x180" href="/app-icons/icon-180.png">')
SOURCE_HEAD = HEAD.replace(b"/kanto-app-manifest.json", b"/kanto.webmanifest")
LINK = '<a href="/app/">アプリとして追加</a>'.encode()
TRUST = re.compile(rb'<nav class="trust-links"[^>]*>(?:(?!</?nav\b)[\s\S])*?</nav>')
g.FILES = NEW + PAGES
g.GUIDES = NEW
g.ASSETS = PROTECTED
g.need(len(PAGES) == 24 and len(set(g.FILES)) == 29 and set(g.FILES).isdisjoint(PROTECTED), "Bad scope")

class AppStore(g.Store):
    def remove_empty(self, directory):
        g.need(directory in (g.ROOT + "/app", g.ROOT + "/app-icons"), "Rollback directory outside app scope")
        g.need(not self.entries(directory), "App rollback directory isn't empty")
        self.ftp.rmd(directory)

def patch(path, page):
    g.need(page is not None and page.count(b"</head>") == 1, "Missing unique head: " + path)
    head, sep, body = page.partition(b"</head>")
    g.need(b'href="/favicon.svg"' in head, "Current tab favicon missing: " + path)
    if HEAD not in head:
        g.need(b'rel="manifest"' not in head and b'rel="apple-touch-icon"' not in head,
               "Existing different app metadata: " + path)
    else:
        g.need(head.count(HEAD) == 1 and head.count(b'rel="manifest"') == 1, "Duplicate app metadata: " + path)
    menus = TRUST.findall(body)
    if path != "404.html":
        g.need(len(menus) == 1, "Live footer layout changed: " + path)
    g.need(body.count(LINK) <= len(menus) <= 1 and (LINK not in body or LINK in menus[0]), "Conflicting install link")
    new_body = body
    if menus and LINK not in menus[0]:
        updated = menus[0].removesuffix(b"</nav>") + LINK + b"</nav>"
        new_body = body.replace(menus[0], updated, 1)
        g.need(new_body.replace(updated, menus[0], 1) == body, "Non-footer HTML changed")
    new_head = head if HEAD in head else head + HEAD + b"\n"
    g.need(new_head == head or new_head.removesuffix(HEAD + b"\n") == head, "Non-app head changed")
    return new_head + sep + new_body

def public(path):
    g.need(path in g.FILES + PROTECTED, "HTTP path outside scope")
    route = "" if path == "index.html" else path.removesuffix("index.html")
    expected = m.TARGET + route
    req = Request(expected + "?kanto_pwa=" + str(time.time_ns()), headers={
        "Cache-Control": "no-cache, no-store", "Accept-Encoding": "identity", "User-Agent": "KantoAppVerification/1.0"})
    try:
        with urlopen(req, timeout=22) as r:
            g.need(r.status == 200 and urlsplit(r.url)._replace(query="", fragment="").geturl() == expected,
                   "Unexpected HTTPS route: " + path)
            ctype = r.headers.get_content_type()
            if path in ICONS:
                g.need(ctype == "image/png", "PNG content type invalid")
            if path == "kanto-app-manifest.json":
                g.need(ctype in ("application/manifest+json", "application/json"),
                       "Manifest content type invalid")
            raw = r.read(1500001)
            g.need(len(raw) <= 1500000, "Response exceeds scope: " + path)
            return raw
    except HTTPError as exc:
        if exc.code == 404 and path in NEW:
            return None
        raise

def validate_new(on_disk):
    manifest = json.loads(on_disk["kanto-app-manifest.json"])
    g.need(manifest["id"] == manifest["scope"] == manifest["start_url"] == "/" and manifest["display"] == "standalone"
           and manifest["name"] == "関東サーファーKS" and manifest["lang"] == "ja", "Manifest scope/name invalid")
    descriptions = [(x["src"], x["sizes"], x["type"]) for x in manifest["icons"]]
    g.need(descriptions == [(f"/app-icons/icon-{n}.png", f"{n}x{n}", "image/png") for n in (192, 512)],
           "Manifest app icons invalid")
    g.need([x["url"] for x in manifest["shortcuts"]] == ["/", "/app/#guides"], "Shortcut scope invalid")
    for size, path in zip((180, 192, 512), ICONS):
        raw = on_disk[path]
        g.need(raw[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", raw[16:24]) == (size, size), "Invalid app icon")
    h = on_disk["app/index.html"]
    g.need(HEAD in h and b'noindex,follow' in h and b'id="guides"' in h and b'<iframe' not in h
           and b'href="/favicon.svg"' in h and 'インターネット接続が必要'.encode() in h
           and all(f'href="/guides/{slug}/"'.encode() in h for slug in m.SLUGS), "Install help missing context")

def unit():
    old = b'<head><link rel="icon" href="/favicon.svg"></head><body>DATA<footer><nav class="trust-links"><a href="/privacy/">Privacy</a></nav></footer></body>'
    new = patch("index.html", old)
    g.need(new.replace(HEAD+b"\n", b"", 1).replace(LINK,b"",1) == old and patch("index.html",new)==new, "Non-additive patch")
    try:
        patch("index.html",old.replace(b"</head>",b'<link rel="manifest" href="/other"></head>'))
    except RuntimeError:
        pass
    else:
        raise RuntimeError("Existing manifest collision accepted")
    print("PASS: exact inverse HTML patch, conflicting metadata rejected, app-only write allowlist")

def live_protected():
    with ThreadPoolExecutor(max_workers=6) as e:
        return dict(zip(PROTECTED, e.map(public, PROTECTED)))

def run(mode):
    unit()
    if mode == "test":
        return
    g.need(m.TOKEN and m.FTP_USER and m.FTP_PASSWORD, "Existing credentials unavailable")
    sha = os.environ["SOURCE_SHA"]
    build = os.environ["SOURCE_RUN"]
    g.need(re.fullmatch(r"[a-f0-9]{40}", sha) and build.isdecimal(), "Invalid source reference")
    def gate():
        g.need(m.api("commits/main")["sha"] == sha, "Kanto main moved")
    gate()
    pr = m.api("pulls/113")
    job = m.api("actions/runs/" + build)
    g.need(pr["merged"] and pr["merge_commit_sha"] == sha and pr["base"]["ref"] == "main"
           and pr["head"]["sha"] == job["head_sha"], "Source run is not reviewed PR")
    g.need(job["event"] == "pull_request" and job["status"] == "completed" and job["conclusion"] == "success"
           and job["path"].split("@")[0] == ".github/workflows/deploy-pages.yml", "Source build not verified")
    g.need(m.api("commits/" + job["head_sha"])["commit"]["tree"]["sha"] == m.api("commits/" + sha)["commit"]["tree"]["sha"],
           "Source tree differs from verified build")
    with m.source_artifact(job) as a:
        stage = {p: m.extract_member(a, "kanto.webmanifest" if p == "kanto-app-manifest.json" else p) for p in NEW}
        stage["app/index.html"] = stage["app/index.html"].replace(SOURCE_HEAD, HEAD, 1)
        source_favicon = m.extract_member(a, "favicon.svg")
        for p in PAGES:
            generated = m.extract_member(a, p)
            g.need(generated.count(SOURCE_HEAD) == 1 and (p == "404.html" or generated.count(LINK) == 1),
                   "Artifact does not confirm scope: " + p)
    validate_new(stage)
    protected = live_protected()
    g.need(protected["favicon.svg"] == source_favicon, "Tab favicon differs from validated site")
    with AppStore() as store:
        before = g.snapshot(store, public)
    for p in NEW:
        g.need(before[p] is None or before[p] == stage[p], "Existing different app resource: " + p)
    for p in PAGES:
        stage[p] = patch(p, before[p])
    g.record(Path(os.environ["RUNNER_TEMP"]) / "kanto-pwa-release", before, stage)
    print("PASS preflight: 24 existing pages, five app-only files, 17 protected assets captured; exact HTTPS/FTPS before-match", flush=True)
    if mode == "preflight":
        return
    def guarded():
        gate()
        g.need(live_protected() == protected, "Protected bytes changed during release")
    g.transaction(AppStore, public, before, stage, guarded)
    g.need(live_protected() == protected, "Protected bytes changed after release")
    print("PASS live: 29 app-scoped files verified; data, CSS, favicon and search settings unchanged.", flush=True)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("test", "preflight", "publish"))
    run(parser.parse_args().mode)
