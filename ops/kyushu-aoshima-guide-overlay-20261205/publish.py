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
PAGE = "guide/aoshima/index.html"
TARGETS = {PAGE}
ASSETS = {f'assets/ky-aoshima-guide-{part}' for part in ('overlay-v1.css','overlay-v1.js','hero-v1.webp','clip-01-v1.mp4','clip-02-v1.mp4')}
KEEP = {"index.html","spots/aoshima/index.html","guide/index.html","spots/okuragahama/index.html",
        "robots.txt","assets/app.js","assets/base.css","assets/kyushu.css",
        "assets/ks-share-v1.css","assets/ks-share-v1.js","kyushu-app-manifest.json"}
base.ROUTES = TARGETS | ASSETS
BODY = b'<body class="ky-overlay-aoshima-guide">'
HEAD = b'<link rel="stylesheet" href="/assets/ky-aoshima-guide-overlay-v1.css"><script type="module" src="/assets/ky-aoshima-guide-overlay-v1.js"></script>'
BEFORE = b'<section class="hero ks-guide-hero">'
AFTER = b'<section class="hero ks-guide-hero ky-full-hero"><div class="ky-hero-image" aria-hidden="true"></div><video class="ky-aoshima-guide-clip" muted playsinline preload="metadata" aria-hidden="true"></video><video class="ky-aoshima-guide-clip" muted playsinline preload="none" aria-hidden="true"></video><div class="ky-hero-content">'
CRUMB = rb'(<nav class="ks-guide-jumps" aria-label="' + 'パンくず'.encode() + rb'">[\s\S]*?</nav>)'
START = re.compile(CRUMB+rb'<section class="hero ks-guide-hero">([\s\S]*?)</section>')
END = re.compile(rb'<section class="hero ks-guide-hero ky-full-hero">[\s\S]*?</section>'+CRUMB)
CTA = '<a class="ky-hero-cta" href="#access">駐車場・アクセスを見る <span aria-hidden="true">↓</span></a>'.encode()
CREDIT = '<span class="ky-hero-credit">青島をイメージした映像・ライブではありません</span><button class="ky-aoshima-guide-toggle" type="button" hidden>映像を一時停止</button>'.encode()

PHOTO = re.compile(rb'<figure class="ks-guide-photo">[\s\S]*?</figure>')
PHOTO_ASSET = b'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/29/Aoshima_beach_resort_-_Miyazaki%2C_Japan_%282008%29.jpg/960px-Aoshima_beach_resort_-_Miyazaki%2C_Japan_%282008%29.jpg'
PHOTO_SOURCE = b'https://commons.wikimedia.org/wiki/File:Aoshima_beach_resort_-_Miyazaki,_Japan_(2008).jpg'
PHOTO_CREDIT = b'Sanjo / Wikimedia Commons'

def strip_reference_photo(raw):
    figures = list(PHOTO.finditer(raw))
    matches = [m for m in figures if all(x in m.group() for x in (PHOTO_ASSET, PHOTO_SOURCE, PHOTO_CREDIT))]
    check(len(matches) <= 1, "Duplicate target photo")
    if not matches:
        check(PHOTO_ASSET not in raw and PHOTO_SOURCE not in raw, "Unexpected target photo markup")
        return raw
    m = matches[0]
    return raw[:m.start()] + raw[m.end():]

def patch(path, raw):
    check(path==PAGE and (raw.count(base.NOINDEX)==1 or (raw.count(b'content="index,follow"')==1 and raw.count(b'rel="canonical" href="https://kyushu.rss7.net/guide/aoshima/"')==1)) and raw.count(b'id="access"')==1 and
          raw.count(b'data-share-button')==1 and b'href="../../spots/aoshima/"' in raw and
          b'/assets/ks-share-v1.js' in raw and raw.count(b'<details class="menu">')==1,
          "Unexpected live route; preserve forecast, menu and sharing")
    if HEAD in raw and BODY in raw:
        check(raw.count(HEAD)==raw.count(BODY)==1 and len(END.findall(raw))==1 and raw.count(CTA)==1,
              "Different overlay already exists")
        return strip_reference_photo(raw)
    check(raw.count(b'<body>')==1 and raw.count(b'</head>')==1 and
          b'ky-aoshima-guide-overlay' not in raw and len(START.findall(raw))==1 and
          raw.count('青島サーフィンガイド'.encode())>=1, "Unexpected hero or body")
    crumb,content=START.search(raw).groups()
    out=START.sub(lambda m:AFTER+content+CTA+b'</div>'+CREDIT+b'</section>'+crumb,raw,count=1)
    out=out.replace(b'<body>',BODY,1).replace(b'</head>',HEAD+b'</head>',1)
    check(END.sub(lambda m:crumb+BEFORE+content+b'</section>',out,count=1).replace(BODY,b'<body>',1).replace(HEAD,b'',1)==raw,
          "Unexpected unrelated markup edits")
    return strip_reference_photo(out)

def clean_stage(ftp, stage, owned):
    check(stage in owned, "Refusing to remove a staging file not owned by this run")
    if base.find(ftp, stage) is not None:
        ftp.delete(PurePosixPath(stage).name)
    check(base.find(ftp, stage) is None, "Staging cleanup not verified: " + stage)
    owned.remove(stage)

def store(ftp, path, data, owned):
    check(path in base.ROUTES, "Write not allowlisted")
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
    req = Request(url + "?ksaoshima=" + str(time.time_ns()),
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
    sample=b'<head>'+base.NOINDEX+b'</head><body><details class="menu"></details>'+('<nav class="ks-guide-jumps" aria-label="パンくず">guide</nav>').encode()+BEFORE+'<h1>青島サーフィンガイド</h1>'.encode()+b'</section><div id="access"></div><footer data-share-button><a href="../../spots/aoshima/">guide</a></footer><script src="/assets/ks-share-v1.js"></script>'
    new=patch(PAGE,sample)
    check(new!=sample and patch(PAGE,new)==new,"Idempotence failed")
    target = b'<figure class="ks-guide-photo"><img src="' + PHOTO_ASSET + b'"><figcaption><a href="' + PHOTO_SOURCE + b'">' + PHOTO_CREDIT + b'</a></figcaption></figure>'
    other = b'<figure class="ks-guide-photo"><img src="other.jpg"><figcaption>Other</figcaption></figure>'
    check(patch(PAGE, new + other + target) == new + other, "Only target photo and caption must disappear")
    check(patch(PAGE, sample + target) == new, "Target photo must stay absent after overlay staging")
    for n in ('01','02'):
        video=(HERE/f'assets/ky-aoshima-guide-clip-{n}-v1.mp4').read_bytes()
        check(video[4:8]==b'ftyp' and 0<video.find(b'moov')<video.find(b'mdat') and len(video)<4_000_000,'Video must be fast-start, verified MP4')
    photo=(HERE/'assets/ky-aoshima-guide-hero-v1.webp').read_bytes()
    check(photo[:4]==b'RIFF' and photo[8:12]==b'WEBP' and len(photo)<450000,"Overlay image budget")

def run(mode):
    check_scope()
    if mode == "test":
        print("PASS: one two-video overlay; preserved forecast, navigation, sharing and page metadata.")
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
        before.update(snapshot(ASSETS, optional=True))
        new_assets={p:(HERE / p).read_bytes() for p in ASSETS}
        for p in ASSETS:
            check(before[p] == new_assets[p], 'Existing media must stay unchanged: '+p)
        check(HEAD in before[PAGE] and BODY in before[PAGE], 'Existing guide video overlay required')
        check(b'User-agent:' in public['robots.txt'], 'Unexpected robots file')
        for p in sorted(base.ROUTES):
            check(base.find(ftp, p) == before[p], "HTTPS and FTPS disagree: " + p)
        after = {p: patch(p, before[p]) for p in TARGETS} | new_assets
        check(after[PAGE] == strip_reference_photo(before[PAGE]), 'Refusing non-photo HTML changes')
        forecasts()
        print("PREFLIGHT OK: one Aoshima guide photo; existing media remain unchanged.", flush=True)
        if mode == "preflight":
            return
        backup = Path("kyushu-aoshima-guide-before")
        backup.mkdir(exist_ok=False)
        for p, data in before.items():
            if data is None:
                continue
            f = backup / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        touched = []
        owned = set()
        try:
            for p in sorted(base.ROUTES, key=lambda s: (s not in ASSETS, s == PAGE, s)):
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
            print("PUBLISH OK: Aoshima guide photograph and caption removed; existing video and guide content preserved.", flush=True)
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
                            if before[p] is None:
                                check(p in ASSETS, "Only run-created assets may be removed")
                                retry.delete(PurePosixPath(p).name)
                            else:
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
