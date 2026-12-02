"""Guarded Kyushu-only scroll effects release; no forecast or SEO changes."""
import argparse, ftplib, io, os, re, ssl, time, urllib.request
from pathlib import Path
BASE=Path(__file__).parent
HOST="ftp.lolipop.jp"
ROOT="/kyushu"
URL="https://kyushu.rss7.net/"
SPOTS="kizakihama okuragahama keya aoshima eguchihama koigaura kanegahama hitotsuba hatsu ikuragahama mitoma tategami umegahama".split()
PAGES=["index.html"]+[f"spots/{s}/index.html" for s in SPOTS]+[f"{s}/index.html" for s in ("about","privacy","contact","contact/thanks")]
ASSETS={f"assets/{p.name}":p.read_bytes() for p in (BASE/"ks-scroll-20261202.css",BASE/"ks-scroll-20261202.js")}
LINK=b'<link rel="stylesheet" href="/assets/ks-scroll-20261202.css"><script type="module" src="/assets/ks-scroll-20261202.js"></script>'
def patch(raw):
    if raw.count(LINK)==1: return raw
    if raw.count(b"</head>")!=1 or b"ks-scroll-20261202" in raw or b'content="noindex,nofollow"' not in raw or b'kyushu.css' not in raw:
        raise ValueError("unexpected existing head; refused")
    return raw.replace(b"</head>",LINK+b"</head>",1)
def public(path):
    req=urllib.request.Request(URL+path+"?ksscroll="+str(time.time_ns()),headers={"Cache-Control":"no-cache","User-Agent":"Kyushu-scroll-verification/1.0"})
    with urllib.request.urlopen(req,timeout=20) as res:
        if res.status!=200 or not res.geturl().startswith(URL): raise ValueError("unexpected public response")
        raw=res.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError("oversize")
        return raw
def read(ftp,path):
    b=io.BytesIO()
    ftp.retrbinary("RETR "+path,b.write)
    return b.getvalue()
def optional(ftp,path):
    try: return read(ftp,path)
    except ftplib.error_perm as e:
        if str(e).startswith("550"): return None
        raise
def put(ftp,path,raw):
    stage=path+".ksscroll-20261202.part"
    if optional(ftp,stage) is not None: raise ValueError("existing staging file")
    ftp.storbinary("STOR "+stage,io.BytesIO(raw))
    if read(ftp,stage)!=raw: raise ValueError("stage mismatch")
    ftp.rename(stage,path)
    if read(ftp,path)!=raw: raise ValueError("FTPS mismatch")
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--check-only",action="store_true")
    args=parser.parse_args()
    assert len(PAGES)==18 and len(ASSETS)==2
    sample=b'<head><meta content="noindex,nofollow"><link href="kyushu.css"></head><body>unchanged</body>'
    assert patch(sample)==sample.replace(b"</head>",LINK+b"</head>",1)
    assert patch(patch(sample))==patch(sample)
    assert b"height:3px" in ASSETS["assets/ks-scroll-20261202.css"]
    assert b"duration:500" in ASSETS["assets/ks-scroll-20261202.js"]
    if args.check_only: print("PASS: 18 pages, head-only patch, two scroll assets");return
    if os.environ.get("CONFIRM_KYUSHU")!="kyushu.rss7.net": raise ValueError("wrong target")
    backup=Path("kyushu-scroll-backup");backup.mkdir(exist_ok=True)
    with ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=25) as ftp:
        ftp.connect(HOST,21);ftp.login(os.environ["KYUSHU_FTP_USER"],os.environ["KYUSHU_FTP_PASSWORD"]);ftp.prot_p();ftp.cwd(ROOT)
        if ftp.pwd().rstrip("/")!=ROOT: raise ValueError("wrong FTP folder")
        old={p:read(ftp,p) for p in PAGES}
        for p,raw in old.items():
            if public(p)!=raw: raise ValueError("public/FTPS mismatch: "+p)
            dest=backup/p;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
        new={p:patch(raw) for p,raw in old.items()}
        css_path="assets/ks-scroll-20261202.css"
        prior_css=ASSETS[css_path].replace(b"height:3px",b"height:4px",1)
        css_changed=False
        for p,raw in ASSETS.items():
            existing=optional(ftp,p)
            if existing is not None and existing!=raw:
                if p!=css_path or existing!=prior_css or public(p)!=existing: raise ValueError("asset name collision")
                dest=backup/p;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(existing)
        changed=[]
        try:
            for p,raw in ASSETS.items():
                existing=optional(ftp,p)
                if existing is None: put(ftp,p,raw)
                elif p==css_path and existing==prior_css:
                    css_changed=True;put(ftp,p,raw)
                elif existing!=raw: raise ValueError("concurrent asset change")
                if public(p)!=raw: raise ValueError("asset HTTPS mismatch: "+p)
            for p,raw in new.items():
                if read(ftp,p)!=old[p]: raise ValueError("concurrent change: "+p)
                if raw!=old[p]:
                    changed.append(p);put(ftp,p,raw)
            for p,raw in new.items():
                if public(p)!=raw: raise ValueError("HTML HTTPS mismatch: "+p)
                print("VERIFIED",p,flush=True)
        except Exception:
            if css_changed and optional(ftp,css_path)==ASSETS[css_path]: put(ftp,css_path,prior_css)
            for p in reversed(changed):
                if optional(ftp,p)==new[p]: put(ftp,p,old[p])
            raise
    print("PASS: 18 pages and 2 scroll assets verified via FTPS and HTTPS",flush=True)
if __name__=="__main__": main()
