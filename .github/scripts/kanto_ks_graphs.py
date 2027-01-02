"""Kanto graph-only manual release, using the verified Kanto main commit.
Preserve the live HTML outside exact graph markers and app script tags.
No shared app.js, forecast data, ranking, blog, guide or schedule writes.
"""
import ftplib, hashlib, io, json, os, pathlib, re, ssl, subprocess, sys, tempfile, time, uuid
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit

SPOTS=('kugenuma','yuigahama','oarai-onuki','kashima-hirai','katakai','ichinomiya','taito','onjuku','kamogawa-maruki')
ROOT='/kanto/'
SITE='https://kanto.rss7.net/'
SOURCE=pathlib.Path('kanto-src').resolve()
COMMIT='7080a22328791acdb49708496cf65900eff4c036'
REL='prototype/spot-forecast/app.js'
PANEL=b'<div class="forecast-panel" id="panel-forecast" aria-labelledby="forecast-title">'
ASIDE=b'<aside class="verified-observation" data-observation hidden aria-live="polite">'
NOTE=b'<p class="forecast-note" id="forecast-note" data-forecast-note>'
SCRIPT=re.compile(rb'<script\b[^>]*\bsrc="([^"]+)"[^>]*></script>')
LIMIT=2*1024*1024
PILOT='spots/kugenuma/app-pilot-a0a4193.js'
PILOT_HASH='8c83a0f09907'

def require(ok,message):
    if not ok: raise RuntimeError(message)

def short(data): return hashlib.sha256(data).hexdigest()[:12]

def git(*args):
    return subprocess.check_output(['git','-C',str(SOURCE),*args])

def assets():
    require(git('rev-parse','HEAD').decode().strip()==COMMIT,'Unexpected source commit')
    base=git('show','HEAD^:'+REL)
    require(short(base)=='a70d83f46ebe','Unexpected baseline app')
    folder=SOURCE/'prototype/spot-forecast'
    return base,(folder/'app.js').read_bytes(),(folder/'ks-graphs.html').read_bytes(),(folder/'ks-graphs.css').read_bytes(),(folder/'ks-graphs.js').read_bytes()

def one_replace(raw, old, new):
    require(raw.count(old)==1,'Expected exactly one graph marker')
    return raw.replace(old,new,1)

def app_tag(raw, slug):
    matches=[m for m in SCRIPT.finditer(raw) if re.fullmatch(rb'(?:../../|/)?app\.js(?:\?[^"]*)?|app-pilot-a0a4193\.js',m.group(1))]
    require(len(matches)==1,'Expected one existing app script: '+slug)
    m=matches[0]
    path=urlsplit(urljoin(SITE+'spots/'+slug+'/',m.group(1).decode())).path.lstrip('/')
    require(path=='app.js' or slug=='kugenuma' and path==PILOT,'Unexpected app path')
    return m.group(0),path

def transform(raw, slug, markup, css_path, js_path, app_path):
    require(b'id="ks-graphs"' not in raw and b'ksg-legacy' not in raw,'Already or partially migrated: '+slug)
    tag,_=app_tag(raw,slug)
    require(raw.count(PANEL)==raw.count(ASIDE)==raw.count(NOTE)==1 and raw.index(PANEL)<raw.index(ASIDE)<raw.index(NOTE),'Invalid graph section: '+slug)
    require(b'data-default-spot="'+slug.replace('-','_').encode()+b'"' in raw,'Incorrect spot: '+slug)
    links=(
        b'<link rel="stylesheet" href="/'+css_path.encode()+b'">'
        b'<script defer src="/'+js_path.encode()+b'"></script>'
        b'<script defer src="/'+app_path.encode()+b'"></script>'
    )
    out=one_replace(raw,tag,links)
    out=one_replace(out,PANEL,PANEL+markup+b'<div class="ksg-legacy" hidden>')
    out=one_replace(out,ASIDE,b'</div>'+ASIDE)
    out=one_replace(out,NOTE,NOTE[:-1]+b' hidden>')
    # Reversibility proves that every unrelated byte of the live page is preserved.
    back=one_replace(out,links,tag)
    back=one_replace(back,PANEL+markup+b'<div class="ksg-legacy" hidden>',PANEL)
    back=one_replace(back,b'</div>'+ASIDE,ASIDE)
    back=one_replace(back,NOTE[:-1]+b' hidden>',NOTE)
    require(back==raw,'Non-graph HTML changed')
    return out

def variant(old,base,new):
    if old==base:return new
    require(short(old)==PILOT_HASH,'Unexpected legacy pilot app version')
    patch=git('diff','HEAD^','HEAD','--',REL)
    with tempfile.TemporaryDirectory() as tmp:
        p=pathlib.Path(tmp)/REL
        p.parent.mkdir(parents=True)
        p.write_bytes(old)
        subprocess.run(['git','apply','--check','--whitespace=nowarn','-'],cwd=tmp,input=patch,check=True)
        subprocess.run(['git','apply','--whitespace=nowarn','-'],cwd=tmp,input=patch,check=True)
        return p.read_bytes()

def self_test():
    base,new,markup,css,js=assets()
    sample=(b'<head><script defer src="../../app.js?v=old"></script></head>'
            b'<main data-default-spot="kugenuma">'+PANEL+b'<nav>old tabs</nav>'+ASIDE+
            b'</aside></div>'+NOTE+b'old note</p><p>keep blog</p></main>')
    result=transform(sample,'kugenuma',markup,'ks-graph-test.css','ks-graph-test.js','ks-graph-test-app.js')
    require(b'keep blog' in result and result.count(b'id="ks-graphs"')==1,'Scope self-test failed')
    require(variant(base,base,new)==new,'App self-test failed')
    for bad in (sample+sample,sample.replace(ASIDE,b''),sample.replace(b'data-default-spot="kugenuma"',b'data-default-spot="taito"')):
        try:transform(bad,'kugenuma',markup,'a.css','b.js','c.js')
        except RuntimeError:continue
        raise RuntimeError('Unsafe input accepted')
    print('PASS exact scope, reversible graph HTML, source commit, malformed input guards',flush=True)

def ftp():
    conn=ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=25)
    conn.connect('ftp.lolipop.jp',21)
    conn.login(os.environ['FTP_USER'],os.environ['FTP_PASSWORD'])
    conn.prot_p()
    return conn

def get(conn,path,optional=False):
    b=io.BytesIO()
    try:conn.retrbinary('RETR '+ROOT+path,b.write)
    except ftplib.error_perm as exc:
        if optional and str(exc).startswith('550'):return None
        raise
    require(0<b.tell()<LIMIT,'Invalid FTP length: '+path)
    return b.getvalue()

def put(conn,path,data):
    stage=path+'.ks-graph-'+uuid.uuid4().hex+'.tmp'
    renamed=False
    try:
        conn.storbinary('STOR '+ROOT+stage,io.BytesIO(data))
        require(get(conn,stage)==data,'Stage mismatch: '+path)
        conn.rename(ROOT+stage,ROOT+path)
        renamed=True
    finally:
        if not renamed:
            try:conn.delete(ROOT+stage)
            except ftplib.all_errors:pass
    require(get(conn,path)==data,'FTP readback mismatch: '+path)

def web(path,optional=False):
    route=path.removesuffix('index.html') if path.endswith('index.html') else path
    addr=SITE+route+'?ks_graph_verify='+uuid.uuid4().hex
    try:
        with urlopen(Request(addr,headers={'Cache-Control':'no-cache','User-Agent':'KantoGraphVerify/1.0'}),timeout=20) as r:
            raw=r.read(LIMIT)
            require(r.status==200 and r.url.split('?')[0]==SITE+route and 0<len(raw)<LIMIT,'Unsafe HTTP response: '+path)
            return raw
    except HTTPError as exc:
        if optional and exc.code==404:return None
        raise

def verify_web(path,expected):
    for i in range(4):
        if web(path,optional=expected is None)==expected:return
        time.sleep(2)
    raise RuntimeError('Production byte verification failed: '+path)

def public_read(conn,path,optional=False):
    raw=get(conn,path,optional)
    require(web(path,optional)==raw,'FTP and HTTPS differ: '+path)
    return raw


SYNC_PAGE='spots/kugenuma/index.html'
SYNC_OLD='ks-graphs-app-a1a24bc6ab14.js'
SYNC_NEW='ks-graphs-app-57dbd26e5db0.js'
SYNC_OLD_SHA='a1a24bc6ab1461c70cebd20d093d3fd49ef1994aa24137b7c50361e8a20b4447'
SYNC_NEW_SHA='57dbd26e5db02763da011392ef639a843496d3f9dd66b5cc0d5c921827b32e1e'

def full_sha(raw):
    return hashlib.sha256(raw).hexdigest()

def sync_candidate(raw):
    require(raw.count(b'data-default-spot="kugenuma"')==1 and raw.count(b'id="ks-graphs"')==1,
            'Unexpected Kugenuma graph markup')
    old=b'<script defer src="/'+SYNC_OLD.encode()+b'"></script>'
    new=b'<script defer src="/'+SYNC_NEW.encode()+b'"></script>'
    if raw.count(new)==1 and raw.count(old)==0:
        return raw
    require(raw.count(old)==1 and raw.count(new)==0,'Unexpected Kugenuma graph script reference')
    changed=one_replace(raw,old,new)
    require(one_replace(changed,new,old)==raw,'Non-script content changed')
    return changed

def verify_sync_approval(before,after,expected_baseline,expected_target):
    require(re.fullmatch('[0-9a-f]{64}',expected_baseline) is not None and
            re.fullmatch('[0-9a-f]{64}',expected_target) is not None,
            'Publish requires both preflight SHA-256 values')
    require(full_sha(before)==expected_baseline,'Baseline changed; rerun preflight')
    require(full_sha(after)==expected_target,'Target changed; rerun preflight')

def sync_self_test():
    page=b'<main data-default-spot="kugenuma"><div id="ks-graphs"></div><script defer src="/'+SYNC_OLD.encode()+b'"></script><p>keep</p></main>'
    after=sync_candidate(page)
    require(after!=page and sync_candidate(after)==after,'Idempotence failed')
    verify_sync_approval(page,after,full_sha(page),full_sha(after))
    for baseline,target in (('',full_sha(after)),(full_sha(page),''),
                            ('0'*64,full_sha(after)),(full_sha(page),'0'*64),
                            ('invalid',full_sha(after)),(full_sha(page),'invalid')):
        try: verify_sync_approval(page,after,baseline,target)
        except RuntimeError: continue
        raise RuntimeError('Unsafe approval digest accepted')
    print('PASS exact baseline and target approval; missing/mismatched/malformed values rejected',flush=True)
    for bad in (page+page,page.replace(b'kugenuma',b'taito'),page.replace(SYNC_OLD.encode(),b'unknown.js')):
        try: sync_candidate(bad)
        except RuntimeError: continue
        raise RuntimeError('Unsafe Kugenuma fixture accepted')

def sync_kugenuma(mode,new_source):
    require(full_sha(new_source)==SYNC_NEW_SHA,'Pinned source graph app changed')
    with ftp() as conn:
        old_asset=public_read(conn,SYNC_OLD)
        new_asset=public_read(conn,SYNC_NEW)
        require(full_sha(old_asset)==SYNC_OLD_SHA and new_asset==new_source,'Published graph assets are not the reviewed versions')
        before=public_read(conn,SYNC_PAGE)
        after=sync_candidate(before)
        baseline=full_sha(before)
        print('Kugenuma baseline SHA-256: '+baseline,flush=True)
        print('Kugenuma target SHA-256: '+full_sha(after),flush=True)
        print('Kugenuma writes: '+str(int(before!=after)),flush=True)
        if mode=='kugenuma-preflight': return
        verify_sync_approval(before,after,os.environ.get('APPROVED_BASELINE',''),os.environ.get('APPROVED_TARGET',''))
        if before==after: return
        require(public_read(conn,SYNC_PAGE)==before,'Concurrent edit; stop')
        try:
            put(conn,SYNC_PAGE,after)
            verify_web(SYNC_PAGE,after)
            require(public_read(conn,SYNC_NEW)==new_asset and public_read(conn,SYNC_OLD)==old_asset,'Graph asset changed during release')
            print('PUBLISH OK: only Kugenuma script reference changed, FTP/HTTPS match',flush=True)
        except Exception:
            with ftp() as rollback:
                current=get(rollback,SYNC_PAGE)
                if current==after: put(rollback,SYNC_PAGE,before)
                require(public_read(rollback,SYNC_PAGE)==before,'Rollback mismatch or concurrent edit')
            print('Kugenuma rollback verified',flush=True)
            raise

def main():
    self_test()
    sync_self_test()
    if sys.argv[1:]==['--self-test']:return
    mode=os.environ['MODE']
    require(mode in ('preflight','publish'),'Bad mode')
    require(os.environ['GITHUB_REF']=='refs/heads/main' and os.environ['APPROVED_SHA']==os.environ['GITHUB_SHA'],'Expected approved main')
    base,new,markup,css,js=assets()
    return sync_kugenuma('kugenuma-'+mode,new)
if __name__=='__main__':
    try:main()
    except Exception as exc:
        print(str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__,file=sys.stderr)
        sys.exit(1)
