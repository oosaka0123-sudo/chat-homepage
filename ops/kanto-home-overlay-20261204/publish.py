"""Kanto home overlay. Preserve current model/research and never write other pages."""
import argparse, concurrent.futures, hashlib, json, os, re, sys, time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request,urlopen

HERE=Path(__file__).resolve().parent
TARGET="https://kanto.rss7.net/"
ANCHOR=b'    <!-- KS-MODEL:ranking:START -->'
MEDIA=tuple(f'media/ko-home-0{i}.mp4' for i in (1,2,3))
ASSETS=MEDIA+('media/ko-home-overlay-v1.css','media/ko-home-overlay-v1.js')
FILES=ASSETS+('index.html',)
KEEP=('styles.css','app.js','scroll-effects.css','scroll-effects.js','guides/kugenuma/index.html','spots/taito/index.html','kanto-app-manifest.json','sitemap.xml')
def need(ok,label):
    if not ok: raise RuntimeError(label)
def h(x):return hashlib.sha256(x).hexdigest()
def parts(raw):
    need(raw.count(ANCHOR)==1 and raw.count(b'<!-- KS-MODEL:ranking:END -->')==1,'Unexpected live ranking marker')
    return raw.split(ANCHOR,1)
def plan(raw,old,new):
    prefix,suffix=parts(raw)
    need(re.sub(rb"[ \t]+(?=\n)",b"",prefix) in (old,new),'Unreviewed change above ranking; do not overwrite')
    output=new+ANCHOR+suffix
    need(parts(output)[1]==suffix and output.count(b'ko-full-hero')==1 and output.count(b'<title>')==1,'Scope mismatch')
    return output
def inputs():
    m=json.loads((HERE/'manifest.json').read_bytes())
    a,b=[(HERE/('opening-'+x+'.html')).read_bytes() for x in ('before','after')]
    need(h(a)==m['reviewed_before'] and h(b)==m['reviewed_after'],'Opening fingerprint mismatch')
    files={p.relative_to(HERE/'site').as_posix() for p in (HERE/'site').rglob('*') if p.is_file()}
    need(set(ASSETS)==files==set(m['assets']),'Asset allowlist mismatch')
    out={p:(HERE/'site'/p).read_bytes() for p in ASSETS}
    for p,v in out.items():
        need(h(v)==m['assets'][p] and b.count(('/'+p).encode())==1,'Unverified asset: '+p)
        if p in MEDIA: need(v[4:8]==b'ftyp' and 0<=v.find(b'moov')<v.find(b'mdat'),'MP4 not Fast Start')
    x=b'<section id="ks-model-ranking"><p>new model</p></section><!-- KS-MODEL:ranking:END --><footer>untouched</footer>'
    need(plan(a+ANCHOR+x,a,b)==b+ANCHOR+x and plan(b+ANCHOR+x,a,b)==b+ANCHOR+x,'Model fixture failure')
    try: plan(a+b'changed'+ANCHOR+x,a,b)
    except RuntimeError: pass
    else: raise RuntimeError('Unreviewed layout did not stop release')
    return a,b,out
def public(path,allow_absent=False,range_fixture=None):
    need(path in FILES+KEEP,'HTTPS path outside allowlist')
    expected=TARGET+path.removesuffix('index.html')
    headers={'Cache-Control':'no-cache','Accept-Encoding':'identity','User-Agent':'KantoHomeOverlayVerification/1.0'}
    if range_fixture is not None:headers['Range']='bytes=0-31'
    request=Request(expected+'?ks_release='+str(time.time_ns()),headers=headers)
    try:
        with urlopen(request,timeout=30) as r:
            need(r.url.split('?')[0]==expected and r.status==(206 if range_fixture is not None else 200),'Unexpected response: '+path)
            expected_type={'mp4':{'video/mp4'},'css':{'text/css'},'js':{'application/javascript','text/javascript'}}.get(path.rsplit('.',1)[-1])
            if path in ASSETS:need(r.headers.get_content_type() in expected_type,'MIME mismatch: '+path)
            if range_fixture is not None:
                need(r.headers.get('Content-Range')==f'bytes 0-31/{len(range_fixture)}' and r.read(33)==range_fixture[:32],'Byte range unavailable: '+path)
                return True
            v=r.read(7_000_001);need(len(v)<=7_000_000,'Response exceeds expected size: '+path);return v
    except HTTPError as e:
        if allow_absent and e.code in (404,500):return None
        raise
def protected():
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(public,KEEP))
def release(mode):
    a,b,stage=inputs()
    if mode=='test':
        print('PASS: exact assets, reviewed opening only, future ranking preserved, layout drift rejected')
        return
    sys.path.insert(0,str(HERE.parents[1]/'.github/scripts'))
    import kanto_guide_release as g
    need(g.ROOT=='/kanto' and g.BASE==TARGET and g.model.FTP_USER and g.model.FTP_PASSWORD,'Unverified Kanto target or credentials')
    g.FILES=FILES
    with g.Store() as store:
        need(store.directory('media')=='/kanto/media','Existing media directory required')
        preserve=protected()
        before={p:store.read(p) for p in FILES}
        for p,raw in before.items():
            need(public(p,allow_absent=p in ASSETS and raw is None)==raw,'FTPS/HTTPS mismatch: '+p)
            if p in ASSETS:need(raw in (None,stage[p]),'Existing different asset: '+p)
        stage['index.html']=plan(before['index.html'],a,b)
        print('PREFLIGHT OK: only five new assets and the homepage; current ranking and guide bytes protected',flush=True)
        if mode=='preflight':return
        g.record(Path(os.environ['RUNNER_TEMP'])/'kanto-home-release',before,stage)
        changed=[]
        try:
            for p in FILES:
                need(store.read(p)==before[p],'Concurrent change: '+p)
                if before[p]!=stage[p]:
                    changed.append(p)
                    made=[];store.put(p,stage[p],made);need(not made,'Unexpected directory creation')
                need(store.read(p)==stage[p] and public(p)==stage[p],'Public bytes differ: '+p)
                if p in MEDIA:public(p,range_fixture=stage[p])
            need(protected()==preserve,'Unexpected protected route change')
            print('PUBLISH OK: exact scoped files, three video range checks, protected pages verified',flush=True)
        except Exception:
            with g.Store() as repair:
                for p in reversed(changed):
                    x=repair.read(p)
                    if x!=before[p]:
                        need(x==stage[p],'Manual rollback required: '+p)
                        if before[p] is None:repair.ftp.delete('/kanto/'+p)
                        else:repair.put(p,before[p],[])
                    need(repair.read(p)==before[p] and public(p,allow_absent=before[p] is None)==before[p],'Rollback verification failed: '+p)
            print('ROLLBACK VERIFIED',flush=True)
            raise
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=('test','preflight','publish'))
    release(parser.parse_args().mode)
