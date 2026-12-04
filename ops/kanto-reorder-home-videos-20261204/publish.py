"""Reorder Kanto's existing homepage playlist; publish only index.html."""
import argparse
import concurrent.futures
import importlib.util
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PREV = HERE.parent / "kanto-home-overlay-20261204"
ANCHOR = b'<!-- KS-MODEL:ranking:START -->'
MEDIA = tuple(f'./media/ko-home-0{i}.mp4'.encode() for i in (1, 2, 3))
OLD = b'data-media="' + b' '.join(MEDIA) + b'"'
NEW = b'data-media="' + b' '.join((MEDIA[1], MEDIA[2], MEDIA[0])) + b'"'
KEEP = ("styles.css", "app.js", "media/ko-home-overlay-v1.js",
        "media/ko-home-overlay-v1.css", "guides/kugenuma/index.html")

def need(ok, text):
    if not ok:
        raise RuntimeError(text)

def transform(raw):
    need(raw.count(ANCHOR) == 1 and raw.count(b'data-media=') == 1
         and raw.count(b'class="beta-intro ko-full-hero"') == 1
         and raw.count(b'<link rel="canonical" href="https://kanto.rss7.net/">') == 1,
         "Ambiguous Kanto homepage")
    i = raw.index(ANCHOR)
    head, body = raw[:i], raw[i:]
    if head.count(NEW) == 1:
        return raw
    need(head.count(OLD) == 1, "Existing playlist differs from approved order")
    result = head.replace(OLD, NEW, 1) + body
    need(result.replace(NEW, OLD, 1) == raw, "Unexpected bytes changed")
    return result

def test():
    fixture = (PREV / "opening-after.html").read_bytes() + ANCHOR + b'<p>forecast bytes</p>'
    result = transform(fixture)
    assert result == fixture.replace(OLD, NEW, 1) and result != fixture
    assert result.split(ANCHOR)[1] == fixture.split(ANCHOR)[1]
    assert transform(result) == result
    for invalid in (fixture + OLD, fixture.replace(OLD, b'data-media="unknown"')):
        try:
            transform(invalid)
        except RuntimeError:
            continue
        raise RuntimeError("Unsafe fixture accepted")
    print("PASS: one exact attribute changed, ranking and footer unchanged, drift rejected")

def release(mode):
    test()
    spec = importlib.util.spec_from_file_location("prior_kanto_overlay", PREV / "publish.py")
    prev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prev)
    sys.path.insert(0, str(REPO / ".github/scripts"))
    import kanto_guide_release as guide
    need(guide.ROOT == "/kanto" and guide.BASE == "https://kanto.rss7.net/"
         and guide.model.FTP_USER and guide.model.FTP_PASSWORD, "Kanto credentials or target unverified")
    guide.FILES = ("index.html",)
    def snapshot():
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(prev.public, KEEP))
    with guide.Store() as store:
        before = store.read("index.html")
        need(before is not None and before == prev.public("index.html"), "Kanto HTTPS and FTPS differ")
        after = transform(before)
        keep = snapshot()
        print("PREFLIGHT OK: only the Kanto homepage playlist may change", flush=True)
        if mode == "preflight" or before == after:
            return
        backup = Path(os.environ["RUNNER_TEMP"]) / "kanto-video-order-backup"
        backup.mkdir(exist_ok=False)
        (backup / "index.html").write_bytes(before)
        attempted = False
        try:
            need(store.read("index.html") == before and prev.public("index.html") == before,
                 "Concurrent homepage change; no write performed")
            attempted = True
            made = []
            store.put("index.html", after, made)
            need(not made and store.read("index.html") == after and prev.public("index.html") == after,
                 "Homepage verification failed")
            need(snapshot() == keep, "Protected pages or assets changed")
            print("PUBLISH OK: live order 02, 03, 01; all other homepage bytes and protected routes unchanged", flush=True)
        except Exception:
            if attempted:
                with guide.Store() as repair:
                    current = repair.read("index.html")
                    need(current in (before, after), "Concurrent change; manual recovery needed")
                    if current == after:
                        repair.put("index.html", before, [])
                    need(repair.read("index.html") == before == prev.public("index.html"),
                         "Rollback could not be verified")
                    print("ROLLBACK VERIFIED", flush=True)
            raise

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("test", "preflight", "publish"))
    mode = p.parse_args().mode
    test() if mode == "test" else release(mode)
