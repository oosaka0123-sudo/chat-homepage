"""Release and preserve the Okinawa-only home-screen app overlay."""
import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
import ftplib
import io
import json
import os
from pathlib import Path, PurePosixPath
import ssl
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HOST = "ftp.lolipop.jp"
ORIGIN = "https://okinawa.rss7.net/"
ROOT = "/okinawa"
HERE = Path(__file__).resolve().parent
SPOTS = "sunabe maeda zanpa toguchi suicide ikei aha tengan ishikawa kochan yona odo".split()
HTML = ["index.html", "404.html", "about/index.html", "contact/index.html", "privacy/index.html"] + [f"spots/{s}/index.html" for s in SPOTS]
NEW = ["os-app-manifest.json", "os-app-180.png", "os-app-192.png", "os-app-512.png", "os-favicon.svg", "app/index.html",
       "os-install.js", "sw.js", "offline.html"]
# Exact bytes of the previous release (2026-12-03, "沖縄サーファーKS" naming) that this release may replace.
LEGACY = {
    "os-app-manifest.json": {"2e1ace56dadf829409204bc12da2b4d8497dac300c351d37e72e677983d251f8"},
    "app/index.html": {"af2b168d0bb8b3fe6cb0c9e9bd9862b17aca37f02a3207c894c2bb2a2cab52f5"},
}
PROTECTED = ["robots.txt", "sitemap.xml", "app.js", "styles.css", "data/index.json"] + [f"data/{s}.json" for s in SPOTS]
OLD_HEAD = b'<link rel="manifest" href="/os-app-manifest.json"><link rel="apple-touch-icon" sizes="180x180" href="/os-app-180.png"><link rel="icon" type="image/svg+xml" href="/os-favicon.svg">'
# Same bytes as okinawa-surfer-ks scripts/okinawa_web_app.php writes (v = first 12 hex of sha256(os-install.js)).
INSTALL_VERSION = hashlib.sha256((HERE / "site" / "os-install.js").read_bytes()).hexdigest()[:12]
HEAD = OLD_HEAD + '<meta name="apple-mobile-web-app-title" content="沖縄サーファーOS">'.encode() + b'<script defer src="/os-install.js?v=' + INSTALL_VERSION.encode() + b'"></script>'
FOOT = '<a href="/app/">アプリとして追加</a>'.encode()
FOOT_ANCHOR = b'</nav></footer>'
STAGE = '.osapp-stage'

def need(value, note):
    if not value:
        raise RuntimeError(note)

def patch(path, html):
    need(path in HTML and html.count(b'</head>') == 1 and b'<html lang="ja">' in html, "Unexpected HTML: " + path)
    foot = path != "404.html"
    if HEAD in html:
        need(html.count(HEAD) == 1 and html.count(FOOT) == int(foot), "Unexpected existing integration: " + path)
        return html
    if OLD_HEAD in html or FOOT in html:
        # Upgrade the previous release's tags in place; nothing else may change.
        need(html.count(OLD_HEAD) == 1 and html.count(FOOT) == int(foot), "Unexpected existing integration: " + path)
        out = html.replace(OLD_HEAD, HEAD, 1)
        need(out.replace(HEAD, OLD_HEAD, 1) == html, "Non-additive HTML alteration")
        return out
    need(not any(x in html for x in (b'rel="manifest"', b'rel="icon"', b'rel="shortcut icon"', b'rel="apple-touch-icon"')), "Unmanaged icons: " + path)
    need(html.count(FOOT_ANCHOR) == int(foot), "Footer anchor differs: " + path)
    if path in ("index.html", *HTML[5:]):
        need(ORIGIN.encode() in html, "Unverified Okinawa region: " + path)
    out = html.replace(b'</head>', HEAD + b'</head>', 1)
    if foot:
        out = out.replace(FOOT_ANCHOR, FOOT + FOOT_ANCHOR, 1)
    need(out.replace(HEAD, b'', 1).replace(FOOT, b'', 1) == html, "Non-additive HTML alteration")
    return out

def payload():
    site = HERE / "site"
    need({p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()} == set(NEW), "Unexpected payload manifest")
    out = {p: (site / p).read_bytes() for p in NEW}
    manifest = json.loads(out["os-app-manifest.json"])
    need(manifest["start_url"] == manifest["scope"] == "/" and manifest["display"] == "standalone", "Unexpected app paths")
    need([x["src"] for x in manifest["icons"]] == ["/os-app-192.png","/os-app-512.png"], "Unexpected manifest icons")
    for n in (180,192,512):
        data = out[f"os-app-{n}.png"]
        need(data.startswith(b"\x89PNG\r\n\x1a\n") and int.from_bytes(data[16:20],"big") == int.from_bytes(data[20:24],"big") == n, "Bad PNG")
    need(b'fill="#000"' in out["os-favicon.svg"] and b'<path' in out["os-favicon.svg"] and b'<script' not in out["os-favicon.svg"], "Invalid OS tab icon")
    need(HEAD in out["app/index.html"] and b'noindex,follow' in out["app/index.html"] and b'serviceWorker' not in out["app/index.html"], "Invalid help")
    js = out["os-install.js"]
    need(b"beforeinstallprompt" in js and b"register('/sw.js')" in js and b"DISMISS_DAYS = 14" in js and b"http" not in js, "Invalid install prompt")
    sw = out["sw.js"]
    need(b"mode !== 'navigate'" in sw and b"'/offline.html'" in sw and b"data/" not in sw and b"importScripts" not in sw, "Invalid service worker")
    need(b'<meta name="robots" content="noindex">' in out["offline.html"] and b"<script" not in out["offline.html"], "Invalid offline page")
    return out

def known(file, data, assets):
    """Live bytes this release may find: absent, already this release, or the exact previous release."""
    return data is None or data == assets[file] or hashlib.sha256(data).hexdigest() in LEGACY.get(file, ())

def route(file):
    return file[:-len("index.html")] if file.endswith("index.html") else file

def web(file, missing=False):
    dest = ORIGIN + route(file)
    try:
        headers = {"Cache-Control":"no-cache", "User-Agent":"OkinawaHomeAppVerification/1.0"}
        with urlopen(Request(dest + "?osapp=" + str(time.time_ns()),headers=headers),timeout=18) as res:
            need(res.status == 200 and res.geturl().split("?")[0] == dest, "Unexpected HTTP: " + file)
            ct = res.headers.get_content_type()
            expected = {"os-app-manifest.json": {"application/manifest+json","application/json"}, "os-favicon.svg": {"image/svg+xml"},
                        "os-install.js": {"application/javascript","text/javascript","application/x-javascript"},
                        "sw.js": {"application/javascript","text/javascript","application/x-javascript"}}.get(file)
            if file.endswith(".html"): expected = {"text/html"}
            if file.endswith(".png"): expected = {"image/png"}
            need(not expected or ct in expected, "Unexpected MIME " + ct + ": " + file)
            result = res.read(2_000_001)
            need(0 < len(result) <= 2_000_000, "Bad response size: " + file)
            return result
    except HTTPError as e:
        if missing and (e.code == 404 or (file == "app/index.html" and e.code == 403)):
            return None
        raise

def batch(paths):
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(paths, pool.map(lambda p:web(p,p in NEW),paths)))

def room(ftp, directory):
    need(directory == ROOT or directory.startswith(ROOT+'/'), "Unexpected FTP directory")
    ftp.cwd(directory)
    need(ftp.pwd().rstrip('/') == directory, "Unexpected FTPS directory")
    return dict(ftp.mlsd())

def find(ftp, file):
    need(file in HTML or file in NEW or file in PROTECTED or (file.endswith(STAGE) and file[:-len(STAGE)] in HTML + NEW), "Unapproved read")
    p = PurePosixPath(file)
    entries = room(ftp, str(PurePosixPath(ROOT) / p.parent))
    meta = entries.get(p.name)
    if meta is None: return None
    need(meta.get("type") == "file", "Unexpected FTP entry: " + file)
    buf = io.BytesIO()
    ftp.retrbinary("RETR " + p.name,buf.write)
    return buf.getvalue()

def put(ftp, file, content):
    need(file in HTML + NEW, "Unapproved write")
    stage = file + STAGE
    need(find(ftp,stage) is None,"Existing stage: " + file)
    temporary = PurePosixPath(stage).name
    try:
        ftp.storbinary("STOR " + temporary,io.BytesIO(content))
        need(find(ftp,stage) == content,"Bad staged bytes: " + file)
        ftp.rename(temporary,PurePosixPath(file).name)
        need(find(ftp,file) == content,"Bad committed bytes: " + file)
    finally:
        if find(ftp,stage) is not None: ftp.delete(temporary)

def overlay(build, active):
    if not active:
        return
    inputs = {f: (build / f).read_bytes() for f in HTML}
    outputs = {f: patch(f,data) for f,data in inputs.items()}
    for f, data in outputs.items():
        if data != inputs[f]:
            (build / f).write_bytes(data)

def test_assets(expected):
    import tempfile
    with tempfile.TemporaryDirectory() as temp:
        build = Path(temp)
        baseline = {}
        for f in HTML:
            html = b'<!doctype html><html lang="ja"><head><title>preview</title></head><body>' + ORIGIN.encode() + (b'<footer><nav></nav></footer>' if f != "404.html" else b'') + b'</body></html>'
            dst = build / f
            dst.parent.mkdir(parents=True,exist_ok=True)
            dst.write_bytes(html)
            baseline[f] = html
        unrelated = build / "data.json"
        unrelated.write_bytes(b'{"fixture":true}')
        overlay(build,False)
        need(all((build / f).read_bytes() == b for f,b in baseline.items()),"Disabled overlay modified build")
        overlay(build,True)
        for f,b in baseline.items():
            out = (build / f).read_bytes()
            need(out == patch(f,b) and out == patch(f,out) and out.replace(HEAD,b'').replace(FOOT,b'') == b,"Refresh overlay test failed")
        overlay(build,True)
        need(unrelated.read_bytes() == b'{"fixture":true}',"Overlay touched data")
        need(not (build / NEW[0]).exists(),"Overlay added files to verified archive")
        # Pages carrying the previous release's tags are upgraded in place, idempotently.
        for f,b in baseline.items():
            old = b.replace(b'</head>', OLD_HEAD + b'</head>', 1)
            if f != "404.html": old = old.replace(FOOT_ANCHOR, FOOT + FOOT_ANCHOR, 1)
            up = patch(f, old)
            need(up == patch(f, b) and patch(f, up) == up and up.replace(HEAD, OLD_HEAD, 1) == old, "Legacy upgrade test failed: " + f)
        need(known("app/index.html", None, expected) and known("sw.js", expected["sw.js"], expected) and not known("sw.js", b"x", expected), "Known-asset test failed")
        try: patch("index.html",baseline["index.html"].replace(b'</head>',b'<link rel="icon" href="unmanaged"></head>'))
        except RuntimeError: pass
        else: raise RuntimeError("Unknown favicon wasn't rejected")
    print("PASS: exact release manifest; scheduled refresh overlay is additive, idempotent, and does not expand the archive.")

def publish(mode, assets):
    need(os.environ.get("CONFIRM_OKINAWA") == "okinawa.rss7.net", "Unapproved site")
    with ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=30) as ftp:
        def connect():
            ftp.connect(HOST,21)
            ftp.login(os.environ["OS_FTP_USER"],os.environ["OS_FTP_PASSWORD"])
            ftp.prot_p()
        connect()
        root = room(ftp,ROOT)
        need(all(root.get(k,{}).get("type") == "dir" for k in ("data","spots")), "Wrong Okinawa FTP root")
        app_dir = root.get("app")
        need(not app_dir or app_dir.get("type") == "dir","App directory collision")
        protected = batch(PROTECTED)
        old_html = batch(HTML)
        old_assets = batch(NEW)
        for f,data in old_html.items():
            need(find(ftp,f) == data,"Public/FTP baseline differs: " + f)
        for f,data in old_assets.items():
            current = find(ftp,f) if f != "app/index.html" or app_dir else None
            need(data == current and known(f, data, assets),"Unexpected existing asset: " + f)
        if app_dir and old_assets["app/index.html"] is None:
            need(all(meta.get("type") in ("cdir", "pdir") for meta in room(ftp, ROOT + "/app").values()),
                 "Existing app folder is not empty")
        need(web("os-app.webmanifest", True) is None, "Legacy MIME-less manifest is still public")
        updated = {f:patch(f,b) for f,b in old_html.items()}
        print(f"Preflight Okinawa: matched {len(HTML)} HTML and {len(NEW)} app asset routes (missing or exact), captured {len(PROTECTED)} protected files.",flush=True)
        if mode == "preflight": return
        old = old_html | old_assets
        new = assets | updated
        backup = Path("okinawa-homeapp-public-backup")
        for f,data in old.items():
            if data is None: continue
            out = backup / f
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_bytes(data)
        created = False
        touched = []
        try:
            if not app_dir:
                room(ftp,ROOT)
                ftp.mkd("app")
                created = True
            def apply(files):
                for f,data in files.items():
                    if data == old[f]: continue
                    need(find(ftp,f) == old[f],"Concurrent write: " + f)
                    touched.append(f)
                    put(ftp,f,data)
            apply(assets)
            need(batch(NEW) == assets, "Public app assets or MIME differ; do not change HTML")
            apply(updated)
            need(batch(list(new)) == new,"Public byte verification mismatch")
            need(batch(PROTECTED) == protected,"Protected production files changed")
            print(f"PASS Okinawa production: {len(new)} app/HTML files matched HTTPS, {len(protected)} forecast/SEO/assets untouched.",flush=True)
        except Exception:
            try: ftp.voidcmd("NOOP")
            except ftplib.all_errors: ftp.close(); connect()
            failures = []
            for f in reversed(touched):
                try:
                    latest = find(ftp,f)
                    if latest == new[f]:
                        if old[f] is None: ftp.delete(PurePosixPath(f).name)
                        else: put(ftp,f,old[f])
                    need(find(ftp,f) == old[f] == web(f,old[f] is None),"Rollback mismatch: " + f)
                except Exception:
                    failures.append(f)
            if created and not failures:
                room(ftp,ROOT)
                ftp.rmd("app")
            print("Okinawa rollback: " + (", ".join(failures) if failures else "verified"),flush=True)
            raise

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("mode",choices=["test","preserve","preflight","publish"])
    cli.add_argument("--build",type=Path)
    args = cli.parse_args()
    assets = payload()
    if args.mode == "test": test_assets(assets)
    elif args.mode == "preserve":
        need(args.build is not None and args.build.resolve() == (Path.cwd() / "okinawa-public").resolve(),"Unexpected overlay target")
        current = web("os-app-manifest.json",True)
        if current is not None:
            need(known("os-app-manifest.json", current, assets),"Unexpected deployed Okinawa manifest; stop before replacing HTML")
            need(all(known(f, data, assets) for f, data in batch(NEW).items()),"Deployed Okinawa app assets differ; stop before replacing HTML")
        overlay(args.build,current is not None)
        print("Okinawa forecast refresh: " + ("preserved verified app metadata" if current is not None else "app is not yet enabled"))
    else: publish(args.mode,assets)
