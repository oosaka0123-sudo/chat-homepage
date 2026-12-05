"""Remove misleading numeric driving links from two Kyushu surf locations only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import importlib.util
import io
import os
from pathlib import Path, PurePosixPath
import re
import ssl
from uuid import uuid4

here=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("kyushu_approved", here.parent/"kyushu-surf-guide-20261203"/"publish.py")
base=importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
points={
    "hitotsuba": ("31.9238%2C131.473", "みやざき臨海公園（施設の目印）"),
    "eguchihama": ("31.6586%2C130.316", "江口浜海浜公園（施設の目印）"),
}
paths={f"{kind}/{slug}/index.html" for slug in points for kind in ("spots","guide")}
base.ROUTES=paths
protected={"index.html","guide/index.html","robots.txt","sitemap.xml","spots/aoshima/index.html","guide/aoshima/index.html","spots/koigaura/index.html","guide/koigaura/index.html"}
note="この地点の予報用の位置は、車で行ける目的地・駐車場・入水地点ではありません。"
park="江口浜海浜公園内はサーフィン禁止です。"
jump="施設の目印・現地ルールを確認 →"

def check(ok, message):
    if not ok:
        raise RuntimeError(message)

def read_snapshot(keys):
    keys=sorted(keys)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(keys,pool.map(base.public,keys)))

def one(raw, old, new):
    check(raw.count(old)==1, "Expected unique navigation fragment")
    return raw.replace(old,new,1)

def transform(path, raw):
    check(path in paths,"Path not allowed")
    kind,slug,_=path.split("/")
    coord,landmark=points[slug]
    text=raw.decode("utf-8")
    key="map" if kind=="spots" else "access"
    matches=list(re.finditer(r'<section class="forecast-section(?: ks-guide-section)?" id="'+key+r'">.*?</section>',text,re.S))
    check(len(matches)==1,"Unexpected section count: "+path)
    m=matches[0]
    section=m.group()
    warning=note+(" "+park if slug=="eguchihama" else "")
    if kind=="spots":
        nav="destination="+coord+"&amp;travelmode=driving&amp;dir_action=navigate"
        safe='<div class="ks-access-map"><p class="forecast-note">'+warning+'</p><a class="external" href="/guide/'+slug+'/#access">'+jump+'</a></div>'
        if nav not in section:
            check(safe in section and coord not in section and 'ks-nav-start' not in section, "Unknown spot markup: "+path)
            return raw
        card=re.fullmatch(r'(<section[^>]+><div class="section-title">.*?</div>)(<div class="ks-access-map">.*)</section>',section,re.S)
        check(card and card[2].count('class="ks-nav-start"')==1 and card[2].count('q='+coord)==2,"Unknown spot map: "+path)
        out=card[1]+safe+"</section>"
    else:
        safe='<p class="forecast-note">'+warning+'</p>'
        match=list(re.finditer(r'<div class="ks-guide-coast-map">.*?</div>',section,re.S))
        if not match and safe in section:
            check(coord not in section and landmark+"を地図で見る" in section and "施設までの経路（入水案内ではありません）" in section, "Unknown updated guide: "+path)
            return raw
        check(len(match)==1 and match[0].group().count('q='+coord)==2, "Unknown guide coordinate map: "+path)
        check(section.count('https://www.google.com/maps/search/?api=1&amp;query=')==1 and section.count('https://www.google.com/maps/dir/?api=1&amp;destination=')==1,"Guide facility links changed: "+path)
        check('destination='+coord not in section,"Numeric guide destination")
        out=one(section,match[0].group(),safe)
        out=one(out,'地図で目印を見る <span',landmark+'を地図で見る <span')
        out=one(out,'目印までの経路 <span','施設までの経路（入水案内ではありません） <span')
    check(out!=section and coord not in out and 'ks-nav-start' not in out,"Unsafe navigation retained: "+path)
    return (text[:m.start()]+out+text[m.end():]).encode("utf-8")

def test():
    for path in sorted(paths):
        kind,slug,_=path.split("/")
        coord,landmark=points[slug]
        prefix='<!doctype html><meta name="robots" content="noindex,nofollow"><video muted></video><a href="https://windy.com/?'+coord+'">Windy</a>'
        end='<div id="untouched">UNCHANGED</div>'
        if kind=="spots":
            html='<section class="forecast-section" id="map"><div class="section-title">07</div><div class="ks-access-map"><iframe src="https://www.google.com/maps?q='+coord+'"></iframe><a href="https://www.google.com/maps?q='+coord+'">open</a><a class="ks-nav-start" href="?destination='+coord+'&amp;travelmode=driving&amp;dir_action=navigate">drive</a></div></section>'
        else:
            html='<section class="forecast-section ks-guide-section" id="access"><div class="ks-guide-coast-map"><iframe src="?q='+coord+'"></iframe><a href="?q='+coord+'">open</a></div><div class="ks-guide-actions"><a href="https://www.google.com/maps/search/?api=1&amp;query=Facility">地図で目印を見る <span></span></a><a href="https://www.google.com/maps/dir/?api=1&amp;destination=Facility">目印までの経路 <span></span></a></div></section>'
        old=(prefix+html+end).encode()
        new=transform(path,old)
        check(new.startswith(prefix.encode()) and new.endswith(end.encode()),"Content changed outside access")
        check(transform(path,new)==new,"Not idempotent")
        check(new.count(coord.encode())==1 and note.encode() in new and b'dir_action=navigate' not in new,"Safety text/test failed")
        check((park.encode() in new)==(slug=="eguchihama"),"Park warning scope")
        if kind=="guide":
            check(landmark.encode() in new and b'destination=Facility' in new,"Labeled facility missing")
    print("PASS: only access sections on four routes; fixtures, idempotence and safety wording verified.",flush=True)

def connect():
    f=ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=30)
    f.connect(base.HOST,21)
    f.login(os.environ["KYUSHU_FTP_USER"],os.environ["KYUSHU_FTP_PASSWORD"])
    f.prot_p()
    return f

def clean(ftp,stage):
    if base.find(ftp,stage) is not None:
        ftp.delete(PurePosixPath(stage).name)
    check(base.find(ftp,stage) is None,"Staging cleanup failed")

def put(ftp,path,data,owned):
    check(path in paths,"Write outside allowlist")
    stage=path+"."+uuid4().hex+".ksguide-stage"
    name,tmp=PurePosixPath(path).name,PurePosixPath(stage).name
    check(base.find(ftp,stage) is None,"Existing staging file")
    owned.add(stage)
    ftp.storbinary("STOR "+tmp,io.BytesIO(data))
    check(base.read(ftp,stage)==data,"Staging bytes differ: "+path)
    ftp.rename(tmp,name)
    check(base.read(ftp,path)==data,"FTPS verification failed: "+path)
    clean(ftp,stage)
    owned.remove(stage)

def run(mode):
    test()
    if mode=="test":
        return
    before=read_snapshot(paths)
    after={p:transform(p,before[p]) for p in paths}
    if mode=="public-test":
        check(all(after[p]!=before[p] for p in paths) or after==before,"Mixed deployment state")
        print("PASS: matched four live HTTPS pages; would change only the expected access sections.",flush=True)
        return
    check(os.environ.get("CONFIRM_KYUSHU")=="kyushu.rss7.net","Unknown release destination")
    keep=read_snapshot(protected)
    with connect() as ftp:
        for p in paths:
            check(base.find(ftp,p)==before[p],"HTTPS/FTPS mismatch: "+p)
        check(base.read(ftp,"robots.txt")==keep["robots.txt"],"Robots preflight mismatch")
        check(all(after[p]!=before[p] for p in paths) or after==before,"Mixed deployment state")
        print("PREFLIGHT OK: four existing Kyushu HTML routes only; Windy, forecasts and search settings untouched.",flush=True)
        if mode=="preflight":
            return
        if after==before:
            print("PUBLISH OK: all four HTTPS routes already corrected; no write needed.",flush=True)
            return
        backup=Path("kyushu-access-before")
        backup.mkdir(exist_ok=False)
        for p,data in before.items():
            dest=backup/p
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(data)
        touched,owned=[],set()
        try:
            for p in sorted(paths):
                check(base.find(ftp,p)==before[p],"Concurrent page edit: "+p)
                touched.append(p)
                put(ftp,p,after[p],owned)
            check(read_snapshot(paths)==after,"HTTPS bytes differ after upload")
            check(read_snapshot(protected)==keep,"Protected routes changed")
            print("PUBLISH OK: exactly four HTTPS access sections verified; forecast, robots, sitemap and other pages unchanged.",flush=True)
        except Exception:
            errors=[]
            with connect() as restore:
                for p in reversed(touched):
                    try:
                        current=base.find(restore,p)
                        if current==after[p]:
                            put(restore,p,before[p],owned)
                        check(base.find(restore,p)==before[p]==base.public(p),"Restore mismatch: "+p)
                    except Exception:
                        errors.append(p)
                for stage in sorted(owned):
                    try:
                        clean(restore,stage)
                    except Exception:
                        errors.append(stage)
            print("Rollback "+("needs review: "+", ".join(errors) if errors else "verified"),flush=True)
            raise

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["test","public-test","preflight","publish"])
    run(parser.parse_args().mode)
