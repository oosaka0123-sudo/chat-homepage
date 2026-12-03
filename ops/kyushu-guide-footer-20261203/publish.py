"""Add exactly one same-site Kyushu guide link to each existing public footer."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import ssl

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("kyushu_base", HERE.parent / "kyushu-surf-guide-20261203" / "publish.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
check = base.check
TARGETS = set(base.NAV) | base.GUIDES | {f"{s}/index.html" for s in ("about", "privacy", "contact", "contact/thanks", "app")}
KEEP = {"robots.txt", "assets/app.js", "assets/base.css", "assets/kyushu.css", "assets/ks-guide.css",
        "assets/ks-logo-20261202.png", "assets/ks-favicon-20261202.svg",
        "assets/ks-scroll-20261202.js", "assets/ks-scroll-20261202.css", "kyushu-app-manifest.json"} | {
        f"assets/ks-app-{n}.png" for n in (180, 192, 512)}
base.ROUTES = TARGETS
BASELINE = json.loads((HERE / "baseline.json").read_text(encoding="utf-8"))
FOOT = b'<nav class="legal">'
LINK = '<a href="/guide/">サーフガイド</a>'.encode("utf-8")
APP = 'アプリとして追加'.encode("utf-8")
def sha(data):
    return hashlib.sha256(data).hexdigest()
def patch(path, raw):
    check(path in TARGETS and raw.count(FOOT) == 1 and raw.count(b"</footer>") == 1 and
          base.NOINDEX in raw and b'kyushu-app-manifest.json' in raw,
          "Unexpected current HTML: " + path)
    _, rest = raw.split(FOOT, 1)
    links, end = rest.split(b"</nav>", 1)
    check(APP in links and 'サーフガイド'.encode() not in links and b"</footer>" in end,
          "Unexpected current footer links: " + path)
    new = raw.replace(FOOT, FOOT + LINK, 1)
    check(new.replace(FOOT + LINK, FOOT, 1) == raw, "Non-additive difference: " + path)
    return new
def snapshot(paths):
    ordered = sorted(paths)
    with ThreadPoolExecutor(max_workers=6) as workers:
        return dict(zip(ordered, workers.map(base.public, ordered)))
def forecasts():
    for path, raw in snapshot({f"data/{s}.json" for s in base.SPOTS}).items():
        doc = json.loads(raw)
        check(f"data/{doc.get('id')}.json" == path and bool(doc.get("retrieved")) and
              bool(doc["marine"]["hourly"]["time"]) and bool(doc["weather"]["hourly"]["time"]),
              "Invalid forecast: " + path)
def check_scope():
    check(set(BASELINE) == {"targets", "keep"} and set(BASELINE["targets"]) == TARGETS and
          set(BASELINE["keep"]) == KEEP and len(TARGETS) == 33 and len(KEEP) == 13,
          "Unexpected pinned manifest scope")
    sample = b'<head>'+base.NOINDEX+b'kyushu-app-manifest.json</head><footer>'+FOOT+APP+b'</nav></footer>'
    for p in TARGETS:
        check(patch(p, sample).count(LINK) == 1, "Footer regression: " + p)
def run(mode):
    check_scope()
    if mode == "test":
        print("PASS: 33 strictly additive HTML candidates; no CSS, forecast, app or search files are written.")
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
        for group, names in (("targets", TARGETS), ("keep", KEEP)):
            for p in names:
                check(sha(public[p]) == BASELINE[group][p], "Public baseline mismatch: " + p)
        before = {p: public[p] for p in TARGETS}
        for p in sorted(TARGETS):
            check(base.find(ftp, p) == before[p], "HTTPS and FTPS disagree: " + p)
        after = {p: patch(p, before[p]) for p in TARGETS}
        forecasts()
        print("PREFLIGHT OK: 33 matching HTML files, 13 protected assets and all wave feeds.", flush=True)
        if mode == "preflight":
            return
        backup = Path("kyushu-footer-public-backup")
        backup.mkdir(exist_ok=False)
        for p, data in before.items():
            f = backup / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        touched = []
        try:
            for p in sorted(TARGETS, key=lambda s: (s == "index.html", s)):
                check(base.read(ftp, p) == before[p], "Concurrent change: " + p)
                touched.append(p)
                base.store(ftp, p, after[p])
            final = snapshot(TARGETS | KEEP)
            for p in TARGETS:
                check(final[p] == after[p], "Public footer mismatch: " + p)
            for p in KEEP:
                check(final[p] == public[p], "Protected asset changed: " + p)
            forecasts()
            print("PUBLISH OK: all 33 public footer links; 13 protected files and 13 valid wave feeds.", flush=True)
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
                            base.store(retry, p, before[p])
                        check(base.find(retry, p) == before[p] == base.public(p), "Rollback verification failed: " + p)
                    except Exception:
                        failed.append(p)
            finally:
                if retry is not ftp:
                    retry.close()
            print("Rollback " + ("needs review: " + ", ".join(failed) if failed else "verified"), flush=True)
            raise

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["test", "preflight", "publish"])
    run(parser.parse_args().mode)
