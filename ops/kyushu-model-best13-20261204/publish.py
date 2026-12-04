"""Scoped, revision-pinned Kyushu /kyushu/index.html reference model ranking publication."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import ssl
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
SPECS = {
    "assets/ky-model-best13-v1.css": {"text/css"},
    "assets/ky-model-best13-v1.js": {"text/javascript", "application/javascript", "application/x-javascript"},
    "index.html": {"text/html"},
}
ORDER = list(SPECS)
START = b'<section class="forecast-section" id="ranking">'
END = b'<section class="forecast-section" id="ks-surf-guide">'
ADDITION = b'<link rel="stylesheet" href="./assets/ky-model-best13-v1.css"><script type="module" src="./assets/ky-model-best13-v1.js"></script>'
OLD_NOTICE = '現地評価とランキングは準備中です。'.encode()
NEW_NOTICE = '現地評価に基づくランキングは準備中です。'.encode()
def strip_changes(page, after):
    check(page.count(START)==page.count(END)==1, "Ranking section boundary changed")
    a, tail=page.split(START, 1)
    _, b=tail.split(END, 1)
    if after:
        check(a.count(ADDITION)==1 and a.count(NEW_NOTICE)==1, "Expected ranking-only changes missing")
        a=a.replace(ADDITION,b"").replace(NEW_NOTICE,OLD_NOTICE)
    return a,b
KEEP = ("robots.txt", "spots/kizakihama/index.html", "guide/index.html", "app/index.html", "assets/app.js", "assets/base.css", "kyushu-app-manifest.json", "assets/ky-hero-01.mp4", "assets/ky-hero-02.mp4", "assets/ky-hero-poster.webp", "assets/ky-home-overlay.css", "assets/ky-home-overlay-v3.js", "assets/ky-hero-03.mp4", "spots/okuragahama/index.html", "assets/ky-okuragahama-overlay.js")
HOME = "https://kyushu.rss7.net/"
ROOT = "/kyushu"

def check(ok, label):
    if not ok:
        raise RuntimeError(label)

def digest(raw):
    return sha256(raw).hexdigest()

def payload():
    files = {p.relative_to(HERE/"site").as_posix() for p in (HERE/"site").rglob("*") if p.is_file()}
    check(files == set(SPECS), "Release target scope differs")
    manifest = json.loads((HERE/"manifest.json").read_text())
    check(set(manifest)=={"before","files"} and set(manifest["files"])==files, "Unexpected manifest schema")
    content = {p:(HERE/"site"/p).read_bytes() for p in ORDER}
    for p, raw in content.items():
        check(manifest["files"][p] == digest(raw), "Payload fingerprint mismatch: "+p)
    html = content["index.html"]
    for p in ORDER:
        if p.endswith((".mp4",".css",".js")):
            check(html.count(("./"+p).encode())==1, "Asset link mismatch: "+p)
    for mark in (b'class="ky-overlay-home"',b'id="ranking"',b'kyushu-app-manifest.json',b'content="noindex,nofollow"'):
        check(html.count(mark)==1, "Homepage guard failed: "+str(mark))
    check(html.count(b'data-ky-spot=')==13 and html.count(b'data-ky-model-best13')==1, "Homepage forecast layout mismatch")
    return manifest, content

def ftp_base():
    spec = importlib.util.spec_from_file_location("kyushu_existing", HERE.parent/"kyushu-surf-guide-20261203"/"publish.py")
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    check(base.ROOT == ROOT and base.HOST=="ftp.lolipop.jp", "Unrecognized release destination")
    base.ROUTES = set(SPECS)
    return base

def http(path, absent=False, partial=None):
    url = HOME+("" if path=="index.html" else path[:-len("index.html")] if path.endswith("/index.html") else path)
    hdr = {"Cache-Control":"no-cache", "Accept-Encoding":"identity", "User-Agent":"KyushuOverlayVerification/1.0"}
    if partial is not None:
        hdr["Range"]="bytes=0-31"
    req = Request(url+"?ksoverlay="+str(time.time_ns()), headers=hdr)
    try:
        with urlopen(req,timeout=28) as res:
            check(res.geturl().split("?")[0]==url and res.status==(206 if partial is not None else 200), "HTTPS status or route differs: "+path)
            check(path not in SPECS or res.headers.get_content_type() in SPECS[path], "HTTPS MIME differs: "+path)
            limit = 5_000_000
            if partial is not None:
                check(res.headers.get("Content-Range")==f"bytes 0-31/{len(partial)}", "Video byte range unavailable: "+path)
                check(res.read(33)==partial[:32], "Video range bytes differ: "+path)
                return True
            raw=res.read(limit+1)
            check(len(raw)<=limit, "HTTPS response exceeds scope: "+path)
            return raw
    except HTTPError as e:
        if absent and e.code in (404,500):
            return None
        raise

def snapshot(paths):
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(zip(paths,pool.map(http,paths)))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["test","preflight","publish"])
    mode=parser.parse_args().mode
    manifest,new=payload()
    if mode=="test":
        print("PASS: exact allowlist (one HTML, two assets), fixture fingerprints and 13 distinct forecast cards.")
        return
    check(os.environ.get("CONFIRM_KYUSHU")=="kyushu.rss7.net","Unverified publication target")
    base=ftp_base()
    def connect():
        f=ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=45)
        f.connect(base.HOST,21)
        f.login(os.environ["KYUSHU_FTP_USER"],os.environ["KYUSHU_FTP_PASSWORD"])
        f.prot_p()
        return f
    with connect() as f:
        protected=snapshot(KEEP)
        before={}
        for p in ORDER:
            before[p]=base.find(f,p)
            check(base.find(f,p+".ksguide-stage") is None,"Existing staging file: "+p)
            check(http(p,absent=p!="index.html")==before[p], "FTPS and HTTPS differ: "+p)
            if p!="index.html":
                check(before[p] is None or before[p]==new[p], "Existing asset differs: "+p)
        old=before["index.html"]
        check(old is not None and digest(old)==manifest["before"], "Homepage changed since preview")
        check(strip_changes(old,False)==strip_changes(new["index.html"],True), "Content outside ranking would change")
        print("PREFLIGHT OK: locked homepage, matching live bytes, fifteen protected routes.",flush=True)
        if mode=="preflight":
            return
        Path("kyushu-overlay-rollback").mkdir(exist_ok=False)
        Path("kyushu-overlay-rollback/index.html").write_bytes(old)
        changed=[]
        try:
            for p in ORDER:
                check(base.find(f,p)==before[p],"Concurrent change: "+p)
                if new[p]!=before[p]:
                    changed.append(p)
                    base.store(f,p,new[p])
                check(http(p)==new[p], "Public bytes differ: "+p)
                if p.endswith(".mp4"):
                    http(p,partial=new[p])
            check(snapshot(KEEP)==protected,"A protected route changed; verify rollback")
            print("PUBLISH OK: three exact HTTPS files, protected routes unchanged.",flush=True)
        except Exception:
            with connect() as recovery:
                failures=[]
                for p in reversed(changed):
                    try:
                        current=base.find(recovery,p)
                        if current==new[p]:
                            if before[p] is None:
                                recovery.delete(PurePosixPath(p).name)
                            else:
                                base.store(recovery,p,before[p])
                        check(base.find(recovery,p)==before[p]==http(p,absent=before[p] is None),"Rollback mismatch: "+p)
                    except Exception:
                        failures.append(p)
                print("ROLLBACK "+("NEEDS REVIEW: "+", ".join(failures) if failures else "VERIFIED"),flush=True)
            raise

if __name__=="__main__":
    main()
