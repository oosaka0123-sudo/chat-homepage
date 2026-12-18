"""Restricted FTPS release for kyushu.rss7.net: four pages (/blog/, /about/, /privacy/, /contact/), sitemap.xml and
robots.txt. Nothing else is written. Modes: check (read only, HTTPS), preflight (read only, also FTPS), publish."""
import ftplib
import io
import os
import pathlib
import ssl
import sys
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from patch import ORDER, ORIGIN, PAGES, ROBOTS, Head, already_done, check, transform  # noqa: E402

HOST = "ftp.lolipop.jp"
REMOTE_ROOT = "/kyushu"
LIMIT = 2 * 1024 * 1024
GUARD = ("index.html", "spots/kizakihama/index.html", "guide/index.html")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def public(path):
    url = f"{ORIGIN}/{path}?ks_search_more={uuid4().hex}"
    req = Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "KyushuSearchRelease/1.0",
                                "Accept-Encoding": "identity"})
    try:
        with build_opener(NoRedirect).open(req, timeout=20) as r:
            check(r.geturl().split("?")[0] == url.split("?")[0], "Unexpected redirect: " + path)
            check(not r.headers.get_all("X-Robots-Tag"), "Unexpected X-Robots-Tag header: " + path)
            raw = r.read(LIMIT + 1)
    except HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}: {path}") from None
    check(len(raw) <= LIMIT, "Unexpected file size: " + path)
    return raw


def app_still_hidden():
    h = Head(public("app/").decode("utf-8"), ORIGIN + "/app/")
    check(any("noindex" in r for r in h.robots), "/app/ lost its noindex")


def split(p):
    path = pathlib.PurePosixPath(p)
    check(".." not in path.parts and not path.is_absolute(), "Bad path: " + p)
    return REMOTE_ROOT if str(path.parent) == "." else REMOTE_ROOT + "/" + str(path.parent), path.name


def connect():
    user, password = os.environ.get("FTP_USER"), os.environ.get("FTP_PASS")
    check(bool(user and password), "FTPS credentials missing")
    f = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=25)
    f.connect(HOST, 21)
    f.login(user, password)
    f.prot_p()
    return f


def find(ftp, p):
    d, name = split(p)
    ftp.cwd(d)
    check(ftp.pwd().rstrip("/") == d, "Unexpected FTPS folder: " + d)
    if name not in {pathlib.PurePosixPath(i).name for i in ftp.nlst()}:
        return None
    raw = io.BytesIO()
    ftp.retrbinary("RETR " + name, raw.write)
    return raw.getvalue()


def write_atomic(ftp, p, b):
    d, name = split(p)
    ftp.cwd(d)
    stage = "ks-search-more-" + uuid4().hex + ".stage"
    done = False
    try:
        ftp.storbinary("STOR " + stage, io.BytesIO(b))
        got = io.BytesIO()
        ftp.retrbinary("RETR " + stage, got.write)
        check(got.getvalue() == b, "Stage differs: " + p)
        ftp.rename(stage, name)
        done = True
    finally:
        if not done and stage in {pathlib.PurePosixPath(i).name for i in ftp.nlst()}:
            ftp.delete(stage)
    check(find(ftp, p) == b, "FTPS readback differs: " + p)


def main():
    mode = os.environ.get("RELEASE_MODE")
    check(mode in {"check", "preflight", "publish"}, "Unexpected mode")
    live = {p: public(p if p.endswith((".txt", ".xml")) else p[: -len("index.html")]) for p in ORDER}
    app_still_hidden()
    if already_done(live):
        print("PUBLISH OK: the four pages, sitemap.xml and robots.txt are already in place", flush=True)
        return
    after = transform(live)
    new_rules = [l for l in after[ROBOTS].decode().splitlines() if l not in live[ROBOTS].decode().splitlines()]
    print("robots.txt would add: " + ", ".join(new_rules), flush=True)
    if mode == "check":
        print("CHECK OK: read only over HTTPS; the release would write " + ", ".join(ORDER) + " only", flush=True)
        return
    work = pathlib.Path("kyushu-search-more-report/before")
    work.mkdir(parents=True, exist_ok=False)
    keep = {p: public(p[: -len("index.html")]) for p in GUARD}
    with connect() as ftp:
        before = {p: find(ftp, p) for p in ORDER}
        check(all(before[p] == live[p] for p in ORDER), "FTPS/HTTPS baseline mismatch")
        for p in ORDER:
            target = work / p
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(before[p])
        print("PREFLIGHT OK: four pages, sitemap.xml and robots.txt only", flush=True)
        if mode == "preflight":
            return
        touched = []
        try:
            for p in ORDER:
                check(find(ftp, p) == before[p], "Concurrent edit: " + p)
                touched.append(p)
                write_atomic(ftp, p, after[p])
            for p in ORDER:
                route = p if p.endswith((".txt", ".xml")) else p[: -len("index.html")]
                check(public(route) == after[p], "HTTPS verification failed: " + p)
            for p in GUARD:
                check(public(p[: -len("index.html")]) == keep[p], "Protected page changed: " + p)
            app_still_hidden()
            print("PUBLISH OK: four pages, sitemap.xml and robots.txt verified over HTTPS; other pages unchanged", flush=True)
        except Exception:
            failed = []
            with connect() as restore:
                for p in reversed(touched):
                    try:
                        if find(restore, p) == after[p]:
                            write_atomic(restore, p, before[p])
                        check(find(restore, p) == before[p], "Rollback conflict: " + p)
                    except Exception:
                        failed.append(p)
            print("Rollback " + ("needs review: " + ", ".join(failed) if failed else "verified"), flush=True)
            raise


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(str(exc) if isinstance(exc, (RuntimeError, ValueError)) or type(exc).__name__ == "Stop" else type(exc).__name__,
              file=sys.stderr)
        sys.exit(1)
