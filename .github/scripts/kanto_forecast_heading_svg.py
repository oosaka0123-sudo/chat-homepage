"""Patch only the two forecast heading icons on the nine live Kanto spot pages."""
import ftplib, io, os, pathlib, re, ssl, sys, time, uuid
from urllib.request import Request, urlopen
SPOTS=('kugenuma','yuigahama','oarai-onuki','kashima-hirai','katakai','ichinomiya','taito','onjuku','kamogawa-maruki')
ROOT='/kanto/'
SITE='https://kanto.rss7.net/'
RAW='⌁'.encode()
SVGS={
    b'forecast': b'<svg width="16" height="16" viewBox="0 0 18 18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" data-ks-heading-icon="forecast"><path d="M2 7c2.3 0 2.3-2 4.7-2s2.3 2 4.6 2 2.4-2 4.7-2M2 12c2.3 0 2.3-2 4.7-2s2.3 2 4.6 2 2.4-2 4.7-2"/></svg>',
    b'daily': b'<svg width="16" height="16" viewBox="0 0 18 18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" data-ks-heading-icon="daily"><rect x="3" y="4.5" width="12" height="10.5" rx="1.5"/><path d="M6 3v3m6-3v3M3 8h12"/></svg>',
}
LIMIT=2*1024*1024

def require(ok, reason):
    if not ok: raise RuntimeError(reason)

def transform(body):
    out=body
    for key, svg in SVGS.items():
        anchor=b'<span class="section-icon" aria-hidden="true">'
        close=b'</span><h2 id="'+key+b'-title">'
        old=anchor+RAW+close; new=anchor+svg+close
        require(out.count(old)+out.count(new)==1, 'Not exactly one recognized heading: '+key.decode())
        if out.count(old):
            out=out.replace(old,new,1)
    restored=out
    for key, svg in SVGS.items():
        old=b'<span class="section-icon" aria-hidden="true">'+RAW+b'</span><h2 id="'+key+b'-title">'
        new=old.replace(RAW,svg,1)
        require(out.count(new)==1,'Missing scoped SVG')
        if old in body: restored=restored.replace(new,old,1)
    require(restored==body,'Changes outside the two icon spans')
    return out

def verify_page(raw, name):
    require(raw.count(b'id="forecast-title"')==1 and raw.count(b'id="daily-title"')==1,'Invalid forecast headings: '+name)
    require(b'data-forecast' in raw and b'id="daily-forecast"' in raw and b'KS-MODEL:' in raw,'Missing graph/model markup: '+name)

def test():
    html=b'<main><span class="section-icon" aria-hidden="true">'+RAW+b'</span><p>another feature</p>'
    for key in SVGS:
        html+=b'<span class="section-icon" aria-hidden="true">'+RAW+b'</span><h2 id="'+key+b'-title">Keep</h2>'
    html+=b'</main>'
    new=transform(html)
    require(new.count(RAW)==1 and new.count(b'<svg')==2 and transform(new)==new,'Icon isolation/idempotence failed')
    for malformed in (html.replace(b'forecast-title',b'unknown'),html+html):
        try:transform(malformed)
        except RuntimeError:continue
        raise RuntimeError('Malformed headings were accepted')

def ftp():
    conn=ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=25)
    conn.connect('ftp.lolipop.jp',21)
    conn.login(os.environ['FTP_USER'],os.environ['FTP_PASSWORD'])
    conn.prot_p()
    return conn

def get(conn, path):
    b=io.BytesIO()
    conn.retrbinary('RETR '+ROOT+path,b.write)
    require(0 < b.tell() < LIMIT,'Unexpected file size: '+path)
    return b.getvalue()

def put(conn,path,data):
    stage=path+'.ks-heading-'+uuid.uuid4().hex+'.tmp'
    renamed=False
    try:
        conn.storbinary('STOR '+ROOT+stage,io.BytesIO(data))
        require(get(conn,stage)==data,'Staging mismatch: '+path)
        conn.rename(ROOT+stage,ROOT+path)
        renamed=True
    finally:
        if not renamed:
            try:conn.delete(ROOT+stage)
            except ftplib.all_errors:pass
    require(get(conn,path)==data,'FTPS readback mismatch: '+path)

def web(path):
    route='' if path=='index.html' else path.removesuffix('index.html')
    addr=SITE+route+'?ks_heading_verify='+uuid.uuid4().hex
    headers={'User-Agent':'KantoSurferHeadingVerification/1.0','Cache-Control':'no-cache'}
    error=None
    for i in range(3):
        try:
            with urlopen(Request(addr,headers=headers),timeout=15) as r:
                data=r.read(LIMIT)
                require(r.status==200 and r.url.split('?')[0]==SITE+route and 0 < len(data) < LIMIT,'Unsafe website response: '+path)
                return data
        except (OSError,RuntimeError) as e:
            error=e
            if i<2:time.sleep(2)
    raise RuntimeError('HTTPS verification failed: '+path) from error

def main():
    test()
    if sys.argv[1:]==['--self-test']:
        print('PASS: exact two-icon change, unrelated glyph retained, duplicate and missing guards')
        return
    mode=os.environ['MODE']
    require(mode in ('preflight','publish'),'Invalid mode')
    require(os.environ['APPROVED_SHA']==os.environ['GITHUB_SHA'] and os.environ['GITHUB_REF']=='refs/heads/main','Expected exact approved main SHA')
    paths=[f'spots/{p}/index.html' for p in SPOTS]
    protect=('index.html','styles.css','app.js')
    keep={p:web(p) for p in protect}
    before={}; after={}
    with ftp() as f:
        for p in paths:
            before[p]=get(f,p)
            require(web(p)==before[p],'Live differs from FTPS: '+p)
            verify_page(before[p],p)
            after[p]=transform(before[p])
            backup=pathlib.Path('heading-rollback')/p
            backup.parent.mkdir(parents=True,exist_ok=True)
            backup.write_bytes(before[p])
        changed=[p for p in paths if before[p]!=after[p]]
        require(len(changed) in (0,9),'Mixed live icon versions; refuse publishing')
        print(f'PREFLIGHT OK: {len(paths)} spot pages verified; {len(changed)} changed; only the two forecast heading icons',flush=True)
        if mode=='preflight':return
        touched=[]
        try:
            for p in changed:
                require(get(f,p)==before[p],'Concurrent edit: '+p)
                touched.append(p)
                put(f,p,after[p])
            for p in paths: require(web(p)==after[p],'Production bytes do not match: '+p)
            for p in protect: require(web(p)==keep[p],'Protected path changed: '+p)
            print('PUBLISH OK: 18 heading SVGs on nine spot pages; homepage, shared CSS and app JS unchanged',flush=True)
        except Exception:
            failed=[]
            with ftp() as rollback:
                for p in reversed(touched):
                    try:
                        if get(rollback,p)==after[p]: put(rollback,p,before[p])
                        require(web(p)==before[p],'Rollback verification failed: '+p)
                    except Exception: failed.append(p)
            print('Rollback '+('failed: '+', '.join(failed) if failed else 'verified'),flush=True)
            raise

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print(str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__,file=sys.stderr)
        sys.exit(1)
