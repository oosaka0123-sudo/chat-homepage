import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import importlib.util
import hashlib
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
TARGETS = base.GUIDES
OTHER_PAGES = set(base.NAV) | {f"{s}/index.html" for s in ("about", "privacy", "contact", "contact/thanks", "app")}
KEEP = {"robots.txt", "assets/app.js", "assets/base.css", "assets/kyushu.css", "assets/ks-guide.css",
        "assets/ks-logo-20261202.png", "assets/ks-favicon-20261202.svg",
        "assets/ks-scroll-20261202.js", "assets/ks-scroll-20261202.css", "kyushu-app-manifest.json"} | {
        f"assets/ks-app-{n}.png" for n in (180, 192, 512)}
KEEP |= OTHER_PAGES | {'assets/ks-share-v1.css','assets/ks-share-v1.js',
    'assets/ky-home-overlay-v3.js','assets/ky-home-overlay.css',
    'assets/ky-model-best13-v1.css','assets/ky-model-best13-v1.js'}
ASSETS = {'assets/ks-guide-no-itinerary-v1.css'}
base.ROUTES = TARGETS | ASSETS
import re
HEAD_BLOCK = b'<link rel="stylesheet" href="/assets/ks-guide-no-itinerary-v1.css">'
MAIN = re.compile(rb'<main>[\s\S]*?</main>')
HEADER = re.compile(rb'<header\b[\s\S]*?</header>')
FOOTER = re.compile(rb'<footer\b[\s\S]*?</footer>')
FORBIDDEN = [t.encode("utf-8") for t in ('モデルコース','id="course"','href="#course"','PLAN A｜','PLAN B｜')]
SHARE_MARKERS = (b'data-share-button', b'ks-share-v1.js', b'ks-share-v1.css')
SOURCE = "95b5e5d7e51a0102e5a04624600a950143e13ef8"

def payload():
    paths = ASSETS | {"fragments/"+p for p in TARGETS}
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    check(manifest['source'] == SOURCE and set(manifest['sha256']) == paths, "Source or payload scope mismatch")
    data = {p:(HERE/p).read_bytes() for p in paths}
    for p, raw in data.items():
        check(hashlib.sha256(raw).hexdigest() == manifest['sha256'][p], "Payload hash mismatch: "+p)
    for p in TARGETS:
        raw = data["fragments/"+p]
        check(MAIN.fullmatch(raw) is not None and raw.count(b"<h1>")==1 and
              not any(tag in raw for tag in FORBIDDEN) and
              not re.search(rb'<(?:script|object|embed|style|form)\b|\son[a-z]+=|javascript:', raw, re.I),
              "Unexpected guide content: "+p)
        if p == "guide/index.html":
            check(re.findall(rb'href="\./([a-z]+)/"',raw) == [slug.encode() for slug in base.SPOTS] or
                  sorted(re.findall(rb'href="\./([a-z]+)/"',raw)) == sorted(s.encode() for s in base.SPOTS),
                  "Guide index has unexpected targets")
        else:
            slug = p.split("/")[1]
            check(f'href="../../spots/{slug}/"'.encode() in raw and b'id="beginner"' in raw and b'id="sources"' in raw,
                  "Required guide information missing: "+p)
            check(len(re.findall(rb'<iframe\b[^>]*\bsrc="https://www\.google\.com/maps\?',raw))==raw.count(b'<iframe')==1,
                  "Unexpected map embed: "+p)
    return data

def patch(path, raw, fragment):
    check(path in TARGETS and raw.count(b"</head>")==1 and raw.count(base.NOINDEX)==1 and
          all(raw.count(m)==1 for m in SHARE_MARKERS) and b'kyushu-app-manifest.json' in raw and
          len(HEADER.findall(raw))==len(FOOTER.findall(raw))==1, "Unexpected live guide shell: "+path)
    foot=FOOTER.search(raw).group(0)
    check(re.findall(rb'href="/guide/([a-z]+)/"', foot) == [s.encode() for s in base.SPOTS],
          "Missing or reordered guide links: "+path)
    old=MAIN.findall(raw)
    check(len(old)==1, "Main not unique: "+path)
    if HEAD_BLOCK in raw:
        check(raw.count(HEAD_BLOCK)==1 and old[0]==fragment, "Different guide revision already exists: "+path)
        return raw
    check(b'ks-guide-no-itinerary-v1.css' not in raw and b'ks-guide-v3.css' not in raw,"Unexpected revised style: "+path)
    updated=raw.replace(old[0],fragment,1).replace(b"</head>", HEAD_BLOCK+b"</head>",1)
    check(MAIN.sub(b'<main></main>',updated).replace(HEAD_BLOCK,b"",1)==MAIN.sub(b'<main></main>',raw),
          "Guide shell changed: "+path)
    return updated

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
def check_scope(data):
    check(len(TARGETS)==14 and len(OTHER_PAGES)==19 and len(ASSETS)==1, "Release scope changed")
    for p in TARGETS:
        old=(b'<head>'+base.NOINDEX+b'kyushu-app-manifest.json ks-share-v1.js ks-share-v1.css</head>'+
             b'<header>NAV</header><main>old</main><footer data-share-button>'+
             b''.join(b'<a href="/guide/'+s.encode()+b'/">Guide</a>' for s in base.SPOTS)+b'</footer>')
        new=patch(p,old,data["fragments/"+p])
        check(new!=old and patch(p,new,data["fragments/"+p])==new,"Guide patch not idempotent: "+p)
def run(mode):
    data=payload()
    check_scope(data)
    if mode == "test":
        print("PASS: 14 guide bodies without itineraries and one new guide stylesheet; all existing shell bytes preserved.")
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
        new_assets={p:data[p] for p in ASSETS}
        for p in ASSETS:
            check(before[p] in (None,new_assets[p]), 'Versioned guide asset conflict: '+p)
        check(b'Disallow: /' in public['robots.txt'], 'Existing search policy mismatch')
        for p in sorted(base.ROUTES):
            check(base.find(ftp, p) == before[p], "HTTPS and FTPS disagree: " + p)
        after = {p: patch(p, before[p], data['fragments/'+p]) for p in TARGETS} | new_assets
        forecasts()
        print("PREFLIGHT OK: 14 guide bodies, 1 stylesheet, and verified protected routes.", flush=True)
        if mode == "preflight":
            return
        backup = Path("kyushu-guide-no-itinerary-backup")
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
                check(final[p] == after[p], "Public guide mismatch: " + p)
            for p in KEEP:
                check(final[p] == public[p], "Protected asset changed: " + p)
            forecasts()
            print("PUBLISH OK: 14 guide pages without model itineraries; sharing, menus, wave feeds and protected routes preserved.", flush=True)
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
