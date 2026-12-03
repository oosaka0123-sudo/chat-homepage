import argparse, concurrent.futures, ftplib, hashlib, io, json, os, pathlib, ssl, urllib.request, urllib.error, uuid
D=pathlib.Path(__file__).resolve().parent
BASE="https://tohoku.rss7.net/"
ROOT="/tohoku"
OLD=json.loads((D/"baseline-sha256.json").read_bytes())
PAGES=tuple(k for k in OLD if k.endswith(".html"))
NEW=("ts-favicon.svg","ts-app-180.png","ts-app-192.png","ts-app-512.png","ts-app-manifest.json","ts-install.html")
SCOPE=NEW+tuple(x for x in PAGES if x!="index.html")+("index.html",)
PROTECTED=("robots.txt","styles.css","ts-scroll-motion.css","ts-scroll-motion.js")
LIMIT=200_000
MISSING_500="b5ab639755fa09e4ddd00d82326e8df5160d861de78a357c4f1e410b5b5d52d1"
def require(value, note):
    if not value: raise RuntimeError(note)
def sha(value):
    return hashlib.sha256(value).hexdigest()
def payload():
    site=D/"site"
    require(set(SCOPE)=={p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()} and len(PAGES)==16 and len(SCOPE)==22,"Bad manifest")
    data={p:(site/p).read_bytes() for p in SCOPE}
    for p in PAGES:
        b=data[p]
        prefix="" if p=="index.html" else "../../"
        tags=(f'<link rel="manifest" href="{prefix}ts-app-manifest.json"><meta name="theme-color" content="#17324b"><link rel="apple-touch-icon" sizes="180x180" href="{prefix}ts-app-180.png"><link rel="icon" type="image/svg+xml" sizes="any" href="{prefix}ts-favicon.svg">').encode()
        link=(f'<p class="ts-install-link"><a href="{prefix}ts-install.html">アプリとして追加</a></p>').encode()
        require(b.count(tags)==b.count(link)==1 and sha(b.replace(tags,b"").replace(link,b""))==OLD[p],"Not additive: "+p)
    manifest=json.loads(data["ts-app-manifest.json"])
    require(manifest["display"]=="standalone" and manifest["start_url"]==manifest["scope"]=="./" and {x["src"] for x in manifest["icons"]}=={"ts-app-192.png","ts-app-512.png"},"Manifest metadata")
    for n in (180,192,512):
        b=data[f"ts-app-{n}.png"]
        require(b.startswith(b"\x89PNG\r\n\x1a\n") and int.from_bytes(b[16:20],"big")==int.from_bytes(b[20:24],"big")==n,"PNG not sized")
    require(b'noindex,nofollow' in data["ts-install.html"] and b'<script' not in data["ts-install.html"],"Invalid help")
    return data
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
def public(p,missing=False):
    require(p in SCOPE or p in PROTECTED,"URL outside scope")
    u=BASE+("" if p=="index.html" else p)+"?tsv="+uuid.uuid4().hex
    opener=urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(urllib.request.Request(u,headers={"Accept-Encoding":"identity","Cache-Control":"no-cache"}),timeout=15) as r:
            require(r.status==200 and r.geturl()==u,"Unexpected HTTP response")
            mime=r.headers.get_content_type()
            needed={"html":{"text/html"},"png":{"image/png"},"svg":{"image/svg+xml"},"json":{"application/json","application/manifest+json"}}.get(p.rsplit(".",1)[-1])
            require(not needed or mime in needed,"Unexpected MIME for "+p+": "+mime)
            raw=r.read(LIMIT+1)
            require(0<len(raw)<=LIMIT,"Oversized or empty public file "+p)
            return raw
    except urllib.error.HTTPError as e:
        if missing and (e.code in (404,410) or e.code==500 and sha(e.read(2048))==MISSING_500): return None
        raise
def batch(paths,missing=False):
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        return dict(zip(paths,ex.map(lambda p:public(p,missing),paths)))
def get(ftp,p):
    b=io.BytesIO()
    ftp.retrbinary("RETR "+p,b.write)
    require(b.tell()<=LIMIT,"Oversized FTP file")
    return b.getvalue()
def stage(ftp,p,b):
    tmp=p+".ts-stage-"+uuid.uuid4().hex
    try:
        ftp.storbinary("STOR "+tmp,io.BytesIO(b));require(get(ftp,tmp)==b,"Stage mismatch on "+p)
        ftp.rename(tmp,p)
    finally:
        try: ftp.delete(tmp)
        except ftplib.error_perm: pass
def run(mode):
    candidate=payload()
    if mode=="test":
        print("PASS: 16 additive Tohoku HTML pages and six new app files.")
        return
    require(os.environ.get("CONFIRM_HOST")=="tohoku.rss7.net","Wrong deployment target")
    with ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=25) as ftp:
        ftp.connect("ftp.lolipop.jp",21)
        ftp.login(os.environ["FTP_USER"],os.environ["FTP_PASSWORD"])
        ftp.prot_p();ftp.cwd(ROOT)
        require(ftp.pwd().rstrip("/")==ROOT,"Wrong FTP directory")
        existing={k for k,_ in ftp.mlsd()}
        require(not (existing & set(NEW)),"New name collision on FTP")
        require(all(b is None for b in batch(NEW,True).values()),"New name collision on HTTP")
        old=batch(PAGES)
        protected=batch(PROTECTED)
        for p,b in (old|protected).items():
            require(get(ftp,p)==b and (p not in OLD or sha(b)==OLD[p]),"Pinned origin mismatch: "+p)
        require(sha(protected["robots.txt"])=="1cbdbc6504be7abe1267d01d7f565bfcfe5851ba3f6a3754d1d61c8f8a2c6aa3","Unexpected robots bytes")
        print("Preflight: 16 live pages, six new paths absent, four protected files verified.",flush=True)
        if mode=="preflight": return
        backup=pathlib.Path("tohoku-pwa-public-backup")
        for p,b in old.items():
            dst=backup/p;dst.parent.mkdir(parents=True,exist_ok=True);dst.write_bytes(b)
        touched=[]
        try:
            for p in SCOPE:
                if p in old:
                    require(get(ftp,p)==old[p],"Concurrent source change "+p)
                else:
                    require(p not in {k for k,_ in ftp.mlsd()},"Concurrent asset creation "+p)
                touched.append(p)
                stage(ftp,p,candidate[p])
                require(get(ftp,p)==candidate[p],"FTPS readback failed "+p)
            require(batch(SCOPE)==candidate,"HTTPS byte verification failed")
            require(batch(PROTECTED)==protected,"Protected files changed")
            print("PASS live: 22 app paths exact, 4 protected files unchanged",flush=True)
        except Exception:
            failures=[]
            for p in reversed(touched):
                try:
                    if p in old:
                        current=get(ftp,p)
                        if current==candidate[p]:stage(ftp,p,old[p])
                        require(get(ftp,p)==old[p] and public(p)==old[p],"Rollback mismatch "+p)
                    else:
                        if p in {k for k,_ in ftp.mlsd()} and get(ftp,p)==candidate[p]:ftp.delete(p)
                        require(p not in {k for k,_ in ftp.mlsd()} and public(p,True) is None,"Rollback asset mismatch "+p)
                except Exception:
                    failures.append(p)
            print("Rollback: "+(", ".join(failures) if failures else "verified"),flush=True)
            raise
if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=("test","preflight","publish"))
    run(cli.parse_args().mode)
