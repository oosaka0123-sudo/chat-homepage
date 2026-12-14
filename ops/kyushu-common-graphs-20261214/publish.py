"""Kyushu-only graph publication via the existing chat-homepage FTPS bridge.
Source: kyushu-surfer-ks PR #45, da19fe41d60bee72aea45cbdfa6192b61f7e9469.
Only the pinned JS and one script URL per 13 existing spot pages may change.
"""
import argparse
import ftplib
import hashlib
import io
import json
import os
from pathlib import Path
import ssl
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
HOST = "ftp.lolipop.jp"
DEST = "/kyushu"
BASE = "https://kyushu.rss7.net/"
ASSET = "assets/app.js"
OLD_BLOB = "371d164502d85fbff1510d78f79425f5c5a913a1"
NEW_BLOB = "204cfac56f88c5f0b172d9400cb502c3764e6a20"
OLD = b'src="../../assets/app.js"'
NEW = b'src="../../assets/app.js?v=ks-graphs-20261214"'
SPOTS = ("kizakihama", "okuragahama", "keya", "aoshima", "eguchihama", "koigaura",
         "kanegahama", "hitotsuba", "hatsu", "ikuragahama", "mitoma", "tategami", "umegahama")
PAGES = tuple(f"spots/{s}/index.html" for s in SPOTS)
ALLOWED = (ASSET,) + PAGES
LIMIT = 2_000_000

def blob(raw):
    return hashlib.sha1(("blob %d\0" % len(raw)).encode() + raw).hexdigest()

def check_path(name):
    if name not in ALLOWED:
        raise ValueError("unapproved path")

def patch_page(name, raw):
    check_path(name)
    if name not in PAGES or b'data-tabs="forecast"' not in raw:
        raise ValueError("not a forecast page")
    slug = name.split("/")[1].encode()
    if b'data-spot="' + slug + b'"' not in raw:
        raise ValueError("unexpected spot identity")
    if raw.count(OLD) == 1 and raw.count(NEW) == 0:
        return raw.replace(OLD, NEW, 1)
    if raw.count(NEW) == 1 and raw.count(OLD) == 0:
        return raw
    raise ValueError("unexpected script references")

def candidate(name, raw, asset):
    check_path(name)
    if blob(asset) != NEW_BLOB:
        raise ValueError("unapproved candidate asset")
    if name == ASSET:
        if blob(raw) not in (OLD_BLOB, NEW_BLOB):
            raise ValueError("unexpected live asset; no overwrite")
        return asset
    return patch_page(name, raw)

def remote_bytes(ftp, name):
    result = bytearray()
    def receive(chunk):
        if len(result) + len(chunk) > LIMIT:
            raise ValueError("oversized remote file")
        result.extend(chunk)
    ftp.retrbinary("RETR " + name, receive)
    return bytes(result)

def public_bytes(name):
    check_path(name)
    url = BASE + name + "?ks-graphs-verify=" + str(time.time_ns())
    req = Request(url, headers={"Cache-Control":"no-cache", "Accept-Encoding":"identity"})
    with urlopen(req, timeout=30) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError("unexpected public response")
        raw = response.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("oversized public file")
    return raw

def replace_checked(ftp, name, old, new):
    check_path(name)
    if remote_bytes(ftp, name) != old:
        raise ValueError("concurrent remote change; refusing overwrite")
    parent = name.rsplit("/", 1)[0]
    stage = parent + "/.ks-graphs-" + hashlib.sha256(new).hexdigest() + ".part"
    # Unique digest-based staging path; never overwrite an unrelated staging file.
    try:
        staged = remote_bytes(ftp, stage)
    except ftplib.error_perm as error:
        if not str(error).startswith("550"):
            raise
    else:
        if not new.startswith(staged):
            raise ValueError("unexpected staging bytes")
    ftp.storbinary("STOR " + stage, io.BytesIO(new))
    if remote_bytes(ftp, stage) != new or remote_bytes(ftp, name) != old:
        raise ValueError("staging or concurrent change check failed")
    ftp.rename(stage, name)
    if remote_bytes(ftp, name) != new:
        raise ValueError("remote content verification failed")

def save_snapshot(folder, old, new):
    folder.mkdir(parents=True, exist_ok=False)
    for label, files in (("backup",old),("candidate",new)):
        for name, raw in files.items():
            p = folder / label / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)
    manifest = {name: {"before":blob(old[name]),"after":blob(new[name])} for name in ALLOWED}
    (folder/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")

def verify_public(files):
    for name, raw in files.items():
        for attempt in range(5):
            if public_bytes(name) == raw:
                print("HTTPS verified:",name,flush=True)
                break
            if attempt < 4:
                time.sleep(3)
        else:
            raise ValueError("public bytes differ: "+name)

def rollback(user,password,attempted,old,new):
    rollback_failed = []
    with ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=30) as recovery:
        recovery.connect(HOST,21)
        recovery.login(user,password)
        recovery.prot_p()
        recovery.cwd(DEST)
        if recovery.pwd().rstrip("/") != DEST:
            raise ValueError("wrong remote root during rollback")
        for name in reversed(attempted):
            try:
                current=remote_bytes(recovery,name)
                if current==new[name]:
                    replace_checked(recovery,name,new[name],old[name])
                elif current!=old[name]:
                    raise ValueError("concurrent edit during rollback")
            except Exception:
                rollback_failed.append(name)
    if rollback_failed:
        raise RuntimeError("rollback requires manual review: "+",".join(rollback_failed))

def release(asset, folder):
    if os.getenv("CONFIRM_KYUSHU") != "kyushu.rss7.net":
        raise ValueError("target confirmation required")
    user, password = os.getenv("KYUSHU_FTP_USER"), os.getenv("KYUSHU_FTP_PASSWORD")
    if not user or not password:
        raise ValueError("existing FTPS credentials unavailable")
    with ftplib.FTP_TLS(context=ssl.create_default_context(),timeout=30) as ftp:
        ftp.connect(HOST,21)
        ftp.login(user,password)
        ftp.prot_p()
        ftp.cwd(DEST)
        if ftp.pwd().rstrip("/") != DEST:
            raise ValueError("wrong remote root")
        old = {name:remote_bytes(ftp,name) for name in ALLOWED}
        new = {name:candidate(name,old[name],asset) for name in ALLOWED}
        verify_public(old)
        save_snapshot(folder,old,new)
        attempted = []
        try:
            for name in ALLOWED:
                if old[name] != new[name]:
                    attempted.append(name)
                    replace_checked(ftp,name,old[name],new[name])
                    print("FTPS verified:",name,flush=True)
            verify_public(new)
        except Exception:
            print("Release failed; attempting guarded rollback using a new FTPS connection",flush=True)
            # The publishing connection may be unusable after a transfer failure.
            # Close it before establishing an independent, validated recovery session.
            ftp.close()
            rollback(user,password,attempted,old,new)
            verify_public(old)
            raise
    print("Kyushu-only graph release verified: 14 files",flush=True)

def check(asset, live_dir=None):
    assert blob(asset)==NEW_BLOB
    assert len(set(ALLOWED))==14
    for page in PAGES:
        slug=page.split("/")[1]
        raw=(f'<div data-tabs="forecast" data-spot="{slug}">'.encode()+OLD+b'</div>')
        patched=candidate(page,raw,asset)
        assert patched.replace(NEW,OLD)==raw
        assert candidate(page,patched,asset)==patched
        for invalid in (raw+OLD,raw.replace(OLD,b""),raw.replace(slug.encode(),b"wrong")):
            try:
                candidate(page,invalid,asset)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid page accepted")
        if live_dir:
            live=(live_dir/(slug+".html")).read_bytes()
            changed=candidate(page,live,asset)
            assert changed==live or changed.replace(NEW,OLD)==live
    for invalid in ("index.html","data/kizakihama.json","guide/kizakihama/index.html","../assets/app.js"):
        try:
            candidate(invalid,b"",asset)
        except ValueError:
            pass
        else:
            raise AssertionError("unapproved path accepted")
    try:
        candidate(ASSET,b"unexpected",asset)
    except ValueError:
        pass
    else:
        raise AssertionError("unexpected asset accepted")
    # Offline: prove recovery uses a new session, verifies its root, and restores
    # in reverse order without overwriting unexpected concurrent edits.
    from unittest.mock import MagicMock, patch
    attempted=[ASSET,PAGES[0]]
    old={name:b"old" for name in attempted}
    new={name:b"new" for name in attempted}
    with patch.object(ftplib,"FTP_TLS") as factory, patch(__name__+".remote_bytes",side_effect=lambda ftp,name:new[name]), patch(__name__+".replace_checked") as replace:
        recovery=MagicMock()
        factory.return_value.__enter__.return_value=recovery
        recovery.pwd.return_value=DEST
        rollback("test","test",attempted,old,new)
        assert factory.call_count==1
        recovery.cwd.assert_called_once_with(DEST)
        assert [call.args[1] for call in replace.call_args_list]==list(reversed(attempted))
        recovery.pwd.return_value="/wrong"
        try:
            rollback("test","test",attempted,old,new)
        except ValueError:
            pass
        else:
            raise AssertionError("wrong recovery root accepted")
    print("PASS pinned asset, 13 exact page replacements, idempotence, path and drift rejection, fresh-session rollback",flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--check-only",action="store_true")
    parser.add_argument("--live-dir",type=Path)
    parser.add_argument("--snapshot",type=Path,default=Path("build/kyushu-graphs-release"))
    args=parser.parse_args()
    data=(ROOT/"app.js").read_bytes()
    check(data,args.live_dir)
    if not args.check_only:
        release(data,args.snapshot)
