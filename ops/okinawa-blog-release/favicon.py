"""Independently repair only the existing Okinawa weather-blog favicon links."""
import ftplib
import json
import os
from pathlib import Path
import re
import ssl
import sys
from datetime import date, datetime

from release import (CARD, INDEX, JST, LIST, ORIGIN, Store, bind, digest,
                     http, paths, require, route, wait_match)

ICON_PATH = "/os-favicon.svg"
ICON = b'<link rel="icon" type="image/svg+xml" href="/os-favicon.svg">'
PROTECTED = ("/", "/robots.txt", "/sitemap.xml", "/blog/sitemap.xml", ICON_PATH)
ICON_RE = re.compile(rb'<link\b[^>]*\brel\s*=\s*(?:"[^"]*(?:\bicon\b)[^"]*"|\x27[^\x27]*(?:\bicon\b)[^\x27]*\x27)[^>]*>', re.I)
# Current public archive has 8 entries. Refuse unreviewably large batches.
MAX_ISSUES = 32


def candidate(raw, path):
    require(raw is not None and raw.count(b'</head>') == 1 and raw.count(b'<head>') == 1,
            "Missing or ambiguous head: " + path)
    head = raw.split(b'</head>', 1)[0]
    canonical = f'rel="canonical" href="{ORIGIN + route(path)}"'.encode()
    require(head.count(canonical) == 1 and b'noindex' not in head.lower()
            and b'os-weather-blog' in raw, "Not a public weather blog: " + path)
    if path != INDEX:
        require(b'id="os-weather"' in raw, "Not a weather article: " + path)
    tags = ICON_RE.findall(head)
    if tags:
        require(tags == [ICON], "Unrecognized or duplicate favicon: " + path)
        return raw
    # No other HTML content (including whitespace) is changed.
    patched = raw.replace(b'</head>', ICON + b'</head>', 1)
    require(patched.replace(ICON, b'', 1) == raw, "Favicon edit is not additive")
    return patched


def published_paths(index, today):
    require(len(LIST.findall(index)) == 1, "Missing or ambiguous weather archive")
    cards = CARD.findall(index)
    require(0 < len(cards) <= MAX_ISSUES, "Unexpected weather archive size")
    dates = []
    for card in cards:
        matches = re.findall(rb'href="(\d{4}-\d{2}-\d{2})/"', card)
        require(len(matches) == 1, "Invalid weather archive card")
        value = matches[0].decode("ascii")
        require(date.fromisoformat(value).isoformat() == value and value <= today,
                "Invalid or future weather issue")
        dates.append(value)
    require(dates == sorted(set(dates), reverse=True), "Duplicate or unordered weather archive")
    return [INDEX] + [paths(d)[0] for d in dates]


def execute(store, get, today, expected=None, backup=None, wait=wait_match):
    store.allowed = {INDEX}
    index = store.current(INDEX)
    require(index is not None, "The public weather archive is missing")
    order = published_paths(index, today)
    store.allowed = set(order)
    old = {path: store.current(path) for path in order}
    require(old[INDEX] == index, "Archive changed while deriving scope")
    new = {path: candidate(old[path], path) for path in order}
    for path in order:
        wait(get, route(path), old[path])
    protected = {path: get(path) for path in PROTECTED}
    require(all(v[0] == 200 for v in protected.values())
            and b'<svg' in protected[ICON_PATH][1], "Existing public SVG or protected page unavailable")
    # Bind the entire source archive and guards, even unchanged paths, to the preflight.
    baseline = bind({**old, **{p: v[1] for p,v in protected.items()}}, order + list(PROTECTED))
    writes = [p for p in order if old[p] != new[p]]
    print("Favicon baseline SHA-256:", baseline)
    print("Favicon scope:", len(order), "existing HTML; writes:", len(writes))
    for p in writes:
        print(p, digest(old[p]), "->", digest(new[p]), "bytes added:", len(new[p])-len(old[p]))
    if backup is None:
        return baseline
    require(baseline == expected, "Favicon baseline changed; run preflight again")
    if not writes:
        print("No favicon changes needed.")
        return baseline
    backup.mkdir(parents=True, exist_ok=False)
    for i,p in enumerate(writes):
        (backup/f"{i}.before").write_bytes(old[p])
    (backup/"originals.json").write_text(json.dumps({p:digest(old[p]) for p in writes}))
    attempted = []
    try:
        for p in writes:
            # Never create an article, delete it, or pass through an externally supplied payload.
            require(old[p] is not None and new[p].replace(ICON,b'',1) == old[p],
                    "Existing icon-only edit required")
            attempted.append(p)
            store.replace(p, old[p], new[p])
            wait(get, route(p), new[p])
        require(all(get(p)==value for p,value in protected.items()),
                "Protected files changed during favicon repair")
        for p in order:
            require(store.current(p)==new[p], "FTPS readback changed: "+p)
            wait(get, route(p), new[p])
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
        if failures:
            raise RuntimeError("Manual favicon rollback review required: "+", ".join(failures))
        raise
    print("Verified favicon-only HTML edits over FTPS and HTTPS; protected pages, sitemap and SVG unchanged.")
    return baseline


def main():
    mode, expected = sys.argv[1:]
    require(mode in ("favicon-preflight", "favicon-publish"), "Wrong favicon mode")
    require(mode == "favicon-preflight" or re.fullmatch(r"[a-f0-9]{64}", expected),
            "A preflight baseline is required")
    with ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=20) as ftp:
        ftp.connect("ftp.lolipop.jp",21)
        ftp.login(os.environ["FTP_USER"], os.environ["FTP_PASSWORD"])
        ftp.prot_p()
        backup=Path(os.environ["RUNNER_TEMP"])/"okinawa-favicon-private-backup" if mode=="favicon-publish" else None
        execute(Store(ftp,datetime.now(JST).date().isoformat()),http,
                datetime.now(JST).date().isoformat(),expected,backup)


if __name__=="__main__":
    main()
