"""Kyushu app and requested guide refresh. No writes outside the public route allowlist."""
import argparse
import ftplib
import hashlib
import importlib.util
import json
import os
import ssl
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import time

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "kyushu-surf-guide-v2-20261203" / "site"
spec = importlib.util.spec_from_file_location("kyushu_v1", HERE.parent / "kyushu-surf-guide-20261203" / "publish.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
check = base.check
CSS = base.CSS
GUIDES = base.GUIDES | {CSS}
NAV = set(base.NAV) | {f"{q}/index.html" for q in ("about", "privacy", "contact", "contact/thanks")}
PNGS = {f"assets/ks-app-{n}.png": n for n in (180, 192, 512)}
MANIFEST = "kyushu-app-manifest.json"
HELP = "app/index.html"
NEW = set(PNGS) | {MANIFEST, HELP}
PROTECTED = {"robots.txt", "assets/app.js", "assets/base.css", "assets/kyushu.css",
             "assets/ks-logo-20261202.png", "assets/ks-favicon-20261202.svg",
             "assets/ks-scroll-20261202.js", "assets/ks-scroll-20261202.css"}
base.ROUTES = NAV | GUIDES | NEW | {"robots.txt"}
expected = json.loads((HERE / "baseline.json").read_text(encoding="utf-8"))
def sha(raw):
    return hashlib.sha256(raw).hexdigest()
def metadata(prefix):
    return (f'<link rel="manifest" href="{prefix}{MANIFEST}"><meta name="theme-color" content="#082331">'
            f'<link rel="apple-touch-icon" sizes="180x180" href="{prefix}assets/ks-app-180.png">').encode()
def app_link(prefix):
    return f'<a href="{prefix}app/">アプリとして追加</a>'.encode()
def patch(p, raw):
    check(p in NAV and base.NOINDEX in raw and b'rel="manifest"' not in raw and
          raw.count(b"</head>")==1 and raw.count(b'<nav class="legal">')==1 and
          b"</footer>" in raw, "Unexpected production HTML: " + p)
    lead, footer = raw.split(b'<nav class="legal">', 1)
    check(b"</nav>" in footer and b"</footer>" in footer.split(b"</nav>",1)[1], "Footer boundary mismatch: " + p)
    meta, link = metadata("/"), app_link("/")
    part = lead.replace(b"</head>", meta+b"</head>", 1) + b'<nav class="legal">' + footer.replace(b"</nav>", link+b"</nav>", 1)
    check(part.replace(meta,b"",1).replace(link,b"",1) == raw, "Edit not additive: " + p)
    return part
def assess():
    check(set(expected)=={"nav","protected","missing"} and set(expected["nav"])==NAV and
          set(expected["protected"])==PROTECTED and set(expected["missing"])==NEW, "Bad baseline scope")
    site = HERE / "site"
    files = {p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()}
    check(files == GUIDES | NEW, "Unexpected artifacts")
    release = {p:(site/p).read_bytes() for p in files}
    for p in base.GUIDES:
        t = release[p]
        check(base.NOINDEX in t and base.SCROLL in t and b"assets/ks-guide.css" in t and
              b'data-guide-icon=' in t and 'モデルコース'.encode() not in t and b'id="course"' not in t and
              b'<iframe' not in t and b'kansai.rss7.net' not in t and b'kanto.rss7.net' not in t and
              b'rel="manifest"' in t and MANIFEST.encode() in t and b'assets/ks-app-180.png' in t and
              b"serviceWorker.register" not in t, "Incomplete revised guide: "+p)
        if p != "guide/index.html":
            check(f'../../spots/{p.split("/")[1]}/'.encode() in t, "Missing forecast link: "+p)
    check(release['guide/index.html'].count(b'class="spot-card ks-guide-card"') == 13, "Missing guide cards")
    check(b'.ks-guide-icon' in release[CSS], "Missing icon styles")
    m = json.loads(release[MANIFEST])
    check(m["scope"]==m["start_url"]==m["id"]=="./" and m["display"]=="standalone" and
          {i["src"]:i["sizes"] for i in m["icons"]}=={p:f"{n}x{n}" for p,n in PNGS.items() if n!=180},
          "Invalid app manifest")
    for p,n in PNGS.items():
        raw=release[p]
        check(raw[:8]==bytes.fromhex("89504e470d0a1a0a") and int.from_bytes(raw[16:20],"big")==n and
              int.from_bytes(raw[20:24],"big")==n, "Wrong app PNG size: "+p)
    check(base.NOINDEX in release[HELP] and b"Android" in release[HELP] and b"Safari" in release[HELP],
          "Missing help or previous search settings")
    demo=b'<head>'+base.NOINDEX+b'</head><main></main><footer><nav class="legal"><a href="/">Home</a></nav></footer>'
    for p in NAV:
        check(metadata("/") in patch(p,demo), "Bad additive route: "+p)
    return release
def public(p):
    check(p in NAV | GUIDES | NEW | PROTECTED or p in {f"data/{s}.json" for s in base.SPOTS}, "Unexpected public path")
    url=base.HOME+base.route(p)
    req=Request(url+"?kyushuapp="+str(time.time_ns()),headers={"Cache-Control":"no-cache","Accept-Encoding":"identity"})
    try:
        with urlopen(req, timeout=18) as res:
            raw=res.read(2_000_001)
            check(res.status==200 and res.geturl()==req.full_url and 0<len(raw)<=2_000_000,"Unexpected HTTPS response: "+p)
            mime=res.headers.get_content_type()
            want=("text/html",) if p.endswith(".html") else ("text/css",) if p.endswith(".css") else ("image/png",) if p.endswith(".png") else ("application/json","application/manifest+json") if p.endswith(".json") else None
            check(want is None or mime in want,"Unexpected HTTPS type: "+p)
            return (200, raw)
    except HTTPError as e:
        if p in NEW and e.code in (404,410,500):
            raw=e.read(8_193)
            record=expected["missing"][p]
            check(record["status"]==e.code and record["sha"]==sha(raw), "Unrecognized missing response: "+p)
            return (e.code, raw)
        raise
def batch(paths):
    paths=sorted(paths)
    with ThreadPoolExecutor(max_workers=6) as workers:
        return dict(zip(paths,workers.map(public,paths)))
def forecasts():
    for p,(status,raw) in batch({f"data/{s}.json" for s in base.SPOTS}).items():
        item=json.loads(raw)
        check(status==200 and item["id"]==PurePosixPath(p).stem and item["retrieved"] and
              item["marine"]["hourly"]["time"] and item["weather"]["hourly"]["time"],"Invalid forecast: "+p)
def run(mode):
    release=assess()
    if mode=="test":
        print("PASS: 18 additive pages, guide revisions, three logo PNGs, help and standalone manifest.")
        return
    check(os.environ.get("CONFIRM_KYUSHU")=="kyushu.rss7.net","Wrong destination")
    def connect():
        ftp=ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=30)
        ftp.connect(base.HOST,21);ftp.login(os.environ["KYUSHU_FTP_USER"],os.environ["KYUSHU_FTP_PASSWORD"]);ftp.prot_p()
        return ftp
    with connect() as ftp:
        folder=base.list_dir(ftp,base.ROOT)
        check("app" not in folder,"Existing app folder; stop before writing")
        checks=batch(NAV|GUIDES|NEW|PROTECTED)
        protected={}
        for p in PROTECTED:
            status,raw=checks[p]
            check(status==200 and sha(raw)==expected["protected"][p]["sha"],"Protected asset changed: "+p)
            protected[p]=raw
        before={}
        for p in sorted(NAV|GUIDES):
            status,raw=checks[p]
            check(status==200 and base.find(ftp,p)==raw,"FTP/HTTPS mismatch: "+p)
            if p in NAV:
                check(sha(raw)==expected["nav"][p]["sha"],"Public baseline changed: "+p)
                release[p]=patch(p,raw)
            else:
                check(raw==(OLD/p).read_bytes(),"Published guide baseline changed: "+p)
            before[p]=raw
        for p in NEW:
            check(checks[p][0]!=200 and (p==HELP or base.find(ftp,p) is None),"Unexpected new asset collision: "+p)
        forecasts()
        print("PREFLIGHT OK: pinned 32 HTML/CSS existing targets plus guide stylesheet, 5 new assets, original wave data verified.",flush=True)
        if mode=="preflight":
            return
        check(len(release)==len(NAV)+len(GUIDES)+len(NEW)==38,"Wrong transfer scope")
        back=Path("kyushu-app-public-backup")
        back.mkdir(exist_ok=False)
        for p,raw in before.items():
            f=back/p;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(raw)
        touched=[];made=False
        order=sorted(PNGS)+[MANIFEST,HELP,CSS]+sorted(base.GUIDES)+sorted(NAV-{"index.html"})+["index.html"]
        try:
            base.list_dir(ftp,base.ROOT)
            ftp.mkd("app");made=True
            for p in order:
                check(base.find(ftp,p)==before.get(p),"Concurrent FTP change: "+p)
                touched.append(p)
                base.store(ftp,p,release[p])
            for p,(status,data) in batch(release).items():
                check(status==200 and data==release[p],"Production byte check failed: "+p)
            for p,(status,data) in batch(PROTECTED).items():
                check(status==200 and data==protected[p],"Protected file changed: "+p)
            forecasts()
            print("PUBLISH OK: 38 app/guide files, 8 unchanged protected assets, 13 valid wave feeds.",flush=True)
        except Exception:
            bad=[]
            rollback=ftp
            try:
                rollback.voidcmd("NOOP")
            except ftplib.all_errors:
                rollback=connect()
            try:
                for p in reversed(touched):
                    try:
                        existing=base.find(rollback,p)
                        if existing==release[p]:
                            if p in before:
                                base.store(rollback,p,before[p])
                            else:
                                rollback.delete(PurePosixPath(p).name)
                        check(base.find(rollback,p)==before.get(p),"Could not restore: "+p)
                    except Exception:
                        bad.append(p)
                if made:
                    try:
                        base.list_dir(rollback,base.ROOT)
                        rollback.rmd("app")
                    except Exception:
                        bad.append("app")
            finally:
                if rollback is not ftp:
                    rollback.close()
            print("Rollback " + ("needs review: "+", ".join(bad) if bad else "verified on FTPS"),flush=True)
            raise
if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=["test","preflight","publish"])
    run(cli.parse_args().mode)
