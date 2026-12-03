"""Replace just the previously published Kyushu guide files and their stylesheet."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import importlib.util
import os
from pathlib import Path
import ssl

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "kyushu-surf-guide-20261203"
spec = importlib.util.spec_from_file_location("kyushu_v1", OLD / "publish.py")
v1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v1)
INDEX = "guide/index.html"
TARGET = [v1.CSS] + sorted(v1.GUIDES - {INDEX}) + [INDEX]
PROTECTED = sorted(set(v1.NAV) | {v1.ROBOTS, "assets/app.js", "assets/base.css",
    "assets/kyushu.css", "assets/ks-scroll-20261202.js", "assets/ks-scroll-20261202.css",
    "about/index.html", "privacy/index.html", "contact/index.html", "contact-thanks/index.html"})

def https(paths):
    with ThreadPoolExecutor(max_workers=6) as workers:
        return dict(zip(paths, workers.map(v1.public, paths)))

def manifests():
    old = v1.payload()
    v1.HERE = HERE
    try:
        new = v1.payload()
    finally:
        v1.HERE = OLD
    v1.check(set(TARGET) == set(old) == set(new) and len(TARGET) == 15, "Unexpected update scope")
    for path in TARGET:
        v1.check(new[path] != old[path], "Expected updated file: " + path)
        if path not in {v1.CSS, INDEX}:
            v1.check(b"ks-guide-facts" in new[path], "Missing completed guide content: " + path)
    return old, new

def run(mode):
    old, new = manifests()
    if mode == "test":
        print("PASS: Only 14 existing guide pages and one guide-only stylesheet can be replaced.")
        return
    v1.check(os.environ.get("CONFIRM_KYUSHU") == "kyushu.rss7.net", "Wrong destination")
    with ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30) as ftp:
        ftp.connect(v1.HOST, 21)
        ftp.login(os.environ["KYUSHU_FTP_USER"], os.environ["KYUSHU_FTP_PASSWORD"])
        ftp.prot_p()
        before = https(PROTECTED)
        v1.check(before[v1.ROBOTS] == v1.read(ftp, v1.ROBOTS)
                 and b"Disallow: /" in before[v1.ROBOTS], "Search state has changed")
        v1.check(https(TARGET) == old, "Served guides differ from the expected previous release")
        for path in TARGET:
            v1.check(v1.find(ftp, path) == old[path], "FTPS previous version mismatch: " + path)
            v1.check(v1.find(ftp, path + ".ksguide-stage") is None, "Staging collision: " + path)
        print(f"Preflight: matched {len(TARGET)} production files and captured {len(before)} protected routes.", flush=True)
        if mode == "preflight":
            return
        backup = Path("kyushu-guide-public-backup")
        backup.mkdir(exist_ok=False)
        for path in TARGET:
            dst = backup / path
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(old[path])
        changed = []
        try:
            for path in TARGET:
                v1.check(v1.find(ftp, path) == old[path], "Concurrent change: " + path)
                changed.append(path)
                v1.store(ftp, path, new[path])
            v1.check(https(TARGET) == new, "Published guide bytes mismatch")
            v1.check(https(PROTECTED) == before and v1.read(ftp, v1.ROBOTS) == before[v1.ROBOTS],
                     "A protected route changed during deployment")
            print(f"PASS: {len(TARGET)} guide files verified via HTTPS, {len(before)} protected routes unchanged.")
        except Exception:
            errors = []
            try:
                ftp.voidcmd("NOOP")
            except ftplib.all_errors:
                ftp.close()
                ftp.connect(v1.HOST, 21)
                ftp.login(os.environ["KYUSHU_FTP_USER"], os.environ["KYUSHU_FTP_PASSWORD"])
                ftp.prot_p()
            for path in reversed(changed):
                try:
                    current = v1.find(ftp, path)
                    if current == new[path]:
                        v1.store(ftp, path, old[path])
                    v1.check(v1.find(ftp, path) == old[path] == v1.public(path), "Rollback mismatch")
                except Exception:
                    errors.append(path)
            print("Rollback " + ("requires review: " + ", ".join(errors) if errors else "verified"), flush=True)
            raise

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("mode", choices=["test", "preflight", "publish"])
    run(cli.parse_args().mode)
