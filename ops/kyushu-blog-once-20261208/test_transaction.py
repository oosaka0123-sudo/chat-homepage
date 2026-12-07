import hashlib, os, tempfile
from pathlib import Path
from unittest.mock import patch as mock
from release import BLOG, SPOT, ROOT, OLD, NEW, execute

class Fake:
    def __init__(self):
        self.dirs = {ROOT, ROOT+"/spots", ROOT+"/spots/kizakihama"}
        self.files = {ROOT+"/index.html": b"root", ROOT+"/"+SPOT:
                      b'<link rel="canonical" href="https://kyushu.rss7.net/spots/kizakihama/"><meta name="robots" content="index,follow"><section id="articles">'+OLD+b'</section>'}
        self.cwd(ROOT)
        self.changes=[]
        self.fail_blog = False
    def cwd(self, x):
        assert x in self.dirs
        self.where = x
    def pwd(self): return self.where
    def mlsd(self):
        for x in self.dirs | self.files.keys():
            if x.rsplit("/",1)[0]==self.where: yield x.rsplit("/",1)[1],{"type":"dir" if x in self.dirs else "file"}
    def retrbinary(self, cmd, sink): sink(self.files[self.where+"/"+cmd.split(" ",1)[1]])
    def storbinary(self, cmd, stream): self.files[self.where+"/"+cmd.split(" ",1)[1]]=stream.read()
    def rename(self, origin, dest):
        self.files[self.where+"/"+dest]=self.files.pop(self.where+"/"+origin)
        self.changes.append(self.where+"/"+dest)
    def delete(self, name): self.files.pop(self.where+"/"+name)
    def mkd(self, name): self.dirs.add(self.where+"/"+name)
    def rmd(self, name): self.dirs.remove(self.where+"/"+name)
    def get(self, p):
        if p=="/": return 200,b"root"
        if p=="/robots.txt": return 200,b"User-agent: *\nDisallow: /"
        if p=="/sitemap.xml": return 200,b"sitemap"
        if p=="/blog/" and self.fail_blog: return 500,b""
        key=SPOT if p=="/spots/kizakihama/" else BLOG
        return (200,self.files[ROOT+"/"+key]) if ROOT+"/"+key in self.files else (500,b"")

blog=Path(__file__).with_name("blog.html").read_bytes()
with tempfile.TemporaryDirectory() as td:
    backup=Path(td)
    f=Fake()
    original=f.files.copy()
    execute(f,f.get,blog,False,backup/"unused")
    assert f.files==original
    os.environ["EXPECTED_SPOT_SHA256"]=hashlib.sha256(original[ROOT+"/"+SPOT]).hexdigest()
    execute(f,f.get,blog,True,backup/"good")
    assert f.changes==[ROOT+"/"+BLOG,ROOT+"/"+SPOT]
    assert NEW in f.files[ROOT+"/"+SPOT] and f.files[ROOT+"/"+BLOG]==blog
    execute(f,f.get,blog,True,backup/"unused")
    assert len(f.changes)==2
    f=Fake()
    f.fail_blog=True
    try:
        with mock("release.time.sleep"):
            execute(f,f.get,blog,True,backup/"failed")
    except RuntimeError:
        assert f.files==original and ROOT+"/blog" not in f.dirs
    else:
        raise AssertionError("Expected public verification failure")
    f=Fake()
    os.environ["EXPECTED_SPOT_SHA256"]='wrong'
    try:
        execute(f,f.get,blog,True,backup/"bad-sha")
    except RuntimeError:
        assert f.files==original
    else:
        raise AssertionError("Prior SHA mismatch did not stop writes")
print("PASS: no-write preflight, exactly two files, idempotency, rollback and prior digest guard")
