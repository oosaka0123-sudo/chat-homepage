"""Guarded add-only Tohoku sitemap release. Preserves existing crawl and indexing directives."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ftplib
import hashlib
from html.parser import HTMLParser
import io
import os
import re
import ssl
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4
import xml.etree.ElementTree as ET

ORIGIN = "https://tohoku.rss7.net"
HOST = "ftp.lolipop.jp"
DEST = "/tohoku"
SITEMAP = "sitemap.xml"
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
SPOTS = "misawa momoishi shichiri-nagahama taneichi namiita koizumi shobutahama sendai-shinko kitaizumi iwasawa yotsukura miyazawa nishime miyanoura yunohama".split()
PAGES = ["/"] + [f"/spots/{s}/" for s in SPOTS]
ROBOTS = b"User-agent: *\nAllow: /"
XML_MIME = {"application/xml", "text/xml"}
MISSING_500_SHA = "b5ab639755fa09e4ddd00d82326e8df5160d861de78a357c4f1e410b5b5d52d1"

def require(condition, explanation):
    if not condition:
        raise ValueError(explanation)

def sitemap():
    ET.register_namespace("", NS)
    tree = ET.Element(f"{{{NS}}}urlset")
    for path in PAGES:
        entry = ET.SubElement(tree, f"{{{NS}}}url")
        ET.SubElement(entry, f"{{{NS}}}loc").text = ORIGIN + path
    ET.indent(tree, space="  ")
    return ET.tostring(tree, encoding="utf-8", xml_declaration=True) + b"\n"

def validate_xml(data):
    parsed = ET.fromstring(data)
    require(parsed.tag == f"{{{NS}}}urlset", "Unexpected sitemap root")
    expected = [ORIGIN + path for path in PAGES]
    found = [item.text for item in parsed.findall(f"{{{NS}}}url/{{{NS}}}loc")]
    require(len(expected) == len(set(expected)) == 16 and found == expected, "Sitemap must list exactly the 16 verified Tohoku content URLs")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.noindex = False
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and (a.get("name") or "").lower() == "robots":
            self.noindex |= "noindex" in re.split(r"[\s,]+", (a.get("content") or "").lower())

def public(path):
    url = ORIGIN + path
    request = Request(url + "?ts-sitemap-check=" + uuid4().hex,
                      headers={"User-Agent": "TohokuSitemapVerification/1.0",
                               "Cache-Control": "no-cache", "Accept-Encoding": "identity"})
    try:
        with build_opener(NoRedirect).open(request, timeout=15) as response:
            require(response.status == 200, "Unexpected HTTPS status: " + path)
            require(response.geturl().split("?", 1)[0] == url, "Unexpected HTTPS destination: " + path)
            raw = response.read(2_000_001)
            require(len(raw) <= 2_000_000, "Oversized HTTPS response: " + path)
            return (200, response.headers.get_content_type(), raw)
    except HTTPError as exc:
        with exc:
            return (exc.code, exc.headers.get_content_type(), exc.read(2049))

def protected(get):
    status, _, robots = get("/robots.txt")
    require(status == 200 and robots.replace(b"\r\n", b"\n").strip() == ROBOTS,
            "Existing crawl protection differs; stop")
    def page(path):
        status, mime, raw = get(path)
        head = Head()
        if status == 200 and mime == "text/html":
            head.feed(raw.decode("utf-8"))
        require(head.noindex, "Page is unavailable or its noindex guard is not intact: " + path)
        return hashlib.sha256(raw).hexdigest()
    with ThreadPoolExecutor(max_workers=7) as pool:
        return (robots, tuple(pool.map(page, PAGES)))

def expected_missing(status, mime, raw):
    return status in {404, 410} or (status == 500 and mime == "text/html" and hashlib.sha256(raw).hexdigest() == MISSING_500_SHA)

def check_before(existing, served, candidate):
    status, mime, raw = served
    if existing is None:
        require(expected_missing(status, mime, raw), "Unexpected HTTP result for absent FTPS sitemap; stop")
        return False
    require(existing == candidate and status == 200 and mime in XML_MIME and raw == candidate,
            "Existing FTPS sitemap differs or has an HTTP problem; no overwrite or server rule change authorized")
    return True

def connect():
    require(os.environ.get("CONFIRM_TOHOKU") == "tohoku.rss7.net", "Missing exact target confirmation")
    require(bool(os.environ.get("TOHOKU_FTP_USER") and os.environ.get("TOHOKU_FTP_PASSWORD")), "Tohoku bridge credential binding missing")
    ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=22)
    try:
        ftp.connect(HOST, 21)
        ftp.login(os.environ["TOHOKU_FTP_USER"], os.environ["TOHOKU_FTP_PASSWORD"])
        ftp.prot_p()
    except Exception:
        ftp.close()
        raise
    return ftp

def listing(ftp):
    ftp.cwd(DEST)
    require(ftp.pwd().rstrip("/") == DEST, "Wrong FTPS directory")
    return dict(ftp.mlsd())

def read(ftp, name, optional=False):
    require(name in {SITEMAP, "index.html", "robots.txt"} or re.fullmatch(r"sitemap-[a-f0-9]{32}\.ksstage", name),
            "Blocked FTPS path")
    entry = listing(ftp).get(name)
    if entry is None and optional:
        return None
    require(entry is not None and entry.get("type") == "file", "Not a regular FTPS file: " + name)
    data = io.BytesIO()
    ftp.retrbinary("RETR " + name, data.write)
    return data.getvalue()

def verify(get, candidate):
    status, mime, data = get("/sitemap.xml")
    require(status == 200 and mime in XML_MIME and data == candidate, "Public sitemap is not HTTP 200 XML with exact bytes")
    validate_xml(data)

def run(mode):
    candidate = sitemap()
    validate_xml(candidate)
    if mode == "test":
        test(candidate)
        return
    if mode == "check-public":
        protected(public)
        print("PASS: all 16 public Tohoku routes respond and maintain noindex; existing robots remains unchanged")
        return
    before = protected(public)
    with connect() as ftp:
        require(read(ftp, "robots.txt") == before[0], "FTPS and HTTPS robots mismatch")
        require(hashlib.sha256(read(ftp, "index.html")).hexdigest() == before[1][0], "FTPS and HTTPS root mismatch")
        existing = read(ftp, SITEMAP, optional=True)
        status = public("/sitemap.xml")
        already = check_before(existing, status, candidate)
        print(f"PREFLIGHT OK: FTPS sitemap {'already matches' if already else 'absent'}, HTTPS {status[0]}; 16 pages and robots still protected.", flush=True)
        if mode == "preflight" or already:
            return
        stage = f"sitemap-{uuid4().hex}.ksstage"
        require(read(ftp, stage, optional=True) is None, "Unexpected staging file")
        rename_attempted = False
        try:
            ftp.storbinary("STOR " + stage, io.BytesIO(candidate))
            require(read(ftp, stage) == candidate, "FTPS staging bytes differ")
            require(read(ftp, SITEMAP, optional=True) is None and expected_missing(*public("/sitemap.xml")),
                    "Concurrent sitemap appearance, no overwrite")
            require(read(ftp, "robots.txt") == before[0], "robots changed before rename")
            rename_attempted = True
            ftp.rename(stage, SITEMAP)
            require(read(ftp, SITEMAP) == candidate, "FTPS final sitemap bytes differ")
            verify(public, candidate)
            require(protected(public) == before, "Concurrent modification to protected public pages")
            print("PUBLISH OK: only sitemap.xml added; public XML (16 URLs), noindex and unchanged robots verified.", flush=True)
        except Exception:
            with connect() as recovery:
                current = read(recovery, SITEMAP, optional=True)
                staged = read(recovery, stage, optional=True)
                if rename_attempted and current == candidate and staged is None:
                    # Rename consumed our unique staging object. Never delete a pre-existing sitemap.
                    recovery.delete(SITEMAP)
                    require(read(recovery, SITEMAP, optional=True) is None and expected_missing(*public("/sitemap.xml")),
                            "Rollback not confirmed")
                    print("Rollback verified: original absent sitemap restored.", flush=True)
                elif current is not None:
                    print("Rollback left non-owned sitemap untouched.", flush=True)
                if staged is not None:
                    recovery.delete(stage)
                    require(read(recovery, stage, optional=True) is None, "Staging cleanup not confirmed")
            raise

def test(data):
    def must_reject(action):
        try:
            action()
        except (ValueError, ET.ParseError):
            return
        raise AssertionError("Expected fail-closed behaviour")
    must_reject(lambda: check_before(None, (500, "text/html", b"unrelated server error"), data))
    from unittest.mock import patch
    with patch.dict(globals(), {"MISSING_500_SHA": hashlib.sha256(b"fixture").hexdigest()}):
        assert check_before(None, (500, "text/html", b"fixture"), data) is False
        must_reject(lambda: check_before(None, (500, "text/plain", b"fixture"), data))
    assert check_before(None, (404, "text/html", b""), data) is False
    assert check_before(data, (200, "text/xml", data), data) is True
    must_reject(lambda: check_before(b"existing", (500, "text/html", b""), data))
    must_reject(lambda: check_before(None, (301, "text/html", b""), data))
    must_reject(lambda: check_before(data, (500, "text/html", b""), data))
    must_reject(lambda: check_before(data, (200, "text/html", data), data))
    must_reject(lambda: validate_xml(data.replace(b"tohoku.rss7.net", b"another.rss7.net", 1)))
    live = lambda path: (200, "text/plain", ROBOTS) if path == "/robots.txt" else (200, "text/html", b'<meta name="robots" content="noindex,nofollow">')
    assert len(protected(live)[1]) == 16
    must_reject(lambda: protected(lambda p: (200, "text/plain", b"User-agent: *\nDisallow: /") if p == "/robots.txt" else live(p)))
    must_reject(lambda: protected(lambda p: (200, "text/html", b"<title>indexable</title>") if p == "/spots/misawa/" else live(p)))
    # Exercise the actual release entry point against in-memory FTPS and HTTPS.
    from contextlib import redirect_stdout
    from unittest.mock import patch

    class FakeFTP:
        def __init__(self, corrupt=False):
            self.files = {"index.html": live("/")[2], "robots.txt": ROBOTS}
            self.writes = []
            self.corrupt = corrupt
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
        def cwd(self, path):
            assert path == DEST
        def pwd(self):
            return DEST
        def mlsd(self):
            return [(name, {"type": "file"}) for name in self.files]
        def retrbinary(self, command, write):
            write(self.files[command.removeprefix("RETR ")])
        def storbinary(self, command, buf):
            name = command.removeprefix("STOR ")
            assert re.fullmatch(r"sitemap-[a-f0-9]{32}\.ksstage", name)
            self.writes.append("stage")
            self.files[name] = buf.read()
        def rename(self, old, new):
            assert old.endswith(".ksstage") and new == SITEMAP and new not in self.files
            self.writes.append("rename")
            self.files[new] = self.files.pop(old)
        def delete(self, name):
            assert name == SITEMAP or name.endswith(".ksstage")
            self.writes.append("delete")
            del self.files[name]
        def get(self, path):
            if path == "/sitemap.xml":
                if SITEMAP not in self.files:
                    return (404, "text/html", b"")
                return (200, "text/xml", b"invalid") if self.corrupt else (200, "text/xml", self.files[SITEMAP])
            return live(path)

    mock = FakeFTP()
    original = dict(mock.files)
    with redirect_stdout(io.StringIO()), patch.dict(globals(), {"connect": lambda: mock, "public": mock.get}):
        run("preflight")
        assert mock.writes == [] and mock.files == original
        run("publish")
        assert mock.writes == ["stage", "rename"] and mock.files == original | {SITEMAP: data}
        run("publish")
        assert mock.writes == ["stage", "rename"], "Repeat dispatch must not write"
    mock = FakeFTP(corrupt=True)
    with redirect_stdout(io.StringIO()), patch.dict(globals(), {"connect": lambda: mock, "public": mock.get}):
        must_reject(lambda: run("publish"))
        assert mock.writes == ["stage", "rename", "delete"] and mock.files == original
    mock = FakeFTP()
    mock.files[SITEMAP] = b"existing"
    with redirect_stdout(io.StringIO()), patch.dict(globals(), {"connect": lambda: mock, "public": mock.get}):
        must_reject(lambda: run("publish"))
        assert mock.writes == [] and mock.files[SITEMAP] == b"existing"
    print("PASS: mocked preflight/publish/rollback; exact XML scope, no overwrite, status/MIME guards and protected robots/noindex checks")

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("mode", choices=("test", "check-public", "preflight", "publish"))
    try:
        run(cli.parse_args().mode)
    except Exception as exc:
        # Keep raw FTPS exception strings out of Actions logs.
        print("Stopped:", str(exc) if type(exc) is ValueError else type(exc).__name__, flush=True)
        raise SystemExit(1)
