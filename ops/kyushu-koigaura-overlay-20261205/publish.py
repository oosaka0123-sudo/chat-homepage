import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import importlib.util
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import ssl
from uuid import uuid4
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("kyushu_base", HERE.parent / "kyushu-surf-guide-20261203" / "publish.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
check = base.check
import re
PAGE = "spots/koigaura/index.html"
TARGETS = {PAGE}
ASSETS = {f'assets/ky-koigaura-{part}' for part in ('overlay-v1.css','overlay-v1.js','hero-v1.webp','clip-01-v1.mp4','clip-02-v1.mp4')}
KEEP = {"index.html","guide/koigaura/index.html","guide/index.html","spots/okuragahama/index.html",
        "robots.txt","assets/app.js","assets/base.css","assets/kyushu.css",
        "assets/ks-share-v1.css","assets/ks-share-v1.js","kyushu-app-manifest.json"}
base.ROUTES = TARGETS | ASSETS
BODY = b'<body class="ky-overlay-koigaura">'
HEAD = b'<link rel="stylesheet" href="/assets/ky-koigaura-overlay-v1.css"><script type="module" src="/assets/ky-koigaura-overlay-v1.js"></script>'
MENU = re.compile(rb'<details class="menu">(?:(?!</details>)[\s\S])*?</details>')
MENU_GUIDE_LIST = '<nav aria-label="ポイント一覧"><a href="/guide/">サーフガイド</a>'.encode()
MENU_POINT_GUIDE = '<a href="/guide/koigaura/">恋ヶ浦ガイド</a>'.encode()
END = re.compile(rb'<main><section class="hero ky-full-hero">[\s\S]*?</section>')
CTA = '<a class="ky-hero-cta" href="#hourly">波・風・潮位の予報を見る <span aria-hidden="true">↓</span></a>'.encode()
CREDIT = '<span class="ky-hero-credit">恋ヶ浦をイメージした映像・ライブではありません</span><button class="ky-koigaura-toggle" type="button" hidden>映像を一時停止</button>'.encode()

def patch(path, raw):
    check(path==PAGE and (raw.count(base.NOINDEX)==1 or (raw.count(b'content="index,follow"')==1 and raw.count(b'rel="canonical" href="https://kyushu.rss7.net/spots/koigaura/"')==1)) and raw.count(b'id="hourly"')==1 and
          raw.count(b'data-share-button')==1 and b'href="/guide/koigaura/"' in raw and
          b'/assets/ks-share-v1.js' in raw and raw.count(b'<details class="menu">')==1,
          "Unexpected live route; preserve forecast, menu and sharing")
    check(raw.count(HEAD)==raw.count(BODY)==1 and len(END.findall(raw))==1 and raw.count(CTA)==1,
          "Point overlay is not the already-published version")
    menus = MENU.findall(raw)
    check(len(menus)==1, "Expected a single point menu")
    menu = menus[0]
    check(menu.count(MENU_GUIDE_LIST)==1, "Unexpected menu guide list structure")
    if MENU_POINT_GUIDE in menu:
        check(menu.count(b'href="/guide/koigaura/"')==1 and MENU_GUIDE_LIST+MENU_POINT_GUIDE in menu,
              "The direct guide link is duplicated or in an unexpected position")
        return raw
    check(b'href="/guide/koigaura/"' not in menu, "Different point guide link already exists in the menu")
    updated = menu.replace(MENU_GUIDE_LIST, MENU_GUIDE_LIST+MENU_POINT_GUIDE,1)
    out = MENU.sub(lambda _: updated,raw,count=1)
    check(out.replace(MENU_GUIDE_LIST+MENU_POINT_GUIDE,MENU_GUIDE_LIST,1)==raw,
          "Unexpected unrelated markup edits")
    return out

def clean_stage(ftp, stage, owned):
    check(stage in owned, "Refusing to remove a staging file not owned by this run")
    if base.find(ftp, stage) is not None:
        ftp.delete(PurePosixPath(stage).name)
    check(base.find(ftp, stage) is None, "Staging cleanup not verified: " + stage)
    owned.remove(stage)

def store(ftp, path, data, owned):
    check(path == PAGE, "Write not allowlisted; only the point HTML may change")
    stage = f"{path}.{uuid4().hex}.ksguide-stage"
    name, stage_name = PurePosixPath(path).name, PurePosixPath(stage).name
    check(base.find(ftp, stage) is None, "Existing staging file: " + stage)
    owned.add(stage)
    ftp.storbinary("STOR " + stage_name, io.BytesIO(data))
    check(base.read(ftp, stage) == data, "Staged bytes mismatch: " + path)
    ftp.rename(stage_name, name)
    check(base.read(ftp, path) == data, "FTPS byte check failed: " + path)
    clean_stage(ftp, stage, owned)

def read_public(path, optional=False):
    """The shared reader's 2 MB limit still protects every non-video file."""
    if path not in ASSETS or not path.endswith(".mp4"):
        return base.public(path, allow_missing=optional)
    url = base.HOME + base.route(path)
    req = Request(url + "?kskoigaura=" + str(time.time_ns()),
                  headers={"Cache-Control": "no-cache", "Accept-Encoding": "identity"})
    try:
        with urlopen(req, timeout=24) as response:
            check(response.status == 200 and response.geturl().split("?")[0] == url,
                  "Unexpected video response URL or status: " + path)
            check(response.headers.get_content_type() == "video/mp4", "Unexpected MP4 MIME: " + path)
            raw = response.read(4_000_001)
            check(len(raw) <= 4_000_000 and raw[4:8] == b"ftyp", "Invalid video response: " + path)
            return raw
    except HTTPError as error:
        if optional and error.code in (404, 500):
            return None
        raise


def snapshot(paths, optional=False):
    ordered = sorted(paths)
    with ThreadPoolExecutor(max_workers=6) as workers:
        return dict(zip(ordered, workers.map(lambda path: read_public(path, optional), ordered)))
def forecasts():
    for path, raw in snapshot({f"data/{s}.json" for s in base.SPOTS}).items():
        doc = json.loads(raw)
        check(f"data/{doc.get('id')}.json" == path and bool(doc.get("retrieved")) and
              bool(doc["marine"]["hourly"]["time"]) and bool(doc["weather"]["hourly"]["time"]),
              "Invalid forecast: " + path)
def check_scope():
    sample=(b'<head>'+base.NOINDEX+HEAD+b'</head>'+BODY+b'<details class="menu"><summary>menu</summary>'
            +MENU_GUIDE_LIST+b'<a href="/spots/koigaura/">spot</a></nav></details>'
            +b'<main><section class="hero ky-full-hero">'+CTA+b'</section><div id="hourly"></div>'
            +b'<footer data-share-button><a href="/guide/koigaura/">guide</a></footer>'
            +b'<script src="/assets/ks-share-v1.js"></script>')
    new=patch(PAGE,sample)
    check(new!=sample and patch(PAGE,new)==new,"Idempotence failed")
    check(new.replace(MENU_GUIDE_LIST+MENU_POINT_GUIDE,MENU_GUIDE_LIST,1)==sample,
          "The point link must be the only byte-level change")
    for bad in (sample.replace(BODY,b'<body>'), sample.replace(MENU_GUIDE_LIST,b'<nav>')):
        try:
            patch(PAGE,bad)
        except Exception:
            pass
        else:
            raise ValueError("Unsafe existing markup was accepted")
    for n in ('01','02'):
        video=(HERE/f'assets/ky-koigaura-clip-{n}-v1.mp4').read_bytes()
        check(video[4:8]==b'ftyp' and 0<video.find(b'moov')<video.find(b'mdat') and len(video)<4_000_000,'Video must be fast-start, verified MP4')
    photo=(HERE/'assets/ky-koigaura-hero-v1.webp').read_bytes()
    check(photo[:4]==b'RIFF' and photo[8:12]==b'WEBP' and len(photo)<450000,"Overlay image budget")

def run(mode):
    check_scope()
    if mode == "test":
        print("PASS: one direct Koigaura menu link; other markup and existing overlay preserved.")
        return
    check(os.environ.get("CONFIRM_KYUSHU") == "kyushu.rss7.net", "Unexpected domain")
    def connect():
        f = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30)
        f.connect(base.HOST, 21)
        f.login(os.environ["KYUSHU_FTP_USER"], os.environ["KYUSHU_FTP_PASSWORD"])
        f.prot_p()
        return f
    with connect() as ftp:
        public = snapshot(TARGETS | KEEP)
        before = {p: public[p] for p in TARGETS}
        before.update(snapshot(ASSETS))
        new_assets={p:(HERE / p).read_bytes() for p in ASSETS}
        for p in ASSETS:
            check(before[p] == new_assets[p], 'Already-published overlay asset must be unchanged: '+p)
        check(b'User-agent:' in public['robots.txt'], 'Unexpected robots file')
        for p in sorted(base.ROUTES):
            check(base.find(ftp, p) == before[p], "HTTPS and FTPS disagree: " + p)
        after = {p: patch(p, before[p]) for p in TARGETS} | new_assets
        forecasts()
        print("PREFLIGHT OK: one Koigaura point menu link; five existing assets identical.", flush=True)
        if mode == "preflight":
            return
        backup = Path("kyushu-koigaura-before")
        backup.mkdir(exist_ok=False)
        for p in TARGETS:
            data = before[p]
            f = backup / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        touched = []
        owned = set()
        try:
            for p in sorted(TARGETS):
                check(base.find(ftp, p) == before[p], "Concurrent change: " + p)
                if before[p] == after[p]:
                    continue
                touched.append(p)
                store(ftp, p, after[p], owned)
            final = snapshot(base.ROUTES | KEEP)
            for p in base.ROUTES:
                check(final[p] == after[p], "Public overlay mismatch: " + p)
            for p in KEEP:
                check(final[p] == public[p], "Protected asset changed: " + p)
            forecasts()
            print("PUBLISH OK: Koigaura direct menu guide link verified; forecast, existing assets, guide and protection unchanged.", flush=True)
        except Exception:
            retry = ftp
            try:
                retry.voidcmd("NOOP")
            except ftplib.all_errors:
                retry = connect()
            failed = []
            try:
                for p in reversed(touched):
                    try:
                        current = base.find(retry, p)
                        if current == after[p]:
                            store(retry, p, before[p], owned)
                        check(base.find(retry, p) == before[p] == read_public(p, optional=before[p] is None), "Rollback verification failed: " + p)
                    except Exception:
                        failed.append(p)
            finally:
                if retry is not ftp:
                    retry.close()
            if owned:
                try:
                    with connect() as cleanup:
                        for stage in sorted(owned):
                            clean_stage(cleanup, stage, owned)
                except Exception:
                    failed.extend(sorted(owned))
            print("Rollback " + ("needs review: " + ", ".join(failed) if failed else "verified"), flush=True)
            raise

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["test", "preflight", "publish"])
    run(parser.parse_args().mode)
