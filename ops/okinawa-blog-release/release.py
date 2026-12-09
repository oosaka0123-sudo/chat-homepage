"""Manually release precisely one validated Okinawa blog bundle."""
import ftplib, hashlib, io, json, os, re, ssl, sys, time, unittest, zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4
from xml.etree import ElementTree

ORIGIN = "https://okinawa.rss7.net"
ROOT = "/okinawa"
LIMIT = 1_000_000
JST = timezone(timedelta(hours=9))
INDEX = "blog/index.html"
SITEMAP = "blog/sitemap.xml"
CARD = re.compile(rb'<li><article class="os-journal-card">.*?</article></li>', re.S)
LIST = re.compile(rb'<ul class="os-journal-list"[^>]*>')
PORTRAIT = (b'</article><aside class="os-journal-writer" aria-labelledby="os-journal-writer-title">'
            b'<img src="/media/madoka-01.jpg" width="951" height="857" loading="lazy" alt="">')
PROTECTED = ("/robots.txt", "/sitemap.xml")

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def route(path):
    return "/" + path.removesuffix("index.html")

def paths(day):
    require(date.fromisoformat(day).isoformat() == day, "Invalid issue date")
    return (f"blog/{day}/index.html", INDEX, SITEMAP)

def read_bundle(body, day):
    expected = paths(day)
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        infos = z.infolist()
        require(len(infos) == 3 and {i.filename for i in infos} == set(expected), "Wrong exact ZIP scope")
        require(all(0 < i.file_size <= LIMIT and i.create_system in (0, 3)
                    and i.external_attr >> 28 in (0, 8) for i in infos), "Unexpected ZIP member type/size")
        return {p: z.read(p) for p in expected}

def validate(new, old, day):
    article, _, _ = paths(day)
    require(set(new) == {article, INDEX, SITEMAP} == set(old), "Wrong release scope")
    require(old[article] is None and old[INDEX] is not None, "Refusing to replace an existing article")
    for path in (article, INDEX):
        canonical = f'rel="canonical" href="{ORIGIN + route(path)}"'.encode()
        require(new[path].count(canonical) == 1, "Unexpected canonical")
    body = new[article].replace(PORTRAIT, b'</article>', 1)
    require(b'id="os-weather"' in body and b'#0a1b27' in body and
            not re.search(rb'noindex|<(?:img|picture|video|iframe)\b', body, re.I), "Unpublishable article")
    cards = [c for c in CARD.findall(new[INDEX]) if f'href="{day}/"'.encode() in c]
    require(len(cards) == 1 and len(LIST.findall(old[INDEX])) == 1 and
            LIST.sub(lambda m: m[0] + cards[0], old[INDEX], count=1) == new[INDEX], "Index is not append-only")
    dates = []
    for card in CARD.findall(new[INDEX]):
        matches = re.findall(rb'href="(\d{4}-\d{2}-\d{2})/"', card)
        require(len(matches) == 1, "Invalid index card")
        value = matches[0].decode()
        paths(value)
        dates.append(value)
    require(dates[0] == day and len(dates) == len(set(dates)) and all(d < day for d in dates[1:]),
            "Duplicate or nonchronological article")
    xml = new[SITEMAP]
    require(not re.search(rb'<!DOCTYPE|<!ENTITY', xml, re.I), "Invalid XML")
    root = ElementTree.fromstring(xml)
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    require(root.tag == ns+"urlset" and all(node.tag == ns+"url" and len(node) == 1 and
            node[0].tag == ns+"loc" for node in root), "Unexpected sitemap shape")
    require([node[0].text for node in root] == [ORIGIN+"/blog/"] + [f"{ORIGIN}/blog/{d}/" for d in dates],
            "Sitemap differs from index")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

def http(path):
    request = Request(ORIGIN+path+"?blog-release="+uuid4().hex,
                      headers={"Cache-Control":"no-cache", "Accept-Encoding":"identity"})
    try:
        with build_opener(NoRedirect).open(request,timeout=15) as res:
            body = res.read(LIMIT+1)
            require(len(body) <= LIMIT, "Oversize public response")
            return res.status,body
    except HTTPError as e:
        return e.code,b""

class Store:
    def __init__(self, ftp, day):
        self.ftp, self.allowed = ftp, set(paths(day))

    def directory(self, path):
        require(path in self.allowed, "Unapproved path")
        parent, leaf = path.rsplit("/",1)
        folder = ROOT+"/"+parent
        self.ftp.cwd(ROOT+"/blog")
        require(self.ftp.pwd().rstrip("/") == ROOT+"/blog", "Wrong FTPS blog root")
        if folder != ROOT+"/blog":
            name = parent.split("/")[-1]
            listing = dict(self.ftp.mlsd())
            if name not in listing:
                return None, leaf
            require(listing[name].get("type") == "dir", "Non-directory issue path")
            self.ftp.cwd(folder)
            require(self.ftp.pwd().rstrip("/") == folder, "Wrong FTPS issue path")
        return folder, leaf

    def read_leaf(self, leaf):
        result = io.BytesIO()
        def chunk(data):
            require(result.tell()+len(data) <= LIMIT, "Oversize FTPS response")
            result.write(data)
        self.ftp.retrbinary("RETR "+leaf, chunk)
        return result.getvalue()

    def current(self, path):
        folder,leaf = self.directory(path)
        if folder is None:
            return None
        listing = dict(self.ftp.mlsd())
        if leaf not in listing:
            return None
        require(listing[leaf].get("type") == "file", "Unapproved remote type")
        return self.read_leaf(leaf)

    def replace(self, path, old, new):
        require(self.current(path) == old, "Remote version changed: "+path)
        folder, leaf = self.directory(path)
        if new is None:
            require(folder is not None and old is not None, "Invalid rollback")
            self.ftp.delete(leaf)
            return
        if folder is None:
            self.ftp.mkd(path.split("/")[1])
            folder,leaf = self.directory(path)
            require(folder is not None, "Cannot create issue folder")
        temp = "os-blog-"+uuid4().hex+".stage"
        try:
            self.ftp.storbinary("STOR "+temp,io.BytesIO(new))
            require(self.read_leaf(temp)==new, "Staged bytes differ")
            require(self.current(path)==old, "Remote changed before rename")
            self.ftp.rename(temp,leaf)
        finally:
            self.directory(path)
            if temp in dict(self.ftp.mlsd()):
                self.ftp.delete(temp)

def bind(old, order):
    return digest(json.dumps([[p,digest(old[p]) if old[p] is not None else None] for p in order],
                             separators=(",",":")).encode())

def wait_match(get, target, body):
    for i in range(4):
        status,actual = get(target)
        if (status == 200 and actual == body) or (body is None and status in (403,404)):
            return
        if i < 3: time.sleep(2)
    raise ValueError("Public bytes do not match: "+target)

def execute(store,get,new,day,backup=None,expected=None,wait=wait_match):
    order=paths(day)
    old={p:store.current(p) for p in order}
    validate(new,old,day)
    protected={p:get(p) for p in PROTECTED}
    require(all(v[0]==200 for v in protected.values()), "Protected files unavailable")
    for p in order: wait(get,route(p),old[p])
    baseline=bind(old,order)
    print("Preflight baseline SHA-256:",baseline)
    if backup is None:
        return
    require(baseline==expected,"Baseline changed since approved preflight")
    backup.mkdir(parents=True,exist_ok=False)
    for i,p in enumerate(order):
        if old[p] is not None: (backup/f"{i}.before").write_bytes(old[p])
    (backup/"originals.json").write_text(json.dumps({p: digest(old[p]) if old[p] is not None else None for p in order}))
    attempted=[]
    try:
        for p in order:
            attempted.append(p)
            store.replace(p,old[p],new[p])
            wait(get,route(p),new[p])
        require(all(get(p)==v for p,v in protected.items()),"Root search files changed during release")
    except Exception:
        failures=[]
        for p in reversed(attempted):
            try:
                current=store.current(p)
                if current==new[p]:
                    store.replace(p,new[p],old[p])
                else:
                    require(current==old[p],"Unrelated current version; refusing overwrite")
                wait(get,route(p),old[p])
            except Exception:
                failures.append(p)
        if failures: raise RuntimeError("Manual rollback review required: "+", ".join(failures))
        raise
    print("Verified exact Okinawa blog article, index and sitemap over HTTPS.")

def main():
    mode,day,file,baseline=sys.argv[1:]
    require(mode in ("preflight","publish") and day==datetime.now(JST).date().isoformat(),
            "Wrong mode or issue is not today's JST date")
    payload=Path(file).read_bytes()
    require(len(payload)<=3*LIMIT and digest(payload)==os.environ["BUNDLE_SHA256"], "Bundle hash mismatch")
    new=read_bundle(payload,day)
    with ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=20) as ftp:
        ftp.connect("ftp.lolipop.jp",21)
        ftp.login(os.environ["FTP_USER"],os.environ["FTP_PASSWORD"])
        ftp.prot_p()
        backup=Path(os.environ["RUNNER_TEMP"])/"okinawa-blog-backup" if mode=="publish" else None
        execute(Store(ftp,day),http,new,day,backup,baseline)
if __name__=="__main__": main()
