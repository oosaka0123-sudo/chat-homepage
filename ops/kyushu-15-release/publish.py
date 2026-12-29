"""One-shot, Kyushu-only static 15-point migration. PR mode is read-only.
Preserves latest existing pages by staging from public bytes; never uploads
preview tree wholesale. Existing FTPS destination and concurrency are used.
"""
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import ftplib
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import ssl
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
import stage_15_live as stage

HERE=Path(__file__).resolve().parent
HOST='ftp.lolipop.jp'
ROOT='/kyushu'
BASE='https://kyushu.rss7.net/'
OLD=stage.PAGES|{'robots.txt','sitemap.xml',stage.APP_MANIFEST,'assets/ky-model-best13-v1.js','assets/ky-model-best13-v1.css'}
NEW={f'{g}/{s}/index.html' for g in ('spots','guide') for s in stage.ADDED}|{stage.APP,stage.MAP,stage.MAP_CSS,stage.MODEL,stage.MODEL_CSS}
TARGETS=(OLD-{'assets/ky-model-best13-v1.js','assets/ky-model-best13-v1.css'})|NEW
DATA={f'data/{s}.json' for s in (*stage.OLD,*stage.ADDED)}
NEW_DIRS={str(PurePosixPath(p).parent) for p in NEW if p.endswith('index.html')}
JST=dt.timezone(dt.timedelta(hours=9))
LIMIT=2_000_000

def check(ok,msg):
    if not ok:raise RuntimeError(msg)

def digest(raw):return hashlib.sha256(raw).hexdigest()

def url(path):
    check(path in OLD|NEW|DATA,'Path outside Kyushu release allowlist')
    return BASE+(path.removesuffix('index.html') if path.endswith('index.html') else path)

def fetch(path,absent=False):
    dest=url(path)
    req=Request(dest+'?ks15='+uuid4().hex,headers={'Cache-Control':'no-cache','Accept-Encoding':'identity','User-Agent':'Kyushu15Release/1.0'})
    try:
        with urlopen(req,timeout=30) as r:
            check(r.status==200 and r.geturl().split('?')[0]==dest,'Unexpected HTTPS destination '+path)
            b=r.read(LIMIT+1)
            check(0<len(b)<=LIMIT,'Unexpected HTTPS size '+path)
            return b
    except HTTPError as e:
        # The existing host returns 500 for unpublished paths. This is never
        # interpreted as proof of absence: FTPS MLSD must independently agree.
        if absent and e.code in (403,404,410,500):return None
        raise

def snapshot(paths,allow_absent=()):
    paths=sorted(paths); allow_absent=set(allow_absent)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(paths,pool.map(lambda p:fetch(p,p in allow_absent),paths)))

def check_data(data,now=None):
    now=now or dt.datetime.now(JST)
    check(set(data)==DATA,'Forecast count mismatch')
    stamps=set()
    for p,raw in data.items():
        d=json.loads(raw)
        check(d['id']==PurePosixPath(p).stem,'Forecast ID '+p)
        t=dt.datetime.fromisoformat(d['retrieved'])
        check(t.utcoffset() is not None and dt.timedelta(0)<=now-t<dt.timedelta(hours=1) and t.astimezone(JST).date()==now.astimezone(JST).date(),'Stale forecast '+p)
        stamps.add(t)
        check(len(d['marine']['hourly']['wave_height'])==len(d['marine']['hourly']['wave_period'])==len(d['marine']['hourly']['wave_direction'])==240,'Marine series '+p)
        check(len(d['weather']['hourly']['wind_speed_10m'])==len(d['weather']['hourly']['wind_direction_10m'])==240,'Weather series '+p)
    check(len(stamps)==1,'Mixed forecast generation')
    return stamps.pop()

def prepare(folder):
    old=snapshot(OLD)
    absent=snapshot(NEW,NEW)
    check(all(v is None for v in absent.values()),'New target already publicly exists; refusing one-shot overwrite')
    live=folder/'live';live.mkdir()
    for p,b in old.items():
        f=live/p;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b)
    out=folder/'staged'
    stage.stage(live,HERE/'candidate',HERE/'candidate/blog.html',out)
    manifest=json.loads((out/'manifest.json').read_text())
    check(set(manifest['inputs'])==OLD and set(manifest['targets'])==TARGETS,'Staged file allowlist mismatch')
    after={p:(out/'site'/p).read_bytes() for p in TARGETS}
    for p,b in after.items():
        check(digest(b)==manifest['targets'][p]['after'],'Staged hash mismatch '+p)
    before={**old,**absent}
    for p,b in old.items():check(digest(b)==manifest['inputs'][p],'Input hash mismatch '+p)
    print(f'PLAN OK: {len(OLD)} live inputs; {len(TARGETS)} exact targets; 0 writes.',flush=True)
    return before,after,out

class FTPS:
    def __enter__(self):
        check(os.environ.get('CONFIRM_KYUSHU')=='kyushu.rss7.net','Wrong destination confirmation')
        u,p=os.environ.get('KYUSHU_FTP_USER'),os.environ.get('KYUSHU_FTP_PASSWORD')
        check(bool(u and p),'Kyushu FTPS credentials unavailable')
        self.ftp=ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=35)
        self.ftp.connect(HOST,21);self.ftp.login(u,p);self.ftp.prot_p()
        self.dirs=[]
        return self
    def __exit__(self,*args):
        self.ftp.close()
    def reconnect(self):
        dirs=self.dirs.copy()
        self.ftp.close()
        self.__enter__()
        self.dirs=dirs
    def cwd(self,rel):
        dest=ROOT+('/'+rel if rel!='.' else '')
        self.ftp.cwd(dest)
        check(self.ftp.pwd().rstrip('/')==dest,'FTPS path changed')
    def ensure_parent(self,path,create=False):
        rel=str(PurePosixPath(path).parent)
        if rel not in NEW_DIRS:
            self.cwd(rel);return True
        parent=str(PurePosixPath(rel).parent);name=PurePosixPath(rel).name
        self.cwd(parent)
        entries=dict(self.ftp.mlsd())
        if name not in entries:
            if not create:return False
            self.ftp.mkd(name);self.dirs.append(rel)
        else:check(entries[name].get('type')=='dir','Unexpected target parent '+rel)
        self.cwd(rel)
        return True
    def raw(self,name):
        b=bytearray()
        def chunk(v):
            check(len(b)+len(v)<=LIMIT,'FTPS data too large')
            b.extend(v)
        self.ftp.retrbinary('RETR '+name,chunk)
        return bytes(b)
    def read(self,path):
        check(path in OLD|NEW,'FTPS read outside allowlist')
        if not self.ensure_parent(path):return None
        name=PurePosixPath(path).name;entries=dict(self.ftp.mlsd())
        if name not in entries:return None
        check(entries[name].get('type')=='file','Unexpected FTPS entry '+path)
        return self.raw(name)
    def store(self,path,b):
        check(path in TARGETS,'FTPS write outside allowlist')
        self.ensure_parent(path,True);name=PurePosixPath(path).name
        tmp='.'+name+'.'+uuid4().hex+'.ks15-tmp'
        try:
            self.ftp.storbinary('STOR '+tmp,io.BytesIO(b))
            check(self.raw(tmp)==b,'Staging mismatch '+path)
            self.ftp.rename(tmp,name)
            check(self.raw(name)==b,'Rename verification '+path)
        finally:
            if tmp in dict(self.ftp.mlsd()):self.ftp.delete(tmp)
    def remove_new(self,path,expected):
        check(path in NEW and self.read(path)==expected,'Refusing deletion of unknown content')
        self.ftp.delete(PurePosixPath(path).name)
        check(self.read(path) is None,'New file rollback failed '+path)
    def cleanup_dirs(self):
        for rel in reversed(self.dirs):
            self.cwd(rel)
            if not any(v.get('type') in ('file','dir') for _,v in self.ftp.mlsd()):
                self.cwd(str(PurePosixPath(rel).parent));self.ftp.rmd(PurePosixPath(rel).name)

def order(p):
    if p in NEW and p.startswith('assets/'):return (0,p)
    if p in NEW:return (1,p)
    if p=='index.html':return (3,p)
    if p in ('robots.txt','sitemap.xml',stage.APP_MANIFEST):return (4,p)
    return (2,p)

def transaction(ftp,before,after,verify):
    check(set(before)==OLD|NEW and set(after)==TARGETS,'Unexpected transaction scope')
    for p,b in sorted(before.items()):check(ftp.read(p)==b,'FTPS and HTTPS disagree '+p)
    done=[]
    try:
        for p in sorted(after,key=order):
            if before[p]==after[p]:continue
            check(ftp.read(p)==before[p],'Concurrent modification '+p)
            done.append(p);ftp.store(p,after[p])
            print('Published',p,flush=True)
        verify(after)
    except Exception:
        errors=[]
        if hasattr(ftp,'reconnect'):
            try:ftp.reconnect()
            except Exception:errors.append('FTPS reconnect')
        for p in reversed(done):
            try:
                current=ftp.read(p)
                if current==before[p]:continue
                check(current==after[p],'Concurrent rollback conflict '+p)
                if before[p] is None:ftp.remove_new(p,after[p])
                else:ftp.store(p,before[p])
                check(ftp.read(p)==before[p],'Rollback verification '+p)
            except Exception:errors.append(p)
        try:ftp.cleanup_dirs()
        except Exception:errors.append('new empty directories')
        print('ROLLBACK '+('NEEDS REVIEW: '+', '.join(errors) if errors else 'FTPS VERIFIED'),flush=True)
        raise

def public_verify(after):
    rows=snapshot(after)
    check(rows==after,'Public HTTPS byte verification failed: '+', '.join(p for p in after if rows[p]!=after[p]))
    print(f'PASS {len(rows)}/{len(after)} exact public target files over HTTPS',flush=True)
    check_data(snapshot(DATA))
    from browser_check import run
    run()

def run(mode,folder):
    before,after,staged=prepare(folder)
    if mode=='plan':return
    check(mode=='publish','Unknown mode')
    stamp=check_data(snapshot(DATA));print('PASS 15 current forecasts, same generation',stamp.isoformat(),flush=True)
    backup=Path(os.environ['KS15_BACKUP_DIR']);backup.mkdir(parents=True,exist_ok=False)
    for p,b in before.items():
        if b is not None:
            f=backup/p;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b)
    (backup/'ks15-manifest.json').write_bytes((staged/'manifest.json').read_bytes())
    with FTPS() as ftp:
        transaction(ftp,before,after,public_verify)
    print('PUBLISH OK: existing 13 + 2 new points; 48 exact targets verified.',flush=True)

if __name__=='__main__':
    if len(sys.argv)!=3 or sys.argv[1] not in ('plan','publish'):raise SystemExit('plan|publish and new folder required')
    folder=Path(sys.argv[2]);folder.mkdir(parents=True,exist_ok=False)
    run(sys.argv[1],folder)
