"""One-off static rollover patch: verify old public bytes, stage new files, rollback on failure."""
import concurrent.futures,datetime as dt,ftplib,hashlib,io,json,os,ssl,sys
from pathlib import Path,PurePosixPath
from urllib.request import Request,urlopen
HERE=Path(__file__).resolve().parent
BASE="https://kyushu.rss7.net/"
DEST="/kyushu"
TOKYO=dt.timezone(dt.timedelta(hours=9))
SLUGS="aoshima eguchihama hatsu hitotsuba ikuragahama kanegahama keya kizakihama koigaura mitoma okuragahama tategami umegahama".split()
EXPECTED={"assets/app.js","index.html"}|{f"spots/{s}/index.html" for s in SLUGS}
OLD="定期更新は準備中です。予報取得から6時間経過、または日本時間の日付変更後は最新データ取得まで表示を保留します。".encode()
NEW="予報は毎時更新予定です。取得から6時間未満で表示日と一致する予報のみ掲載し、期限切れの予報は保留します。日付変更直後は前日取得分に含まれる当日予報を利用する場合があります。".encode()
def req(ok,message):
    if not ok: raise ValueError(message)
def digest(raw):return hashlib.sha256(raw).hexdigest()
def get(p):
    url=BASE+p+"?verify="+str(int(dt.datetime.now(TOKYO).timestamp()))
    with urlopen(Request(url,headers={"Cache-Control":"no-cache","Accept-Encoding":"identity"}),timeout=20) as r:
        req(r.geturl()==url and r.status==200,"HTTP target")
        b=r.read(1_000_001)
    req(len(b)<=1_000_000,"response too large")
    return b
def audit():
    def check(s):
        try:
            d=json.loads(get("data/"+s+".json"));t=dt.datetime.fromisoformat(d["retrieved"]);now=dt.datetime.now(TOKYO)
            req(d["id"]==s and d["marine"]["daily"]["time"][0]==now.date().isoformat(),"date or ID")
            req(dt.timedelta(0)<=now-t<dt.timedelta(hours=6),"expired")
            req(len(d["daytime_daily"])==10,"daily rows")
            return s,t.isoformat()
        except Exception as e:return s,"ERROR "+type(e).__name__+" "+str(e)[:80]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool: rows=list(pool.map(check,SLUGS))
    for s,t in rows:print(s,t,flush=True)
    req(all(not t.startswith("ERROR") for _,t in rows),"freshness audit failed")
    print("PASS 13/13 current-date fresh forecasts",flush=True)
def target():
    meta=json.loads((HERE/"old-static.json").read_text("utf-8"))
    req(set(meta)==EXPECTED,"static file scope")
    js=(HERE/"app.js").read_bytes()
    req(hashlib.sha1(b"blob "+str(len(js)).encode()+b"\0"+js).hexdigest()=="f1b705e61f242f4b07a22a2e23f3cd2b4776345d","JS blob mismatch")
    old={};new={}
    for p in sorted(EXPECTED):
        b=get(p)
        if p=="assets/app.js":
            if b==js: continue
            req(len(b)==meta[p]["bytes"] and digest(b)==meta[p]["sha256"],"old JS mismatch")
            updated=js
        else:
            if NEW in b:continue
            req(len(b)==meta[p]["bytes"] and digest(b)==meta[p]["sha256"] and b.count(OLD)==1,"old HTML mismatch "+p)
            updated=b.replace(OLD,NEW)
            req(b'content="noindex,nofollow"' in updated,"index guard")
        old[p]=b;new[p]=updated
    print("Static update scope:",len(new),"files",flush=True)
    return old,new
def connect():
    ftp=ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=25)
    ftp.connect("ftp.lolipop.jp",21);ftp.login(os.environ["KYUSHU_FTP_USER"],os.environ["KYUSHU_FTP_PASSWORD"]);ftp.prot_p()
    ftp.cwd(DEST);req(ftp.pwd().rstrip("/")==DEST,"destination")
    return ftp
def enter(ftp,p):
    f=PurePosixPath(p);parent=str(f.parent);dest=DEST if parent=="." else DEST+"/"+parent
    ftp.cwd(dest);req(ftp.pwd().rstrip("/")==dest,"directory")
    return f.name
def read(ftp,p):
    name=enter(ftp,p);b=bytearray()
    def cb(c):
        req(len(b)+len(c)<=1_000_000,"oversize");b.extend(c)
    ftp.retrbinary("RETR "+name,cb);return bytes(b)
def stage(ftp,p,b):
    name=enter(ftp,p);tmp=".ks-midnight-"+digest(b)+"-"+name+".part"
    req(tmp not in {n for n,f in ftp.mlsd() if f.get("type")=="file"},"unexpected staging file")
    ftp.storbinary("STOR "+tmp,io.BytesIO(b))
    req(read(ftp,str(PurePosixPath(p).with_name(tmp)))==b,"staging mismatch")
    return tmp
def replace(ftp,p,tmp,old,new):
    req(read(ftp,p)==old,"concurrent update")
    name=enter(ftp,p);ftp.rename(tmp,name);req(read(ftp,p)==new,"rename mismatch")
def publish():
    req(os.environ.get("CONFIRM_KYUSHU")=="kyushu.rss7.net","confirmation")
    old,new=target()
    if not new:return
    touched=[];staged={};order=sorted(new,key=lambda p:p=="assets/app.js")
    with connect() as ftp:
        for p,b in old.items():req(read(ftp,p)==b,"old FTPS bytes "+p)
        try:
            for p in order:staged[p]=stage(ftp,p,new[p])
            for p in order:
                touched.append(p);replace(ftp,p,staged[p],old[p],new[p])
            for p in order:req(get(p)==new[p],"public mismatch "+p)
        except Exception:
            print("Static release failed; attempting rollback",flush=True)
            with connect() as restore:
                for p in reversed(touched):
                    actual=read(restore,p)
                    if actual==old[p]:continue
                    req(actual==new[p],"unexpected concurrent update")
                    tmp=stage(restore,p,old[p]);replace(restore,p,tmp,new[p],old[p])
                for p in order:req(get(p)==old[p],"rollback public mismatch")
            raise
    print("PASS static rollover patch HTTPS verification",flush=True)
if __name__=="__main__":
    try:
        mode=sys.argv[1]
        if mode=="audit":audit()
        elif mode=="check":target()
        elif mode=="publish":publish()
        else:raise ValueError("invalid mode")
    except Exception as e:
        print("Stopped:",type(e).__name__,str(e)[:180],file=sys.stderr);sys.exit(1)
