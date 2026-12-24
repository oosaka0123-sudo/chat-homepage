"""Scoped Kyushu guide/map/share release; preserve all unrelated live markup and assets."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import ssl
from urllib.parse import urljoin

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("kyushu_base", HERE.parent / "kyushu-surf-guide-20261203" / "publish.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
check = base.check
TARGETS = set(base.NAV) | base.GUIDES | {f"{s}/index.html" for s in ("about", "privacy", "contact", "contact/thanks", "app")}
ASSETS = {"assets/ks-guide-v3.css", "assets/ks-share-v1.css", "assets/ks-share-v1.js", "assets/ks-guide-map-v1.css", "assets/ks-guide-map-v1.js"}
KEEP = {"robots.txt", "assets/app.js", "assets/base.css", "assets/kyushu.css", "assets/ks-guide.css", "kyushu-app-manifest.json", "assets/ky-home-overlay.css", "assets/ky-home-overlay-v3.js", "assets/ky-model-best13-v1.css", "assets/ky-model-best13-v1.js"}
FRAGMENTS = {"fragments/" + p for p in base.GUIDES} | {"fragments/home-map.html", "fragments/share.html", "fragments/guide-grid.html", "fragments/leaflet-head.html"}
base.ROUTES = TARGETS | ASSETS
MENU_LINK = '<a href="/guide/" class="ks-guide-menu-link">\u30b5\u30fc\u30d5\u30ac\u30a4\u30c9</a>'.encode()
LEGAL_LINK = '<a href="/guide/">\u30b5\u30fc\u30d5\u30ac\u30a4\u30c9</a>'.encode()
GRID_LABEL = 'aria-label="\u5404\u30dd\u30a4\u30f3\u30c8\u306e\u30b5\u30fc\u30d5\u30ac\u30a4\u30c9"'.encode()
def digest(raw):
    return sha256(raw).hexdigest()
def payload():
    expected = ASSETS | FRAGMENTS
    files = {p.relative_to(HERE).as_posix() for root in ("assets", "fragments") for p in (HERE/root).rglob("*") if p.is_file()}
    check(files == expected, "Payload scope mismatch")
    manifest = json.loads((HERE/"manifest.json").read_text(encoding="utf-8"))
    check(set(manifest) == {"files"} and set(manifest["files"]) == expected, "Manifest scope mismatch")
    data = {p:(HERE/p).read_bytes() for p in expected}
    for p, raw in data.items():
        check(digest(raw) == manifest["files"][p], "Payload fingerprint mismatch: "+p)
    check(data["fragments/home-map.html"].count(b"data-ks-map-point data-slug=")==13, "Expected 13 map points")
    check(data["fragments/guide/index.html"].count(b'class="spot-card ks-guide-card"')==13, "Expected 13 guide cards")
    check(data["fragments/guide/index.html"].count(b'class="ks-guide-photo"')==9, "Expected nine credited photos")
    for p in base.GUIDES:
        raw=data["fragments/"+p]
        check(raw.startswith(b"<main>") and raw.endswith(b"</main>") and raw.count(b"<h1>")==1, "Invalid guide main: "+p)
        if p!="guide/index.html":
            slug=p.split("/")[1]
            check(raw.count(b"<iframe")==1 and f"../../spots/{slug}/".encode() in raw and b'id="course"' in raw, "Guide content missing: "+p)
    return data

def once(raw, needle, replacement, label):
    check(raw.count(needle)==1, "Unexpected anchor: "+label)
    return raw.replace(needle,replacement,1)
def add_head(raw, block):
    if block in raw:
        check(raw.count(block)==1, "Duplicate head block")
        return raw
    return once(raw,b"</head>",block+b"</head>","head")
def css(path):
    return ('<link rel="stylesheet" href="/'+path+'">').encode()
def js(path):
    return ('<script type="module" src="/'+path+'"></script>').encode()
def links(raw, path):
    return [urljoin(base.HOME+base.route(path),m.decode()) for m in re.findall(rb'<a\b[^>]*\bhref="([^"]+)"[^>]*>',raw)]
def replace_guide_menu(path, raw):
    found=re.findall(rb'<details class="menu">[\s\S]*?</details>',raw)
    check(len(found)==1,"Unexpected hamburger menu: "+path)
    menu=found[0]
    anchors=re.findall(rb'<a\b[^>]*>[^<]*</a>',menu)
    matches=[a for a in anchors if base.HOME+"guide/" in links(a,path)]
    check(len(matches)<=1,"Duplicate guide menu link: "+path)
    if matches:
        new=once(menu,matches[0],MENU_LINK,"guide menu link")
    else:
        nav=re.findall(rb'<nav\b[^>]*>',menu)
        check(len(nav)==1,"Unexpected menu nav: "+path)
        new=once(menu,nav[0],nav[0]+MENU_LINK,"menu nav")
    return once(raw,menu,new,"menu")
def patch_html(path,raw,data):
    check(path in TARGETS and raw.count(base.NOINDEX)==1 and b"kyushu-app-manifest.json" in raw and raw.count(b"<main>")==raw.count(b"</main>")==1,"Unexpected live HTML: "+path)
    if path in base.GUIDES:
        old=re.findall(rb'<main>[\s\S]*?</main>',raw)
        check(len(old)==1,"Guide main missing: "+path)
        raw=once(raw,old[0],data["fragments/"+path],"guide main")
        raw=add_head(raw,css("assets/ks-guide-v3.css"))
    if path=="index.html":
        hero=re.findall(rb'<section class="hero ky-full-hero"[^>]*>[\s\S]*?</section>',raw)
        check(len(hero)==1 and b'data-media=' in hero[0] and raw.count(b'data-ky-model-best13')==1,"Live video/ranking not recognized")
        map_html=data["fragments/home-map.html"]
        if b'id="surf-guide-map"' in raw:
            check(raw.count(map_html)==1,"Existing map differs")
        else:
            raw=once(raw,hero[0],hero[0]+map_html,"home hero")
        raw=add_head(raw,data["fragments/leaflet-head.html"])
        raw=add_head(raw,css("assets/ks-guide-map-v1.css")+js("assets/ks-guide-map-v1.js"))
    raw=replace_guide_menu(path,raw)
    old=re.findall(rb'<footer class="site-footer">[\s\S]*?</footer>',raw)
    check(len(old)==1,"Unexpected footer: "+path)
    foot=old[0]
    share=data["fragments/share.html"]
    if b"data-share-button" in foot:
        check(foot.count(share)==1,"Existing share markup differs: "+path)
    else:
        foot=once(foot,b'<footer class="site-footer">',b'<footer class="site-footer">'+share,"share")
    legal=re.findall(rb'<nav class="legal">[\s\S]*?</nav>',foot)
    check(len(legal)==1,"Legal nav missing: "+path)
    if base.HOME+"guide/" not in links(legal[0],path):
        foot=once(foot,b'<nav class="legal">',b'<nav class="legal">'+LEGAL_LINK,"legal guide")
    if GRID_LABEL not in foot:
        foot=once(foot,b'<nav class="legal">',data["fragments/guide-grid.html"]+b'<nav class="legal">',"guide grid")
    grids=re.findall(rb'<nav class="footer-spot-grid" '+GRID_LABEL+rb'>[\s\S]*?</nav>',foot)
    check(len(grids)==1 and links(grids[0],path)==[base.HOME+"guide/"+s+"/" for s in base.SPOTS],"Guide grid links differ: "+path)
    raw=once(raw,old[0],foot,"footer")
    raw=add_head(raw,css("assets/ks-share-v1.css")+js("assets/ks-share-v1.js"))
    check(raw.count(base.NOINDEX)==1 and raw.count(b"data-share-button")==1 and raw.count(b'kyushu-app-manifest.json')==1,"Page invariant: "+path)
    return raw

def test(data):
    home=(HERE.parent/"kyushu-model-best13-20261204/site/index.html").read_bytes()
    after=patch_html("index.html",home,data)
    check(patch_html("index.html",after,data)==after,"Non-idempotent home patch")
    for tag in (rb'<section class="hero ky-full-hero"[^>]*>[\s\S]*?</section>',rb'<section class="forecast-section" id="ranking">[\s\S]*?</section>'):
        check(re.search(tag,home).group(0)==re.search(tag,after).group(0),"Video/ranking changed")
    for p in base.GUIDES:
        old=(HERE.parent/"kyushu-home-screen-app-20261203/site"/p).read_bytes()
        new=patch_html(p,old,data)
        check(patch_html(p,new,data)==new,"Non-idempotent guide patch: "+p)
    sample=b'<!doctype html><html><head><meta '+base.NOINDEX+b'><link href="kyushu-app-manifest.json"></head><body><details class="menu"><nav><a href="/">home</a></nav></details><main>UNCHANGED</main><footer class="site-footer"><nav class="legal"></nav></footer></body></html>'
    for p in TARGETS-base.GUIDES-{"index.html"}:
        new=patch_html(p,sample,data)
        check(patch_html(p,new,data)==new and b"<main>UNCHANGED</main>" in new,"Non-guide content changed: "+p)
    print("PASS: exact fragment fingerprints; scoped home/guide edits; 33 route candidates; idempotence.",flush=True)

def snapshot(paths, optional=False):
    ordered=sorted(paths)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(ordered,pool.map(lambda p:base.public(p,allow_missing=optional),ordered)))
def forecasts():
    for p,raw in snapshot({"data/"+s+".json" for s in base.SPOTS}).items():
        doc=json.loads(raw)
        check(p=="data/"+doc.get("id","")+".json" and doc.get("retrieved") and doc["marine"]["hourly"]["time"] and doc["weather"]["hourly"]["time"],"Invalid forecast: "+p)
def connect():
    check(base.ROOT=="/kyushu" and base.HOST=="ftp.lolipop.jp","Unexpected FTPS target")
    ftp=ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=45)
    ftp.connect(base.HOST,21)
    ftp.login(os.environ["KYUSHU_FTP_USER"],os.environ["KYUSHU_FTP_PASSWORD"])
    ftp.prot_p()
    return ftp
def run(mode):
    data=payload()
    test(data)
    if mode=="test":
        return
    check(os.environ.get("CONFIRM_KYUSHU")=="kyushu.rss7.net","Unexpected publication target")
    with connect() as ftp:
        protected=snapshot(KEEP)
        check(b"Disallow: /" in protected["robots.txt"],"Unexpected search policy")
        check(b"function initPageShare" not in protected["assets/app.js"],"Existing share JS must be reconciled first")
        before=snapshot(TARGETS)
        before.update(snapshot(ASSETS,optional=True))
        after={p:patch_html(p,before[p],data) for p in TARGETS}
        after.update({p:data[p] for p in ASSETS})
        for p in sorted(base.ROUTES):
            check(base.find(ftp,p)==before[p],"HTTPS/FTPS mismatch: "+p)
            check(base.find(ftp,p+".ksguide-stage") is None,"Pre-existing staging file: "+p)
            if p in ASSETS:
                check(before[p] is None or before[p]==after[p],"Versioned asset conflict: "+p)
        forecasts()
        print("PREFLIGHT OK: 33 HTML routes, 5 isolated assets, protected resources and forecasts.",flush=True)
        if mode=="preflight":
            return
        backup=Path("kyushu-guide-map-backup")
        backup.mkdir(exist_ok=False)
        for p,raw in before.items():
            if raw is not None:
                f=backup/p
                f.parent.mkdir(parents=True,exist_ok=True)
                f.write_bytes(raw)
        (backup/"before-sha256.json").write_text(json.dumps({p:digest(raw) if raw is not None else None for p,raw in before.items()},indent=2))
        touched=[]
        try:
            for p in sorted(base.ROUTES,key=lambda p:(p not in ASSETS,p=="index.html",p)):
                if before[p]==after[p]:
                    continue
                check(base.find(ftp,p)==before[p],"Concurrent change: "+p)
                check(base.find(ftp,p+".ksguide-stage") is None,"Concurrent stage: "+p)
                touched.append(p)
                base.store(ftp,p,after[p])
            check(snapshot(base.ROUTES)==after,"Public release bytes differ")
            check(snapshot(KEEP)==protected,"Protected files changed")
            forecasts()
            print("PUBLISH OK: exact HTTPS bytes, video/ranking markup preserved, wave feeds valid.",flush=True)
        except Exception:
            errors=[]
            with connect() as recovery:
                for p in reversed(touched):
                    try:
                        stage=p+".ksguide-stage"
                        if base.find(recovery,stage) is not None:
                            recovery.delete(PurePosixPath(stage).name)
                        check(base.find(recovery,stage) is None,"Stage remains: "+p)
                        current=base.find(recovery,p)
                        if current==after[p]:
                            if before[p] is None:
                                recovery.delete(PurePosixPath(p).name)
                            else:
                                base.store(recovery,p,before[p])
                        check(base.find(recovery,p)==before[p]==base.public(p,allow_missing=before[p] is None),"Rollback mismatch: "+p)
                    except Exception:
                        errors.append(p)
            print("ROLLBACK "+("NEEDS REVIEW: "+", ".join(errors) if errors else "VERIFIED"),flush=True)
            raise
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["test","preflight","publish"])
    run(parser.parse_args().mode)
