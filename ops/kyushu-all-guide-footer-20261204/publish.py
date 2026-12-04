"""Add the 13 direct guide links to each existing public Kyushu footer."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import importlib.util
import io
import json
import os
from pathlib import Path, PurePosixPath
import ssl
from uuid import uuid4

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("kyushu_base", HERE.parent / "kyushu-surf-guide-20261203" / "publish.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
check = base.check
TARGETS = set(base.NAV) | base.GUIDES | {f"{s}/index.html" for s in ("about", "privacy", "contact", "contact/thanks", "app")}
KEEP = {"robots.txt", "assets/app.js", "assets/base.css", "assets/kyushu.css", "assets/ks-guide.css",
        "assets/ks-logo-20261202.png", "assets/ks-favicon-20261202.svg",
        "assets/ks-scroll-20261202.js", "assets/ks-scroll-20261202.css", "kyushu-app-manifest.json"} | {
        f"assets/ks-app-{n}.png" for n in (180, 192, 512)}
base.ROUTES = TARGETS
FOOT = b'<nav class="legal">'
LINK = '<a href="/guide/">サーフガイド</a>'.encode("utf-8")
APP = 'アプリとして追加'.encode("utf-8")
GRID = b'<nav class="footer-spot-grid">'
GUIDE_GRID = b'<nav class="footer-spot-grid" aria-label="' + '各ポイントのサーフガイド'.encode() + b'">'
import re
from urllib.parse import urljoin

def patch(path, raw):
    check(path in TARGETS and raw.count(b"<footer ") == 1 and raw.count(b"</footer>") == 1 and
          base.NOINDEX in raw and b'kyushu-app-manifest.json' in raw,
          "Unexpected current HTML: " + path)
    prefix, footer = raw.split(b"<footer ", 1)
    footer, suffix = footer.split(b"</footer>", 1)
    check(footer.count(FOOT) == 1 and footer.count(GRID) == 1, "Unexpected footer: " + path)
    _, legal = footer.split(FOOT, 1)
    legal = legal.split(b"</nav>", 1)[0]
    check(APP in legal and LINK in legal, "Missing existing legal footer links: " + path)
    existing = footer.split(GRID, 1)[1].split(b"</nav>", 1)[0]
    items = re.findall(rb'<a href="([^"]+)"(?: aria-current="page")?>([^<]+)</a>', existing)
    check(len(items) == 13, "Unexpected forecast footer links: " + path)
    urls = [urljoin(base.HOME + base.route(path), href.decode()) for href, _ in items]
    check(urls == [base.HOME + "spots/" + slug + "/" for slug in base.SPOTS], "Unexpected forecast link target: " + path)
    block = (b'<div class="footer-spot-nav"><strong>' + '九州13ポイント サーフガイド'.encode() +
        b'</strong>' + GUIDE_GRID + b''.join(b'<a href="/guide/' + slug.encode() + b'/">' + label + b'</a>' for slug, (_,label) in zip(base.SPOTS,items)) + b'</nav></div>')
    if footer.count(block) == 1:
        return raw
    check(GUIDE_GRID not in footer, "Existing guide grid conflict: " + path)
    updated = footer.replace(FOOT, block + FOOT, 1)
    check(updated.replace(block, b'', 1) == footer, "Non-additive difference: " + path)
    return prefix + b"<footer " + updated + b"</footer>" + suffix

def clean_stage(ftp, stage, owned):
    check(stage in owned, "Refusing to remove a staging file not owned by this run")
    if base.find(ftp, stage) is not None:
        ftp.delete(PurePosixPath(stage).name)
    check(base.find(ftp, stage) is None, "Staging cleanup not verified: " + stage)
    owned.remove(stage)

def store(ftp, path, data, owned):
    check(path in TARGETS, "Write not allowlisted")
    stage = f"{path}.{uuid4().hex}.ksguide-stage"
    name, stage_name = PurePosixPath(path).name, PurePosixPath(stage).name
    check(base.find(ftp, stage) is None, "Existing staging file: " + stage)
    owned.add(stage)
    ftp.storbinary("STOR " + stage_name, io.BytesIO(data))
    check(base.read(ftp, stage) == data, "Staged bytes mismatch: " + path)
    ftp.rename(stage_name, name)
    check(base.read(ftp, path) == data, "FTPS byte check failed: " + path)
    clean_stage(ftp, stage, owned)

def snapshot(paths):
    ordered = sorted(paths)
    with ThreadPoolExecutor(max_workers=6) as workers:
        return dict(zip(ordered, workers.map(base.public, ordered)))
def forecasts():
    for path, raw in snapshot({f"data/{s}.json" for s in base.SPOTS}).items():
        doc = json.loads(raw)
        check(f"data/{doc.get('id')}.json" == path and bool(doc.get("retrieved")) and
              bool(doc["marine"]["hourly"]["time"]) and bool(doc["weather"]["hourly"]["time"]),
              "Invalid forecast: " + path)
def check_scope():
    check(len(TARGETS) == 33 and len(KEEP) == 13, "Unexpected release scope")
    for path in TARGETS:
        sample = (b'<head>'+base.NOINDEX+b'kyushu-app-manifest.json</head><footer class="site-footer">'+GRID+
                  b''.join(b'<a href="/spots/'+s.encode()+b'/">'+s.encode()+b'</a>' for s in base.SPOTS)+
                  b'</nav>'+FOOT+LINK+APP+b'</nav></footer>')
        result = patch(path, sample)
        check(result.count(GUIDE_GRID) == 1 and patch(path,result) == result, "Footer regression: " + path)
        check(all(result.count(b'href="/guide/'+s.encode()+b'/"') == 1 for s in base.SPOTS), "Guide destinations missing: " + path)
def run(mode):
    check_scope()
    if mode == "test":
        print("PASS: 33 strictly additive 13-link guide grids; no CSS, forecast, app or search files are written.")
        return
    check(os.environ.get("CONFIRM_KYUSHU") == "kyushu.rss7.net", "Unexpected domain")
    def connect():
        f = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30)
        f.connect(base.HOST, 21)
        f.login(os.environ["KYUSHU_FTP_USER"], os.environ["KYUSHU_FTP_PASSWORD"])
        f.prot_p()
        return f
    with connect() as ftp:
        public = snapshot(TARGETS | KEEP)
        before = {p: public[p] for p in TARGETS}
        for p in sorted(TARGETS):
            check(base.find(ftp, p) == before[p], "HTTPS and FTPS disagree: " + p)
        after = {p: patch(p, before[p]) for p in TARGETS}
        forecasts()
        print("PREFLIGHT OK: 33 matching HTML files, 13 protected assets and all wave feeds.", flush=True)
        if mode == "preflight":
            return
        backup = Path("kyushu-footer-public-backup")
        backup.mkdir(exist_ok=False)
        for p, data in before.items():
            f = backup / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        touched = []
        owned = set()
        try:
            for p in sorted(TARGETS, key=lambda s: (s == "index.html", s)):
                check(base.read(ftp, p) == before[p], "Concurrent change: " + p)
                if before[p] == after[p]:
                    continue
                touched.append(p)
                store(ftp, p, after[p], owned)
            final = snapshot(TARGETS | KEEP)
            for p in TARGETS:
                check(final[p] == after[p], "Public footer mismatch: " + p)
            for p in KEEP:
                check(final[p] == public[p], "Protected asset changed: " + p)
            forecasts()
            print("PUBLISH OK: all 33 public footers with 13 guide links; 13 protected files and 13 valid wave feeds.", flush=True)
        except Exception:
            retry = ftp
            try:
                retry.voidcmd("NOOP")
            except ftplib.all_errors:
                retry = connect()
            failed = []
            try:
                for p in reversed(touched):
                    try:
                        current = base.find(retry, p)
                        if current == after[p]:
                            store(retry, p, before[p], owned)
                        check(base.find(retry, p) == before[p] == base.public(p), "Rollback verification failed: " + p)
                    except Exception:
                        failed.append(p)
            finally:
                if retry is not ftp:
                    retry.close()
            if owned:
                try:
                    with connect() as cleanup:
                        for stage in sorted(owned):
                            clean_stage(cleanup, stage, owned)
                except Exception:
                    failed.extend(sorted(owned))
            print("Rollback " + ("needs review: " + ", ".join(failed) if failed else "verified"), flush=True)
            raise

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["test", "preflight", "publish"])
    run(parser.parse_args().mode)
