"""Kyushu forecast blog: add one existing favicon link, never replace the page."""
import ftplib
import os
import re
import ssl
import sys
from unittest.mock import patch as mock

from release import BLOG, SPOT, PATHS, PROTECTED, ROOT, SHA, current, http, replace, require, wait_public

ICON_PATH = "/assets/ks-favicon-20261202.svg"
ICON = b'<link rel="icon" type="image/svg+xml" href="/assets/ks-favicon-20261202.svg">'
ANCHOR = b'<link rel="canonical" href="https://kyushu.rss7.net/blog/">'
ROBOT = b'<meta name="robots" content="index,follow">'
ALL_PROTECTED = (*PROTECTED, PATHS[SPOT], ICON_PATH)

def patch_page(raw, production=True):
    require(raw.count(ANCHOR) == 1 and raw.count(b"</head>") == 1
            and raw.index(ANCHOR) < raw.index(b"</head>")
            and raw.count(b'id="spot-picker"') == 1
            and raw.count(b'id="forecast-blog-results"') == 1
            and raw.count(b"<option value=") == 13, "Unexpected forecast blog layout")
    robots = re.findall(rb'<meta name="robots" content="([^"]+)">', raw)
    require(robots == [b"index,follow"] or (not production and robots == [b"noindex,nofollow"]),
            "Unexpected search policy")
    # Do not overwrite a custom or competing icon declaration.
    icons = [tag for tag in re.findall(rb"<link\b[^>]*>", raw, flags=re.I)
             if re.search(rb"\brel\s*=\s*['\"][^'\"]*\bicon\b[^'\"]*['\"]", tag, flags=re.I)]
    if icons:
        require(icons == [ICON] and raw.count(ICON) == 1
                and raw.index(ICON) < raw.index(b"</head>"), "Unexpected existing favicon")
        return raw
    new = raw.replace(ANCHOR, ANCHOR + ICON, 1)
    require(new.replace(ICON, b"", 1) == raw, "Change outside the single favicon declaration")
    return new

def execute(ftp, getter, publishing, expected_sha=""):
    old = current(ftp, BLOG)
    require(old is not None and getter(PATHS[BLOG]) == (200,old), "FTPS and HTTPS blog differ")
    guards = {route:getter(route) for route in ALL_PROTECTED}
    require(all(status == 200 for status,_ in guards.values()), "Protected route unavailable")
    require(b"<svg" in guards[ICON_PATH][1], "Existing icon is not an SVG")
    new = patch_page(old)
    digest = SHA(old).hexdigest()
    print("Favicon preflight: blog/index.html only; original SHA-256:", digest, flush=True)
    print("Candidate SHA-256:", SHA(new).hexdigest(), flush=True)
    if new == old:
        print("ALREADY VERIFIED: correct favicon; zero writes", flush=True)
        return
    if not publishing:
        return
    require(expected_sha == digest, "Blog SHA differs from approved preflight")
    try:
        replace(ftp, BLOG, old, new)
        wait_public(PATHS[BLOG], new, getter)
        require(all(getter(route) == value for route,value in guards.items()),
                "Protected route changed during release")
    except Exception:
        # Restore only our exact candidate; never overwrite a concurrent edit.
        found = current(ftp, BLOG)
        if found == new:
            replace(ftp, BLOG, new, old)
            wait_public(PATHS[BLOG], old, getter)
        else:
            require(found == old, "Unexpected concurrent edit; did not overwrite")
        print("Rollback verified; favicon publication failed", flush=True)
        raise
    print("PASS: one blog HTML verified byte-for-byte; protected pages and SVG unchanged", flush=True)

def test():
    base = (b'<head>' + ROBOT + ANCHOR + b'</head><main><select id="spot-picker">'
            + b'<option value="x">'*13 + b'</select><div id="forecast-blog-results"></div></main>')
    new = patch_page(base)
    assert new != base and new.replace(ICON,b"",1) == base and patch_page(new) == new
    for bad in (base.replace(ANCHOR,b''),base.replace(ROBOT,b''),base.replace(b'</head>',b'<link rel="shortcut icon" href="/wrong.ico"></head>'),new+ICON):
        try: patch_page(bad)
        except RuntimeError: pass
        else: raise AssertionError("Expected invalid page rejection")
    def scenario(mode, expected, fail=False):
        state = [base]; writes = []
        def get(route):
            if route == PATHS[BLOG]:
                return (500,b'') if fail and state[0] == new else (200,state[0])
            return 200,(b'<svg/>' if route == ICON_PATH else b'protected')
        def change(_,rel,old,updated):
            assert rel == BLOG and state[0] == old
            writes.append((old,updated));state[0]=updated
        with mock(__name__+".current",side_effect=lambda _,rel:state[0]),mock(__name__+".replace",side_effect=change),mock("release.time.sleep"):
            try: execute(None,get,mode,expected)
            except RuntimeError:
                assert fail or expected != SHA(base).hexdigest()
        return state[0],writes
    assert scenario(False,"")== (base,[])
    assert scenario(True,"wrong")== (base,[])
    correct=SHA(base).hexdigest()
    assert scenario(True,correct)==(new,[(base,new)])
    assert scenario(True,correct,True)==(base,[(base,new),(new,base)])
    print("PASS: favicon exact insertion, preflight no writes, digest guard, one-file scope and rollback",flush=True)

if __name__ == "__main__":
    mode=sys.argv[1]
    if mode == "test": test()
    elif mode in ("favicon-preflight","favicon-publish"):
        require(os.environ.get("CONFIRM_KYUSHU")=="kyushu.rss7.net","Wrong approved destination")
        with ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=20) as ftp:
            ftp.connect("ftp.lolipop.jp",21)
            ftp.login(os.environ["KYUSHU_FTP_USER"],os.environ["KYUSHU_FTP_PASSWORD"])
            ftp.prot_p()
            execute(ftp,http,mode=="favicon-publish",os.environ.get("EXPECTED_BLOG_SHA256",""))
    else:
        raise SystemExit("Unknown favicon mode")
