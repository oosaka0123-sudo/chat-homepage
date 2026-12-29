"""九州サーフマップの限定公開。トップにマップ、29ページのメニューにリンクだけを足す。

正本は oosaka0123-sudo/kyushu-surfer-ks（docs/surf-map.md）。section.html と assets は同リポジトリから生成。
plan=読み取りだけ / publish=公開 / remove=この変更だけを取り除く。
今の本番HTMLを読んで差し込むので、動画・BEST13・マガジン・地域ブログはそのまま残る。
"""
from __future__ import annotations

import difflib
import ftplib
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re
import ssl
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

HERE = Path(__file__).resolve().parent
BASE = "https://kyushu.rss7.net/"
FTP_ROOT = "/kyushu"
SPOTS = ("kizakihama", "okuragahama", "keya", "aoshima", "eguchihama", "koigaura", "kanegahama",
         "hitotsuba", "hatsu", "ikuragahama", "mitoma", "tategami", "umegahama")
HOME = "index.html"
PAGES = [HOME, "guide/index.html"] + [f"{d}/{s}/index.html" for d in ("spots", "guide") for s in SPOTS]
CSS, JS, RANK = "assets/ks-surf-map.css", "assets/ks-surf-map.js", "assets/ky-model-best13-v1.js"
NEW = (CSS, JS)
ALLOWED = frozenset(PAGES) | {CSS, JS, RANK}

START, END = "<!--ks-surf-map-->", "<!--/ks-surf-map-->"
HEAD_START, HEAD_END = "<!--ks-surf-map-head-->", "<!--/ks-surf-map-head-->"
BLOCKS = re.compile(r"<!--ks-surf-map-->.*?<!--/ks-surf-map-->|<!--ks-surf-map-head-->.*?<!--/ks-surf-map-head-->", re.S)
MENU_LINK = '<a href="/#surf-map" data-ks-surf-map-link>サーフマップ</a>'
MENU_RE = re.compile(r'<details class="menu">.*?</details>', re.S)
RANKING_RE = re.compile(r'<section\b[^>]*\bid="ranking"[^>]*>')
RANK_OLD = "const res = await fetch(url, {cache:'no-store', signal:stop.signal});\n            if (res.ok) next.set(id, await res.json());"
RANK_NEW = ("const json = await (globalThis.ksForecast ? globalThis.ksForecast(id) :\n"
            "              fetch(url, {cache:'no-store', signal:stop.signal}).then(res => res.ok ? res.json() : null));\n"
            "            if (json) next.set(id, json);")


class Stop(RuntimeError):
    pass


def check(ok, message):
    if not ok:
        raise Stop(message)


def version():
    return hashlib.sha256(b"".join((HERE / p).read_bytes() for p in NEW)).hexdigest()[:10]


def strip(text):
    return BLOCKS.sub("", text).replace(MENU_LINK, "")


def patch_page(path, raw):
    base = strip(raw.decode("utf-8"))
    check(base.count("</head>") == 1 and base.count("<body") == 1, "Unexpected markup: " + path)
    menus = MENU_RE.findall(base)
    check(len(menus) == 1, "Menu not found once: " + path)
    nav = re.search(r"<nav\b[^>]*>(?:\s*<div class=\"ks-menu-top\">)?", menus[0])
    check(nav, "Menu nav not found: " + path)
    out = base.replace(menus[0], menus[0][:nav.end()] + MENU_LINK + menus[0][nav.end():], 1)
    if path == HOME:
        found = list(RANKING_RE.finditer(out))
        check(len(found) == 1, "BEST13 section not found once")
        at = found[0].start()
        out = out[:at] + START + (HERE / "section.html").read_text(encoding="utf-8") + END + out[at:]
        v = version()
        out = out.replace("</head>", f'{HEAD_START}<link rel="stylesheet" href="./{CSS}?v={v}">'
                          f'<script type="module" src="./{JS}?v={v}"></script>{HEAD_END}</head>', 1)
    check(strip(out) == base, "Additions would change other content: " + path)
    return out.encode("utf-8")


def patch_rank(raw):
    text = raw.decode("utf-8")
    if RANK_NEW in text:
        return raw
    check(text.count(RANK_OLD) == 1, "BEST13 loader differs from the reviewed version")
    return text.replace(RANK_OLD, RANK_NEW).encode("utf-8")


def desired(mode, before):
    if mode == "remove":
        out = {p: strip(before[p].decode("utf-8")).encode("utf-8") for p in PAGES}
        out[RANK] = before[RANK].replace(RANK_NEW.encode(), RANK_OLD.encode())
        return out  # 使われなくなったCSS・JSは消さずに残す
    out = {p: patch_page(p, before[p]) for p in PAGES}
    for p in PAGES:
        check(patch_page(p, out[p]) == out[p], "Not idempotent: " + p)
    out[RANK] = patch_rank(before[RANK])
    out.update({p: (HERE / p).read_bytes() for p in NEW})
    return out


def https(path):
    url = BASE + (path[:-len("index.html")] if path.endswith("index.html") else path)
    req = Request(f"{url}?ksm={time.time_ns()}", headers={"Cache-Control": "no-cache", "User-Agent": "KyushuSurfMap/1.0"})
    for attempt in range(3):
        try:
            with urlopen(req, timeout=25) as r:
                check(r.status == 200 and r.geturl().split("?")[0] == url, "Unexpected HTTPS target: " + path)
                return r.read()
        except HTTPError as exc:
            if path in NEW and exc.code in (403, 404, 410, 500):  # 未設置のファイルに500を返すことがある
                return None
            if exc.code < 500 or attempt == 2:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(3)


def snapshot(paths):
    paths = sorted(paths)
    with ThreadPoolExecutor(max_workers=5) as pool:
        return dict(zip(paths, pool.map(https, paths)))


def connect():
    check(os.environ.get("CONFIRM_KYUSHU") == "kyushu.rss7.net", "Unexpected target")
    user, password = os.environ.get("KYUSHU_FTP_USER"), os.environ.get("KYUSHU_FTP_PASSWORD")
    check(user and password, "Kyushu FTPS credentials are missing")
    ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30)
    ftp.connect("ftp.lolipop.jp", 21)
    ftp.login(user, password)
    ftp.prot_p()
    return ftp


def read(ftp, path):
    p, buf = PurePosixPath(path), io.BytesIO()
    ftp.cwd(FTP_ROOT + ("" if str(p.parent) == "." else "/" + str(p.parent)))
    if p.name not in {PurePosixPath(n).name for n in ftp.nlst()}:
        return None
    ftp.retrbinary("RETR " + p.name, buf.write)
    return buf.getvalue()


def store(ftp, path, data):
    check(path in ALLOWED, "Refusing write outside allowlist: " + path)
    p = PurePosixPath(path)
    ftp.cwd(FTP_ROOT + ("" if str(p.parent) == "." else "/" + str(p.parent)))
    stage = f".{p.name}.{uuid4().hex}.ksm-tmp"
    ftp.storbinary("STOR " + stage, io.BytesIO(data))
    buf = io.BytesIO()
    ftp.retrbinary("RETR " + stage, buf.write)
    check(buf.getvalue() == data, "Staged bytes differ: " + path)
    ftp.rename(stage, p.name)


def run(mode):
    before = snapshot(ALLOWED)
    check(all(before[p] is not None for p in ALLOWED if p not in NEW), "A live file is missing")
    after = desired(mode, before)
    changed = [p for p in after if after[p] != before[p]]
    # 部品 → 他ページ → トップ の順。取り除くときはトップが先。
    changed.sort(key=lambda p: (p == HOME, not p.startswith("assets/"), p), reverse=mode == "remove")
    print(f"{mode}: {len(ALLOWED)} files checked, {len(changed)} differ")
    for p in changed:
        print(f"  {p}: {len(before[p] or b'')} -> {len(after[p])} bytes")
    if mode == "plan":
        cut = lambda b: re.sub(r"(<[a-z!/])", r"\n\1", b.decode("utf-8")).splitlines()
        for p in (HOME, "spots/kizakihama/index.html"):
            print("--- " + p)
            for line in list(difflib.unified_diff(cut(before[p]), cut(after[p]), lineterm="", n=2))[:60]:
                print(line[:160])
        return
    if not changed:
        print("No change needed")
        return
    backup = Path(os.environ["KSM_BACKUP_DIR"])
    with connect() as ftp:
        for p in changed:
            check(read(ftp, p) == before[p], "FTPS and HTTPS disagree: " + p)
            if before[p] is not None:
                (backup / p).parent.mkdir(parents=True, exist_ok=True)
                (backup / p).write_bytes(before[p])
        done = []
        try:
            for p in changed:
                done.append(p)
                store(ftp, p, after[p])
            time.sleep(3)
            live = snapshot(changed)
            bad = [p for p in changed if live[p] != after[p]]
            check(not bad, "Live bytes differ: " + ", ".join(bad))
        except Exception:
            print("Restoring previous files", file=sys.stderr)
            try:
                ftp.voidcmd("NOOP")
                back = ftp
            except Exception:
                back = connect()
            for p in reversed(done):
                if before[p] is not None:
                    store(back, p, before[p])
            raise
    print(f"{mode.upper()} OK: {len(changed)} files written and verified over HTTPS")


if __name__ == "__main__":
    try:
        check(len(sys.argv) == 2 and sys.argv[1] in ("plan", "publish", "remove"), "expected plan, publish or remove")
        run(sys.argv[1])
    except Stop as exc:
        print("ERROR:", exc, file=sys.stderr)
        raise SystemExit(1)
