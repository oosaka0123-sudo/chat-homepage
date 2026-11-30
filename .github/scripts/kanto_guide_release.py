#!/usr/bin/env python3
"""Initial Kanto guide release. Manual only; dry run by default.
The same Actions concurrency lock as existing Kanto publishers is mandatory.
Never replace forecast data or shared assets; updates require exact prior guide bytes.
"""
import argparse
import ftplib
import hashlib
import io
import json
import os
from pathlib import Path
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

import kanto_model_sync as model

BASE = model.TARGET
SLUGS = tuple(model.SLUGS)
SPOTS = tuple(f"spots/{s}/index.html" for s in SLUGS)
GUIDES = tuple(f"guides/{s}/index.html" for s in SLUGS)
FILES = GUIDES + SPOTS + ("sitemap.xml",)
ORIGINAL_URLS = {BASE, *(BASE + f"spots/{s}/" for s in SLUGS),
                 *(BASE + x + "/" for x in ("about", "contact", "privacy"))}
GUIDE_URLS = {BASE + f"guides/{s}/" for s in SLUGS}
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
NAV = re.compile(rb'<nav class="spot-guide-link"[^>]*>(?:(?!</?nav\b)[\s\S])*?</nav>')
ASSETS = ("styles.css", "app.js")
ROOT = "/kanto"

def need(condition, message):
    if not condition:
        raise RuntimeError(message)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def urls(data):
    root = ET.fromstring(data)
    need(root.tag == NS + "urlset", "Invalid sitemap root")
    values = [x.findtext(NS + "loc") for x in root.findall(NS + "url")]
    need(len(values) == len(set(values)) and all(values), "Duplicate or empty sitemap URL")
    return values

def guide_link(source, slug):
    matches = NAV.findall(source)
    need(len(matches) == 1 and source.count(b'spot-guide-link') == 1,
         "Expected one source guide link: " + slug)
    nav = matches[0]
    need((f'href="../../guides/{slug}/"').encode() in nav, "Wrong source guide URL")
    return nav

def patch_spot(live, source, slug):
    nav = guide_link(source, slug)
    need(live.count(b"</main>") == 1 and b"data-forecast" in live and
         b'id="daily-forecast"' in live and
         0 <= live.find(b'id="daily-forecast"') < live.find(b'-access-map"') < live.index(b"</main>"),
         "Unexpected existing spot page: " + slug)
    if b"spot-guide-link" in live:
        need(NAV.findall(live) == [nav] and live.count(b"spot-guide-link") == 1,
             "Existing different guide link: " + slug)
        return live
    insert = nav + b"\n"
    out = live.replace(b"</main>", insert + b"</main>", 1)
    need(out.replace(insert, b"", 1) == live, "Spot preservation failed")
    return out

def patch_sitemap(live, source):
    before = urls(live)
    need(ORIGINAL_URLS <= set(before) <= ORIGINAL_URLS | GUIDE_URLS, "Unexpected live sitemap")
    need(set(urls(source)) == ORIGINAL_URLS | GUIDE_URLS, "Unexpected source sitemap")
    additions = [BASE + f"guides/{s}/" for s in SLUGS if BASE + f"guides/{s}/" not in before]
    if not additions:
        return live
    need(live.count(b"</urlset>") == 1, "Sitemap closing tag not unique")
    extra = b"".join(b"  <url><loc>" + u.encode() + b"</loc></url>\n" for u in additions)
    out = live.replace(b"</urlset>", extra + b"</urlset>", 1)
    need(urls(out) == before + additions and out.replace(extra, b"", 1) == live,
         "Sitemap preservation failed")
    return out

def plan(source, before, previous=None):
    need(set(source) == set(before) == set(FILES), "Release allowlist mismatch")
    if previous is not None:
        need(set(previous) == set(FILES), "Prior artifact allowlist mismatch")
    stage = {}
    for slug, guide, spot in zip(SLUGS, GUIDES, SPOTS):
        page = source[guide]
        canon = f'<link rel="canonical" href="{BASE}guides/{slug}/">'.encode()
        need(canon in page and b'id="ks-guide-styles"' in page and
             b'content="index,follow"' in page and b'ks-guide-emergency' in page and
             f'href="../../spots/{slug}/"'.encode() in page,
             "Invalid reviewed guide: " + slug)
        allowed = (None, page) if previous is None else (previous[guide], page)
        need(before[guide] in allowed, "Existing different guide: " + slug)
        stage[guide] = page
        need(before[spot] is not None, "Missing existing spot")
        stage[spot] = patch_spot(before[spot], source[spot], slug)
    need(before["sitemap.xml"] is not None, "Missing existing sitemap")
    stage["sitemap.xml"] = patch_sitemap(before["sitemap.xml"], source["sitemap.xml"])
    if previous is not None:
        need(all(stage[rel] == before[rel] for rel in SPOTS + ("sitemap.xml",)),
             "Update mode may modify guide pages only")
    return stage

def public(rel):
    need(rel in FILES or rel in ASSETS, "HTTP path outside allowlist")
    route = rel.removesuffix("index.html") if rel.endswith("/index.html") else rel
    expected = BASE + route
    url = expected + "?ks_guide_release=" + str(time.time_ns())
    req = urllib.request.Request(url, headers={
        "User-Agent": "KS-guide-release/1.0", "Cache-Control": "no-cache, no-store",
        "Pragma": "no-cache", "Accept-Encoding": "identity"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                need(response.status == 200 and
                     urllib.parse.urlsplit(response.url)._replace(query="", fragment="").geturl() == expected,
                     "Unexpected public response: " + rel)
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and rel in GUIDES:
                return None
            if exc.code < 500 or attempt == 2:
                raise RuntimeError("HTTP " + str(exc.code) + ": " + rel) from None
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise RuntimeError("HTTP connection failed: " + rel) from None
        time.sleep(2 * (attempt + 1))

class Store:
    def __enter__(self):
        # Explicit FTPS, certificate verification and encrypted data channel.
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
        # A listing failure is never treated as absence. MLSD must succeed.
        return {name: facts.get("type", "").lower() for name, facts in self.ftp.mlsd(directory)
                if facts.get("type", "").lower() not in ("cdir", "pdir")}
    def directory(self, relative, create=False, made=None):
        current = ROOT
        for part in relative.split("/") if relative else []:
            listing = self.entries(current)
            path = current + "/" + part
            if part not in listing:
                if not create:
                    return None
                self.ftp.mkd(path)
                made.append(path)
            else:
                need(listing[part] == "dir", "Unexpected directory type: " + path)
            current = path
        return current
    def read(self, rel):
        need(rel in FILES, "FTP path outside allowlist")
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
    def put(self, rel, data, made):
        need(rel in FILES, "FTP path outside allowlist")
        parent, name = posixpath.split(rel)
        directory = self.directory(parent, create=True, made=made)
        # Stage same-directory file and rename; do not delete old destination to make rename work.
        tmp = ".ks-guide-" + uuid.uuid4().hex + ".tmp"
        need(tmp not in self.entries(directory), "Temporary name collision")
        temp_path = directory + "/" + tmp
        try:
            self.ftp.storbinary("STOR " + temp_path, io.BytesIO(data))
            out = io.BytesIO()
            self.ftp.retrbinary("RETR " + temp_path, out.write)
            need(out.getvalue() == data, "FTPS temporary verification failed: " + rel)
            self.ftp.rename(temp_path, directory + "/" + name)
        finally:
            # Only remove the exact temporary file created by this invocation, if present.
            if tmp in self.entries(directory):
                self.ftp.delete(temp_path)
    def remove_new(self, rel):
        need(rel in GUIDES, "Only a newly created guide may be removed on rollback")
        self.ftp.delete(ROOT + "/" + rel)
    def remove_empty(self, path):
        need(path == ROOT + "/guides" or path in {ROOT + "/guides/" + s for s in SLUGS},
             "Directory outside guide rollback scope")
        need(not self.entries(path), "Rollback directory not empty")
        self.ftp.rmd(path)

def snapshot(store, fetch=public):
    before = {}
    for rel in FILES:
        raw = store.read(rel)
        need(raw is not None or rel in GUIDES, "Existing file missing: " + rel)
        need(fetch(rel) == raw, "HTTP/FTPS mismatch: " + rel)
        before[rel] = raw
    return before

def check_assets(expected, fetch=public):
    for rel, digest in expected.items():
        need(re.fullmatch(r"[0-9a-f]{64}", digest) and sha(fetch(rel)) == digest,
             "Live asset differs from browser-tested bytes: " + rel)

def transaction(store_factory, fetch, before, stage, gate):
    changed = [rel for rel in FILES if before[rel] != stage[rel]]
    if not changed:
        print("PASS: all 19 paths already equal approved release")
        return
    attempted, made = [], []
    try:
        with store_factory() as store:
            need(snapshot(store, fetch) == before, "Production changed after backup")
            gate()
            for rel in changed:
                attempted.append(rel)
                store.put(rel, stage[rel], made)
                need(store.read(rel) == stage[rel], "FTPS verification failed: " + rel)
            need(snapshot(store, fetch) == stage, "Public verification failed")
            gate()
        print("PASS: all 19 public and FTPS paths byte-identical to verified stage")
    except Exception:
        if attempted or made:
            try:
                with store_factory() as store:
                    for rel in reversed(attempted):
                        current = store.read(rel)
                        if current == before[rel]:
                            continue
                        need(current == stage[rel], "Unexpected concurrent bytes during rollback: " + rel)
                        if before[rel] is None:
                            store.remove_new(rel)
                        else:
                            store.put(rel, before[rel], made)
                    for directory in reversed(made):
                        store.remove_empty(directory)
                    need(snapshot(store, fetch) == before, "Rollback verification failed")
                print("ROLLBACK: verified exact pre-release state; new files only removed if previously absent",
                      file=sys.stderr)
            except Exception:
                print("CRITICAL: rollback could not be verified; inspect production", file=sys.stderr)
        raise

def source_for(run_id, expected_sha, publish, historical=False):
    need(re.fullmatch(r"[1-9][0-9]{5,19}", run_id), "Invalid run ID")
    need(re.fullmatch(r"[0-9a-f]{40}", expected_sha), "Invalid expected SHA")
    r = model.api("actions/runs/" + run_id)
    need(r["head_sha"] == expected_sha and r["conclusion"] == "success" and
         r["status"] == "completed" and r["path"].split("@")[0] == ".github/workflows/deploy-pages.yml",
         "Not an exact successful Kanto Pages run")
    if historical:
        need(r['head_branch'] == 'main' and r['event'] != 'pull_request', 'Prior run must be a successful main build')
    elif publish:
        need(r["head_branch"] == "main" and r["event"] != "pull_request" and
             model.api("commits/main")["sha"] == expected_sha, "Publish requires current exact main")
    elif r["event"] == "pull_request":
        pr = model.api("pulls/88")
        need(pr["state"] == "open" and pr["head"]["sha"] == expected_sha and
             pr["base"]["sha"] == model.api("commits/main")["sha"], "Dry-run PR is not current")
    else:
        need(r["head_branch"] == "main" and model.api("commits/main")["sha"] == expected_sha,
             "Dry-run main is not current")
    with model.source_artifact(r) as archive:
        return {rel: model.extract_member(archive, rel) for rel in FILES}

def record(root, before, stage):
    root.mkdir(parents=True, exist_ok=False)
    entries = []
    for rel in FILES:
        old = before[rel]
        if old is not None:
            p = root / "backup" / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(old)
        p = root / "stage" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(stage[rel])
        entries.append({"path": rel, "before_sha256": None if old is None else sha(old),
                        "stage_sha256": sha(stage[rel]), "changed": old != stage[rel]})
    (root / "manifest.json").write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run-id", required=True)
    p.add_argument("--sha", required=True)
    p.add_argument("--styles-sha", required=True)
    p.add_argument("--app-sha", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--publish", action="store_true")
    p.add_argument("--previous-run", default="")
    p.add_argument("--previous-sha", default="")
    args = p.parse_args()
    need(model.TOKEN and model.FTP_USER and model.FTP_PASSWORD, "Existing credentials unavailable")
    source = source_for(args.run_id, args.sha, args.publish)
    assets = {"styles.css": args.styles_sha, "app.js": args.app_sha}
    check_assets(assets)
    with Store() as store:
        before = snapshot(store)
    need(bool(args.previous_run) == bool(args.previous_sha), "Both prior run and SHA required")
    previous = source_for(args.previous_run, args.previous_sha, False, historical=True) if args.previous_run else None
    stage = plan(source, before, previous)
    record(Path(args.out), before, stage)
    print("PASS: 19-path allowlist, source, live/FTPS snapshot and browser-tested asset hashes")
    if not args.publish:
        print("DRY RUN: zero FTPS writes")
        return
    def gate():
        check_assets(assets)
        need(model.api("commits/main")["sha"] == args.sha, "Main moved during release")
    transaction(Store, public, before, stage, gate)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # Do not print FTP server responses (which may contain account-specific paths).
        if isinstance(e, RuntimeError):
            print("FAIL:", str(e), file=sys.stderr)
        else:
            print("FAIL:", type(e).__name__, file=sys.stderr)
        sys.exit(1)
