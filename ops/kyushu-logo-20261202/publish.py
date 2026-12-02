"""Guarded Kyushu-only logo publication. No forecast, SEO, CSS or other site writes."""
import argparse, ftplib, io, os, re, ssl, time, urllib.request
from pathlib import Path
BASE=Path(__file__).parent
HOST="ftp.lolipop.jp"
ROOT="/kyushu"
URL="https://kyushu.rss7.net/"
SPOTS="kizakihama okuragahama keya aoshima eguchihama koigaura kanegahama hitotsuba hatsu ikuragahama mitoma tategami umegahama".split()
PAGES=["index.html"]+[f"spots/{s}/index.html" for s in SPOTS]+[f"{s}/index.html" for s in ("about","privacy","contact","contact/thanks")]
ASSETS={f"assets/{p.name}":p.read_bytes() for p in (BASE/"ks-logo-20261202.png",BASE/"ks-favicon-20261202.svg")}
OLD=b'<span class="brand-mark">KS</span>'
NEW=b'<img class="brand-mark" src="/assets/ks-logo-20261202.png" alt="KS" width="54" height="36" style="display:block;object-fit:contain;align-self:center">'
ICON=b'<link rel="icon" type="image/svg+xml" href="/assets/ks-favicon-20261202.svg">'
def patch(raw):
    if raw.count(NEW)==1 and raw.count(ICON)==1 and OLD not in raw: return raw
    if raw.count(OLD)!=1 or raw.count(b"</head>")!=1 or re.search(rb'<link[^>]+rel=["\x27](?:shortcut )?icon["\x27]',raw,re.I):
        raise ValueError("unexpected existing header or favicon; refused")
    return raw.replace(OLD,NEW,1).replace(b"</head>",ICON+b"</head>",1)
def public(path):
    req=urllib.request.Request(URL+path+"?kslogo="+str(time.time_ns()),headers={"Cache-Control":"no-cache","User-Agent":"Kyushu-logo-verification/1.0"})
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
    stage=path+".kslogo-20261202.part"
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
    assert patch(b"<head></head>"+OLD)==b"<head>"+ICON+b"</head>"+NEW
    assert patch(patch(b"<head></head>"+OLD))==patch(b"<head></head>"+OLD)
    assert ASSETS["assets/ks-logo-20261202.png"].startswith(b"\x89PNG\r\n\x1a\n")
    if args.check_only: print("PASS: exact header-only patch, 18 pages, two assets");return
    if os.environ.get("CONFIRM_KYUSHU")!="kyushu.rss7.net": raise ValueError("wrong target")
    backup=Path("kyushu-logo-backup");backup.mkdir(exist_ok=True)
    with ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=25) as ftp:
        ftp.connect(HOST,21);ftp.login(os.environ["KYUSHU_FTP_USER"],os.environ["KYUSHU_FTP_PASSWORD"]);ftp.prot_p();ftp.cwd(ROOT)
        if ftp.pwd().rstrip("/")!=ROOT: raise ValueError("wrong FTP folder")
        old={p:read(ftp,p) for p in PAGES}
        for p,raw in old.items():
            if public(p)!=raw: raise ValueError("public/FTPS mismatch: "+p)
            dest=backup/p;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
        new={p:patch(raw) for p,raw in old.items()}
        for p,raw in ASSETS.items():
            existing=optional(ftp,p)
            if existing is not None and existing!=raw: raise ValueError("asset name collision")
        changed=[]
        try:
            for p,raw in ASSETS.items():
                if optional(ftp,p) is None: put(ftp,p,raw)
                if public(p)!=raw: raise ValueError("asset HTTPS mismatch: "+p)
            for p,raw in new.items():
                if read(ftp,p)!=old[p]: raise ValueError("concurrent change: "+p)
                if raw!=old[p]:
                    changed.append(p);put(ftp,p,raw)
            for p,raw in new.items():
                if public(p)!=raw: raise ValueError("HTML HTTPS mismatch: "+p)
                print("VERIFIED",p,flush=True)
        except Exception:
            for p in reversed(changed):
                if optional(ftp,p)==new[p]: put(ftp,p,old[p])
            raise
    print("PASS: 18 pages and 2 logo assets verified via FTPS and HTTPS",flush=True)
if __name__=="__main__": main()
