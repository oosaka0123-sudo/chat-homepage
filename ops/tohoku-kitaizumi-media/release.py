"""Manual-only, exact three-file Kitaizumi media delivery.

The ordinary CMS/forecast file types, limits and schedules are not changed.
Only the approved WebP poster and two compressed clips can be delivered.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import sys

spec = importlib.util.spec_from_file_location("tohoku_delivery", Path(__file__).parent.parent / "tohoku-cms-daily/deploy.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)
NAMES = {"26813.mp4":1_900_000,"26814.mp4":1_900_000,"poster.webp":80_000}
PREFIX = "media/kitaizumi/"

def read_media(source):
    root = Path(source) / "site/media/kitaizumi/web"
    deploy.require(root.is_dir() and not root.is_symlink(), "media folder missing")
    deploy.require({p.name for p in root.iterdir()} == set(NAMES), "exact three media files required")
    result = {}
    for name, limit in NAMES.items():
        p = root / name
        deploy.require(p.is_file() and not p.is_symlink(), "invalid media file")
        data = p.read_bytes()
        deploy.require(0 < len(data) <= limit, "media size limit: " + name)
        if name.endswith(".mp4"):
            deploy.require(data[4:8] == b"ftyp", "invalid MP4 header")
        else:
            deploy.require(data[:4] == b"RIFF" and data[8:12] == b"WEBP", "invalid WebP header")
        result[PREFIX + name] = data
    return result

def deliver(files, server, mode, expected, get=deploy.https_get):
    deploy.require(set(files) == {PREFIX + name for name in NAMES}, "unexpected media paths")
    deploy.require(mode in ("preflight","publish"), "invalid mode")
    if mode == "publish":
        deploy.require(bool(expected), "publish requires reviewed digest")
    prior = deploy.TYPES.get("mp4")
    deploy.TYPES["mp4"] = {"video/mp4"}
    try:
        entry = deploy.deliver(files, server, mode, "full", get=get, expect_digest=expected)
        if mode == "publish":
            for rel, data in files.items():
                deploy.check_public(rel, data, get)
        entry["scope"] = "kitaizumi-media-only"
        return entry
    finally:
        if prior is None:
            del deploy.TYPES["mp4"]
        else:
            deploy.TYPES["mp4"] = prior

def test():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "site/media/kitaizumi/web"
        folder.mkdir(parents=True)
        for name in NAMES:
            (folder/name).write_bytes(b"\0\0\0\x18ftypisom" if name.endswith(".mp4") else b"RIFF\0\0\0\0WEBPdummy")
        files = read_media(tmp)
        class Fake:
            def __init__(self):
                self.files = {"index.html":b"untouched"}
                self.ops = []
            def read(self, name):
                return self.files.get(name)
            def write(self,name,data):
                self.ops.append(name)
                self.files[name] = data
            def delete(self,name):
                del self.files[name]
        fake = Fake()
        def get(rel):
            return 200, ("video/mp4" if rel.endswith(".mp4") else "image/webp"), fake.files[rel]
        digest = deploy.site_digest(files)
        assert deliver(files,fake,"preflight",None,get)["result"] == "preflight only"
        assert not fake.ops
        for bad in ("0"*64, None):
            try:
                deliver(files,fake,"publish",bad,get)
            except deploy.Stop:
                pass
            else:
                raise AssertionError("pin required")
        assert not fake.ops
        assert deliver(files,fake,"publish",digest,get)["result"].startswith("published")
        assert set(fake.ops) == set(files) and fake.files["index.html"] == b"untouched"
        assert "mp4" not in deploy.TYPES
        rollback = Fake()
        try:
            deliver(files,rollback,"publish",digest,lambda rel:(500,"",b""))
        except deploy.Stop:
            pass
        else:
            raise AssertionError("HTTPS failure must stop")
        assert rollback.files == {"index.html":b"untouched"}
        (folder/"unexpected.mp4").write_bytes(b"x")
        try:
            read_media(tmp)
        except deploy.Stop:
            pass
        else:
            raise AssertionError("extra path accepted")
    print("PASS: exact media scope, limits, pin, preflight, transfer and rollback")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("test","preflight","publish"))
    parser.add_argument("--source",type=Path)
    parser.add_argument("--source-sha")
    parser.add_argument("--digest")
    args=parser.parse_args()
    if args.mode == "test":
        test(); return
    server=None
    try:
        deploy.require(bool(args.source and deploy.SHA_RE.fullmatch(args.source_sha or "")), "pinned main checkout required")
        files=read_media(args.source)
        digest=deploy.check_pin(files,args.digest)
        if args.mode == "publish":
            deploy.require(bool(args.digest),"publish requires preflight digest")
        server=deploy.Server.connect()
        result=deliver(files,server,args.mode,args.digest)
        print(json.dumps(dict(result,source_sha=args.source_sha,site_digest=digest),sort_keys=True))
    except Exception as exc:
        print("Stopped:", str(exc) if isinstance(exc,deploy.Stop) else type(exc).__name__)
        sys.exit(1)
    finally:
        if server is not None:
            server.close()
if __name__ == "__main__":
    main()
