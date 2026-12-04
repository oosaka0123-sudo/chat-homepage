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
ASSETS = {'assets/ks-share-v1.css', 'assets/ks-share-v1.js'}
base.ROUTES = TARGETS | ASSETS
FOOT = b'<nav class="legal">'
LINK = '<a href="/guide/">サーフガイド</a>'.encode("utf-8")
APP = 'アプリとして追加'.encode("utf-8")
GRID = b'<nav class="footer-spot-grid">'
GUIDE_GRID = b'<nav class="footer-spot-grid" aria-label="' + '各ポイントのサーフガイド'.encode() + b'">'
import re
HEAD_BLOCK = b'<link rel="stylesheet" href="/assets/ks-share-v1.css"><script type="module" src="/assets/ks-share-v1.js"></script>'
FOOT_START = b'<footer class="site-footer">'
SHARE = (HERE / 'share.html').read_bytes().strip()

def patch(path, raw):
    check(path in TARGETS and raw.count(FOOT_START) == raw.count(b"</footer>") == 1 and
          raw.count(base.NOINDEX) == raw.count(b"</head>") == 1 and b'kyushu-app-manifest.json' in raw,
          "Unexpected current HTML: " + path)
    _, foot = raw.split(FOOT_START, 1)
    foot = foot.split(b"</footer>", 1)[0]
    grids = re.findall(rb'<nav class="footer-spot-grid" aria-label="[^"]+">(.*?)</nav>', foot, re.S)
    check(len(grids) == 1 and re.findall(rb'href="/guide/([a-z]+)/"', grids[0]) ==
          [slug.encode() for slug in base.SPOTS] and LINK in foot, "Existing guide footer differs: " + path)
    if HEAD_BLOCK in raw and foot.startswith(SHARE):
        check(raw.count(HEAD_BLOCK) == raw.count(SHARE) == raw.count(b'data-share-button') == 1,
              "Duplicate sharing controls: " + path)
        return raw
    check(not any(marker in raw for marker in [b'data-share-button', b'ks-share-v1.css', b'ks-share-v1.js']),
          "Existing different sharing control: " + path)
    out = raw.replace(b"</head>", HEAD_BLOCK+b"</head>", 1).replace(FOOT_START, FOOT_START+SHARE, 1)
    check(out.replace(HEAD_BLOCK,b"",1).replace(SHARE,b"",1) == raw, "Unrelated HTML changes: " + path)
    return out

def clean_stage(ftp, stage, owned):
    check(stage in owned, "Refusing to remove a staging file not owned by this run")
    if base.find(ftp, stage) is not None:
        ftp.delete(PurePosixPath(stage).name)
    check(base.find(ftp, stage) is None, "Staging cleanup not verified: " + stage)
    owned.remove(stage)

def store(ftp, path, data, owned):
    check(path in base.ROUTES, "Write not allowlisted")
    stage = f"{path}.{uuid4().hex}.ksguide-stage"
    name, stage_name = PurePosixPath(path).name, PurePosixPath(stage).name
    check(base.find(ftp, stage) is None, "Existing staging file: " + stage)
    owned.add(stage)
    ftp.storbinary("STOR " + stage_name, io.BytesIO(data))
    check(base.read(ftp, stage) == data, "Staged bytes mismatch: " + path)
    ftp.rename(stage_name, name)
    check(base.read(ftp, path) == data, "FTPS byte check failed: " + path)
    clean_stage(ftp, stage, owned)

def snapshot(paths, optional=False):
    ordered = sorted(paths)
    with ThreadPoolExecutor(max_workers=6) as workers:
        return dict(zip(ordered, workers.map(lambda path: base.public(path, allow_missing=optional), ordered)))
def forecasts():
    for path, raw in snapshot({f"data/{s}.json" for s in base.SPOTS}).items():
        doc = json.loads(raw)
        check(f"data/{doc.get('id')}.json" == path and bool(doc.get("retrieved")) and
              bool(doc["marine"]["hourly"]["time"]) and bool(doc["weather"]["hourly"]["time"]),
              "Invalid forecast: " + path)
def check_scope():
    check(len(TARGETS) == 33 and len(KEEP) == 13 and len(ASSETS) == 2, "Unexpected scope")
    for path in TARGETS:
        one = lambda s: b'<a href="/guide/'+s.encode()+b'/">guide</a>'
        old = (b'<head>'+base.NOINDEX+b'kyushu-app-manifest.json</head><main>UNCHANGED</main>'+FOOT_START+
               b'<nav class="footer-spot-grid" aria-label="Guides">'+b''.join(map(one,base.SPOTS))+
               b'</nav><nav class="legal">'+LINK+b'</nav></footer>')
        new = patch(path, old)
        check(patch(path,new) == new and new.count(SHARE) == 1 and new.count(HEAD_BLOCK) == 1 and
              new.replace(SHARE,b"").replace(HEAD_BLOCK,b"")==old, "Share regression: "+path)
def run(mode):
    check_scope()
    if mode == "test":
        print("PASS: 33 additive sharing controls; all preexisting page content stays byte-identical.")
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
        before.update(snapshot(ASSETS, optional=True))
        new_assets={p:(HERE / p).read_bytes() for p in ASSETS}
        for p in ASSETS:
            check(before[p] in (None,new_assets[p]), 'Versioned sharing asset conflict: '+p)
        check(b'function initPageShare' not in public['assets/app.js'], 'Existing unversioned share logic')
        for p in sorted(base.ROUTES):
            check(base.find(ftp, p) == before[p], "HTTPS and FTPS disagree: " + p)
        after = {p: patch(p, before[p]) for p in TARGETS} | new_assets
        forecasts()
        print("PREFLIGHT OK: 33 matching HTML routes, 2 versioned share assets, and protected resources.", flush=True)
        if mode == "preflight":
            return
        backup = Path("kyushu-share-public-backup")
        backup.mkdir(exist_ok=False)
        for p, data in before.items():
            if data is None:
                continue
            f = backup / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        touched = []
        owned = set()
        try:
            for p in sorted(base.ROUTES, key=lambda s: (s not in ASSETS, s == "index.html", s)):
                check(base.find(ftp, p) == before[p], "Concurrent change: " + p)
                if before[p] == after[p]:
                    continue
                touched.append(p)
                store(ftp, p, after[p], owned)
            final = snapshot(base.ROUTES | KEEP)
            for p in base.ROUTES:
                check(final[p] == after[p], "Public footer mismatch: " + p)
            for p in KEEP:
                check(final[p] == public[p], "Protected asset changed: " + p)
            forecasts()
            print("PUBLISH OK: sharing on all 33 public pages; all guide links and protected resources preserved.", flush=True)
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
                            if before[p] is None:
                                check(p in ASSETS, "Only run-created assets may be removed")
                                retry.delete(PurePosixPath(p).name)
                            else:
                                store(retry, p, before[p], owned)
                        check(base.find(retry, p) == before[p] == base.public(p, allow_missing=before[p] is None), "Rollback verification failed: " + p)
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
