"""Explicitly guarded one-page release for three region local-blog list styles."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

TARGET = "local-blog/index.html"
STYLES = {
  "kyushu": "<style id=\"klb-index-card-style\">\n[data-klb-list]{grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}\n[data-klb-list] .klb-item{min-width:0}\n[data-klb-list] .klb-card{position:relative;border-radius:12px}\n[data-klb-list] .klb-card:hover,[data-klb-list] .klb-card:focus-visible{border-color:var(--teal-pale,#88b1b6)}\n[data-klb-list] .klb-card-body{min-width:0;padding:12px 14px 16px;gap:6px}\n[data-klb-list] .klb-meta{gap:4px 8px;font-size:11px;line-height:1.6}\n[data-klb-list] .klb-meta time{order:-1}\n[data-klb-list] .klb-tag,[data-klb-list] .klb-cat{border:1px solid rgba(136,177,182,.35);border-radius:99px;padding:0 8px}\n[data-klb-list] .klb-card-title{font-size:16px;line-height:1.5;font-weight:700;overflow-wrap:anywhere}\n[data-klb-list] .klb-desc{font-size:12px;line-height:1.7;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}\n@media(max-width:720px){\n  [data-klb-list]{grid-template-columns:minmax(0,1fr);gap:10px}\n  [data-klb-list] .klb-card{display:grid;grid-template-columns:40% minmax(0,1fr);min-height:96px}\n  [data-klb-list] .klb-card img{position:absolute;inset:0 auto 0 0;width:40%;height:100%;aspect-ratio:auto;object-fit:cover}\n  [data-klb-list] .klb-card-body{grid-column:2;padding:8px 10px;gap:4px}\n  [data-klb-list] .klb-card-title{font-size:14px;margin:4px 0 0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}\n  [data-klb-list] .klb-desc{display:none}\n}\n</style>",
  "okinawa": "<style id=\"olb-index-card-style\">\n[data-olb-list]{grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}\n[data-olb-list] .olb-item{min-width:0}\n[data-olb-list] .olb-card{position:relative;border-radius:12px}\n[data-olb-list] .olb-card:hover,[data-olb-list] .olb-card:focus-visible{border-color:var(--teal-pale,#88b1b6)}\n[data-olb-list] .olb-card-body{min-width:0;padding:12px 14px 16px;gap:6px}\n[data-olb-list] .olb-meta{gap:4px 8px;font-size:11px;line-height:1.6}\n[data-olb-list] .olb-meta time{order:-1}\n[data-olb-list] .olb-tag,[data-olb-list] .olb-cat{border:1px solid rgba(136,177,182,.35);border-radius:99px;padding:0 8px}\n[data-olb-list] .olb-card-title{font-size:16px;line-height:1.5;font-weight:700;overflow-wrap:anywhere}\n[data-olb-list] .olb-desc{font-size:12px;line-height:1.7;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}\n@media(max-width:720px){\n  [data-olb-list]{grid-template-columns:minmax(0,1fr);gap:10px}\n  [data-olb-list] .olb-card{display:grid;grid-template-columns:40% minmax(0,1fr);min-height:96px}\n  [data-olb-list] .olb-card img{position:absolute;inset:0 auto 0 0;width:40%;height:100%;aspect-ratio:auto;object-fit:cover}\n  [data-olb-list] .olb-card-body{grid-column:2;padding:8px 10px;gap:4px}\n  [data-olb-list] .olb-card-title{font-size:14px;margin:4px 0 0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}\n  [data-olb-list] .olb-desc{display:none}\n}\n</style>",
  "tohoku": "<style id=\"tlb-index-card-style\">\n[data-tlb-list]{grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}\n[data-tlb-list] .tlb-item{min-width:0}\n[data-tlb-list] .tlb-card{position:relative;border-radius:12px}\n[data-tlb-list] .tlb-card:hover,[data-tlb-list] .tlb-card:focus-visible{border-color:var(--teal-pale,#88b1b6)}\n[data-tlb-list] .tlb-card-body{min-width:0;padding:12px 14px 16px;gap:6px}\n[data-tlb-list] .tlb-meta{gap:4px 8px;font-size:11px;line-height:1.6}\n[data-tlb-list] .tlb-meta time{order:-1}\n[data-tlb-list] .tlb-tag,[data-tlb-list] .tlb-cat{border:1px solid rgba(136,177,182,.35);border-radius:99px;padding:0 8px}\n[data-tlb-list] .tlb-card-title{font-size:16px;line-height:1.5;font-weight:700;overflow-wrap:anywhere}\n[data-tlb-list] .tlb-desc{font-size:12px;line-height:1.7;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}\n@media(max-width:720px){\n  [data-tlb-list]{grid-template-columns:minmax(0,1fr);gap:10px}\n  [data-tlb-list] .tlb-card{display:grid;grid-template-columns:40% minmax(0,1fr);min-height:96px}\n  [data-tlb-list] .tlb-card img{position:absolute;inset:0 auto 0 0;width:40%;height:100%;aspect-ratio:auto;object-fit:cover}\n  [data-tlb-list] .tlb-card-body{grid-column:2;padding:8px 10px;gap:4px}\n  [data-tlb-list] .tlb-card-title{font-size:14px;margin:4px 0 0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}\n  [data-tlb-list] .tlb-desc{display:none}\n}\n</style>"
}
PREFIX = {"kyushu": "klb", "okinawa": "olb", "tohoku": "tlb"}


def need(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def patch(region, raw):
    p = PREFIX[region]
    style = STYLES[region].encode()
    marker = f'<style id="{p}-index-card-style">'.encode()
    need(isinstance(raw, bytes) and raw.count(b"</head>") == 1, "Unexpected page document")
    need(raw.replace(style, b"", 1).count(f'data-{p}-list'.encode()) == 1, "Expected exact list marker once")
    if marker in raw:
        need(raw.count(marker) == 1 and raw.count(style) == 1, "Conflicting existing list style")
        return raw
    out = raw.replace(b"</head>", style + b"</head>", 1)
    need(out.replace(style, b"", 1) == raw, "Non-local patch")
    return out


def load_publisher(region):
    folder = Path(__file__).resolve().parents[1] / f"{region}-local-blog"
    sys.path.append(str(folder))
    spec = importlib.util.spec_from_file_location(f"release_{region}", folder / "publish.py")
    need(spec and spec.loader, "Existing publisher not found")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def atomic(remote, data):
    # Existing /local-blog directory only; never creates directories or direct-writes.
    need(remote.cd("local-blog"), "Missing region's local-blog directory")
    stage = "index.html." + uuid4().hex[:12] + ".index-style-stage"
    ftp = remote.ftp
    ftp.storbinary("STOR " + stage, io.BytesIO(data))
    b = io.BytesIO()
    try:
        ftp.retrbinary("RETR " + stage, b.write)
        need(b.getvalue() == data, "Temporary file readback mismatch")
        ftp.rename(stage, "index.html")
    except BaseException:
        try:
            ftp.delete(stage)
        except Exception:
            pass
        raise
    need(remote.fresh_read(TARGET) == data, "FTPS readback mismatch")


def run(region, mode, expected="", mod=None):
    mod = mod or load_publisher(region)
    raw = mod.public(TARGET)
    out = patch(region, raw)
    print(region, TARGET, "before", sha(raw), "after", sha(out), flush=True)
    # Scheduled producer may already have added the identical style: no write needed.
    if out == raw:
        print("NO-OP: exact list style already present")
        return
    if mode == "plan":
        return
    need(mode == "publish" and re.fullmatch(r"[0-9a-f]{64}", expected or "") and sha(raw) == expected,
         "Live preflight SHA changed; request new approval")
    need(os.environ.get("CONFIRM_INDEX_DOMAIN") == f"{region}.rss7.net", "Unconfirmed target")
    ftp = mod.connect()
    remote = mod.Remote(ftp)
    try:
        need(remote.fresh_read(TARGET) == raw and mod.public(TARGET) == raw, "Pre-write mismatch")
        try:
            atomic(remote, out)
            need(mod.public(TARGET) == out, "HTTPS byte readback mismatch")
        except BaseException:
            current = remote.fresh_read(TARGET)
            if current == out:
                atomic(remote, raw)
                need(mod.public(TARGET) == raw, "HTTPS rollback verification failed")
                print("Restored prior exact bytes")
            elif current != raw:
                print("CONCURRENT CHANGE: no rollback performed; inspect live page")
            raise
        print("PUBLISH OK: exact one-page style insert")
    finally:
        ftp.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("region", choices=sorted(STYLES))
    ap.add_argument("mode", choices=["plan", "publish"])
    ap.add_argument("--expected", default="")
    args = ap.parse_args()
    run(args.region, args.mode, args.expected)


if __name__ == "__main__":
    main()
