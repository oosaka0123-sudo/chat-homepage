import unittest
from publish import PAGES,SPOTS,INSERT,patch,base,ASSETS

class PatchTest(unittest.TestCase):
    def html(self,path):
        css,js=PAGES[path]
        rows=''.join('<div class="ks-menu-row"><svg class="ks-menu-wave"></svg><a class="ks-menu-spot" href="/spots/'+s+'/">spot</a><a class="ks-menu-guide" href="/guide/'+s+'/">GUIDE</a></div>' for s in sorted(SPOTS))
        return (f'<html><head><link rel="stylesheet" href="/assets/{css}"><script type="module" src="/assets/{js}"></script></head><body><nav aria-label="サイトメニュー">{rows}</nav><main><video src="clip.mp4"></video></main></body></html>').encode()
    def test_scoped_exact_reversible_and_idempotent(self):
        for p in PAGES:
            old=self.html(p);new=patch(p,old)
            self.assertEqual(new.replace(INSERT,b'',1),old)
            self.assertEqual(patch(p,new),new)
        self.assertEqual(base.TARGETS,set(PAGES)|ASSETS)
        self.assertEqual(base.ROOT,'/kyushu')
        self.assertEqual(len(base.TARGETS),8)
        self.assertFalse(base.DATA)
    def test_fail_closed(self):
        p=next(iter(PAGES));old=self.html(p)
        for bad in [old.replace(b'ks-menu-wave',b''),old.replace(b'ky-home-overlay.css',b'other.css'),old.replace(b'</head>',b''),old.replace(b'/spots/nokita/',b'/spots/keya/')]:
            with self.assertRaises(RuntimeError):patch(p,bad)
        with self.assertRaises(RuntimeError):patch('kanto/index.html',old)

if __name__=='__main__':unittest.main()
