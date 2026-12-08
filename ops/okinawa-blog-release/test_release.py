import io, tempfile, unittest, zipfile
from pathlib import Path
import release as r

DAY="2026-12-09"
ARTICLE, INDEX, MAP = r.paths(DAY)
OLD=b'<link rel="canonical" href="https://okinawa.rss7.net/blog/"><ul class="os-journal-list"><li><article class="os-journal-card"><a href="2026-12-06/">old</a></article></li></ul>'
CARD=b'<li><article class="os-journal-card"><a href="2026-12-09/">new</a></article></li>'
NEW={ARTICLE:b'<link rel="canonical" href="https://okinawa.rss7.net/blog/2026-12-09/"><style>#0a1b27</style><article><section id="os-weather"></section>'+r.PORTRAIT,
     INDEX:OLD.replace(b'<li>',CARD+b'<li>',1),
     MAP:b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+b''.join(b'<url><loc>https://okinawa.rss7.net'+p+b'</loc></url>' for p in (b'/blog/',b'/blog/2026-12-09/',b'/blog/2026-12-06/'))+b'</urlset>'}
BASE={ARTICLE:None, INDEX:OLD, MAP:None}
class Memory:
    def __init__(self,fail=None):
        self.data=BASE.copy(); self.fail=fail
    def current(self,p):return self.data[p]
    def replace(self,p,old,new):
        assert self.data[p]==old
        self.data[p]=new
        if self.fail==p:
            self.fail=None
            raise ValueError("simulated failure after rename")
    def get(self,p):
        if p in r.PROTECTED:return 200,b'unchanged'
        value=self.data[next(n for n in BASE if r.route(n)==p)]
        return (404,b'') if value is None else (200,value)
def wait(get,p,data):
    assert get(p)==((404,b'') if data is None else (200,data))
class Test(unittest.TestCase):
    def test_exact_scope(self):
        for extra in [None,'../outside','blog/index.html']:
            b=io.BytesIO()
            with zipfile.ZipFile(b,'w') as z:
                for p,v in NEW.items():z.writestr(p,v)
                if extra:z.writestr(extra,b'x')
            if extra:
                with self.assertRaises(ValueError):r.read_bundle(b.getvalue(),DAY)
            else:self.assertEqual(r.read_bundle(b.getvalue(),DAY),NEW)
    def test_preflight_and_success(self):
        m=Memory()
        r.execute(m,m.get,NEW,DAY,wait=wait)
        self.assertEqual(m.data,BASE)
        with tempfile.TemporaryDirectory() as p:
            backup=Path(p)/"backup"
            r.execute(m,m.get,NEW,DAY,backup,r.bind(BASE,r.paths(DAY)),wait)
            self.assertEqual(m.data,NEW)
            self.assertEqual((backup/"1.before").read_bytes(),OLD)
    def test_rollback(self):
        for failure in BASE:
            m=Memory(failure)
            with tempfile.TemporaryDirectory() as p:
                with self.assertRaises(ValueError):
                    r.execute(m,m.get,NEW,DAY,Path(p)/"backup",r.bind(BASE,r.paths(DAY)),wait)
            self.assertEqual(m.data,BASE)
    def test_blocks_changed_index_unapproved_media_and_baseline(self):
        for p,data in [(INDEX,NEW[INDEX]+b'x'),(ARTICLE,NEW[ARTICLE]+b'<img src="other">')]:
            with self.assertRaises(ValueError):r.validate(NEW|{p:data},BASE,DAY)
        m=Memory()
        with tempfile.TemporaryDirectory() as p:
            with self.assertRaises(ValueError):r.execute(m,m.get,NEW,DAY,Path(p)/"backup","wrong",wait)
        self.assertEqual(m.data,BASE)
if __name__=="__main__":unittest.main()
