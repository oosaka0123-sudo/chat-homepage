"""Kyushu guide release: new public guide documents and additive forecast navigation only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import ssl
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HOME = "https://kyushu.rss7.net/"
HOST = "ftp.lolipop.jp"
ROOT = "/kyushu"
HERE = Path(__file__).resolve().parent
SPOTS = "kizakihama okuragahama keya aoshima eguchihama koigaura kanegahama hitotsuba hatsu ikuragahama mitoma tategami umegahama".split()
NAV = {"index.html": ""} | {f"spots/{p}/index.html": p for p in SPOTS}
GUIDES = {"guide/index.html"} | {f"guide/{p}/index.html" for p in SPOTS}
CSS = "assets/ks-guide.css"
ROUTES = set(NAV) | GUIDES | {CSS}
DIRS = {"guide"} | {f"guide/{slug}" for slug in SPOTS}
NOINDEX = b'content="noindex,nofollow"'
MENU = '<nav aria-label="ポイント一覧">'.encode()
LINK = '<a href="/guide/">サーフガイド</a>'.encode()
SCROLL = b'ks-scroll-20261202.js'
MAIN = b'</main>'
ROBOTS = "robots.txt"

def check(condition, message):
    if not condition:
        raise ValueError(message)

def route(path):
    return path[:-len("index.html")] if path.endswith("index.html") else path

def public(path, allow_missing=False):
    url = HOME + route(path)
    req = Request(url + "?ksguide=" + str(time.time_ns()), headers={"Cache-Control":"no-cache", "User-Agent":"KyushuGuideVerification/1.0"})
    try:
        with urlopen(req, timeout=18) as r:
            check(r.status == 200 and r.geturl().split("?")[0] == url, "Unexpected HTTPS target: " + path)
            mime = r.headers.get_content_type()
            if path.endswith(".html"):
                check(mime == "text/html", "Unexpected HTML type: " + path)
            elif path.endswith(".css"):
                check(mime == "text/css", "Unexpected CSS type: " + path)
            raw = r.read(2_000_001)
            check(len(raw) <= 2_000_000, "Oversized HTTPS response: " + path)
            return raw
    except HTTPError as exc:
        if allow_missing and exc.code in (404, 500):
            return None
        raise

def patch(path, raw):
    spot = NAV[path]
    check(raw.count(MENU) == 1 and raw.count(MAIN) == 1 and NOINDEX in raw and SCROLL in raw, "Unexpected production markup: " + path)
    suffix = spot + "/" if spot else ""
    title = "この地点のサーフガイド" if spot else "九州サーフィンガイド"
    label = "駐車場・施設・現地ルールを見る →" if spot else "13地点のサーフガイド一覧を見る →"
    card = ('<section class="forecast-section" id="ks-surf-guide"><div class="section-title"><span class="section-number">G</span><h2>'+title+
            '</h2></div><div class="panel"><a class="external" href="/guide/'+suffix+'">'+label+'</a></div></section>').encode()
    if raw.count(LINK) == 1 and raw.count(card) == 1:
        return raw
    check(b'id="ks-surf-guide"' not in raw and b'href="/guide/' not in raw, "Existing guide links conflict: " + path)
    out = raw.replace(MENU, MENU + LINK, 1).replace(MAIN, card + MAIN, 1)
    check(out.replace(LINK, b'', 1).replace(card, b'', 1) == raw, "Non-additive edit: " + path)
    return out

def list_dir(ftp, directory):
    ftp.cwd(directory)
    check(ftp.pwd().rstrip("/") == directory, "Unexpected FTPS working directory")
    return dict(ftp.mlsd())

def read(ftp, path):
    check(path in ROUTES or path == ROBOTS or path.endswith(".ksguide-stage"), "Path not allowed")
    parent, name = PurePosixPath(path).parent, PurePosixPath(path).name
    ftp.cwd(str(PurePosixPath(ROOT) / parent))
    check(ftp.pwd().rstrip("/") == str(PurePosixPath(ROOT) / parent), "Unexpected FTPS path")
    buf = io.BytesIO()
    ftp.retrbinary("RETR " + name, buf.write)
    return buf.getvalue()

def find(ftp, path):
    p = PurePosixPath(path)
    entries = list_dir(ftp, str(PurePosixPath(ROOT) / p.parent))
    meta = entries.get(p.name)
    if meta is None:
        return None
    check(meta.get("type") == "file", "Unexpected FTPS entry type: " + path)
    return read(ftp, path)

def store(ftp, path, data):
    check(path in ROUTES, "Write not allowlisted")
    stage = path + ".ksguide-stage"
    name, stage_name = PurePosixPath(path).name, PurePosixPath(stage).name
    check(find(ftp, stage) is None, "Existing staging file: " + path)
    try:
        ftp.storbinary("STOR " + stage_name, io.BytesIO(data))
        check(read(ftp, stage) == data, "Staged bytes mismatch: " + path)
        ftp.rename(stage_name, name)
        check(read(ftp, path) == data, "FTPS byte check failed: " + path)
    finally:
        # A pre-existing stage aborts above. Only this run's staging file can be removed.
        if find(ftp, stage) is not None:
            ftp.delete(stage_name)

def payload():
    generated = HERE / "site"
    expected = GUIDES | {CSS}
    check(set(p.relative_to(generated).as_posix() for p in generated.rglob("*") if p.is_file()) == expected, "Unexpected asset manifest")
    result = {p:(generated / p).read_bytes() for p in expected}
    for p in GUIDES:
        raw = result[p]
        check(raw.count(NOINDEX) == 1 and raw.count(SCROLL) == 1 and b'assets/ks-guide.css' in raw and b'<iframe' not in raw, "Invalid guide HTML: " + p)
        check(b'kansai.rss7.net' not in raw and b'kanto.rss7.net' not in raw, "Unexpected cross-region link")
        if p != "guide/index.html":
            slug = p.split("/")[1]
            check(f'../../spots/{slug}/'.encode() in raw, "Missing forecast link")
    check(result["guide/index.html"].count(b'class="spot-card ks-guide-card"') == 13, "Missing guide cards")
    test = b'<head><meta ' + NOINDEX + b'><script src="' + SCROLL + b'"></script></head><main>' + MENU + b'</nav></main>'
    for p in NAV:
        check(patch(p, patch(p, test)) == patch(p,test), "Navigation patch not idempotent")
        check(route(p) == ("" if p == "index.html" else p.rsplit("/",1)[0]+"/"), "Bad public route")
    print("PASS: 14 noindex guide pages, one scoped stylesheet, 14 additive navigation updates", flush=True)
    return result

def run(mode):
    release = payload()
    if mode == "test":
        return
    check(os.environ.get("CONFIRM_KYUSHU") == "kyushu.rss7.net", "Unexpected release destination")
    with ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30) as ftp:
        ftp.connect(HOST, 21)
        ftp.login(os.environ["KYUSHU_FTP_USER"], os.environ["KYUSHU_FTP_PASSWORD"])
        ftp.prot_p()
        index = list_dir(ftp,ROOT)
        check(index.get("assets",{}).get("type") == "dir" and index.get("spots",{}).get("type") == "dir", "Kyushu folders missing")
        robots = read(ftp,ROBOTS)
        check(robots == public(ROBOTS) and b"Disallow: /" in robots, "robots.txt preflight mismatch; keep existing search state")
        old = {p: find(ftp,p) for p in NAV}
        for p, raw in old.items():
            check(raw is not None and raw == public(p), "Public and FTPS differ: " + p)
        new = {p:patch(p,raw) for p,raw in old.items()}
        known = set()
        for directory in sorted(DIRS):
            d = PurePosixPath(directory)
            parent = str(PurePosixPath(ROOT) / d.parent)
            if d.parent != PurePosixPath(".") and d.parent.as_posix() not in known:
                continue
            current = list_dir(ftp,parent).get(d.name)
            if current:
                check(current.get("type") == "dir", "Guide directory name collision")
                known.add(directory)
        missing_dirs = sorted(DIRS - known)
        before = {}
        for p, raw in release.items():
            parent = PurePosixPath(p).parent.as_posix()
            value = find(ftp,p) if parent not in missing_dirs else None
            check(value is None or value == raw, "Existing guide asset differs: " + p)
            check(public(p, allow_missing=True) == value, "Guide FTPS/HTTPS mismatch: " + p)
            before[p] = value
        print("Preflight matched 14 existing production pages and robots; " + str(len(missing_dirs)) + " new directories.", flush=True)
        if mode == "preflight":
            return
        back = Path("kyushu-guide-public-backup")
        back.mkdir(exist_ok=False)
        for p, raw in old.items():
            f = back / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(raw)
        changed, made = [], []
        try:
            for directory in missing_dirs:
                d = PurePosixPath(directory)
                check(d.name not in list_dir(ftp,str(PurePosixPath(ROOT) / d.parent)), "Concurrent directory creation")
                ftp.mkd(d.name)
                made.append(directory)
            for p in [CSS] + sorted(GUIDES - {"guide/index.html"}) + ["guide/index.html"]:
                raw = release[p]
                check(find(ftp,p) == before[p], "Concurrent guide change: " + p)
                if before[p] is None:
                    changed.append((p, None, raw))
                    store(ftp,p,raw)
            with ThreadPoolExecutor(max_workers=5) as pool:
                for p, got in zip(sorted(release),pool.map(public,sorted(release))):
                    check(got==release[p], "Guide unavailable or mismatched via HTTPS: " + p)
            for p in sorted(new, key=lambda p:(p == "index.html", p)):
                raw = new[p]
                check(find(ftp,p) == old[p], "Concurrent navigation change: " + p)
                if raw != old[p]:
                    changed.append((p, old[p], raw))
                    store(ftp,p,raw)
            with ThreadPoolExecutor(max_workers=5) as pool:
                for p, got in zip(sorted(new),pool.map(public,sorted(new))):
                    check(got==new[p], "Public navigation mismatch: " + p)
                    print("VERIFIED " + p + " sha256=" + hashlib.sha256(got).hexdigest(), flush=True)
            check(robots == read(ftp, ROBOTS) == public(ROBOTS), "robots.txt changed during release")
            print("PASS production: 14 new guide pages, 1 stylesheet, 14 navigation updates; robots unchanged.", flush=True)
        except Exception:
            errors=[]
            for p, old_bytes, new_bytes in reversed(changed):
                try:
                    current = find(ftp,p)
                    if current == new_bytes:
                        if old_bytes is None:
                            ftp.delete(PurePosixPath(p).name)
                        else:
                            store(ftp,p,old_bytes)
                    check(find(ftp,p) == old_bytes, "Rollback mismatch: " + p)
                except Exception:
                    errors.append(p)
            for name in reversed(made):
                try:
                    current = list_dir(ftp,str(PurePosixPath(ROOT)/name))
                    if not {key for key, val in current.items() if val.get("type") not in ("cdir","pdir")}:
                        list_dir(ftp, str(PurePosixPath(ROOT) / PurePosixPath(name).parent))
                        ftp.rmd(PurePosixPath(name).name)
                except Exception:
                    errors.append(name)
            print("Rollback " + ("requires review: " + ", ".join(errors) if errors else "complete"), flush=True)
            raise

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["test", "preflight", "publish"])
    run(parser.parse_args().mode)
