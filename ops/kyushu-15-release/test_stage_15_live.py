import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import stage_15_live as stage

def fixture():
    menu=''.join(f'<div class="ks-menu-row"><svg><path/></svg><a class="ks-menu-spot" href="/spots/{s}/">'+('芥屋' if s=='keya' else s)+f'</a><a class="ks-menu-guide" href="/guide/{s}/">GUIDE</a></div>' for s in stage.OLD)
    grids=''.join('<nav class="footer-spot-grid">'+''.join(f'<a href="/{g}/{s}/">{s}</a>' for s in stage.OLD)+'</nav>' for g in ('spots','guide'))
    return '<header><details class="menu"><nav><p>九州13ポイント</p>'+menu+'</nav></details></header><main><video src="/assets/video.mp4"></video><a href="https://instagram.com/example">sns</a></main><footer>'+grids+'</footer>'

class TestStage(unittest.TestCase):
    def test_menu_preserves_content(self):
        text=fixture()
        out=stage.menu_and_footer(text)
        self.assertEqual(out.count('class="ks-menu-spot"'),15)
        self.assertEqual(out.count('class="ks-menu-guide"'),15)
        self.assertEqual(stage.one(stage.MAIN,text),stage.one(stage.MAIN,out))
        for slug in stage.ADDED:
            self.assertIn(f'/spots/{slug}/',out)
            self.assertIn(f'/guide/{slug}/',out)
    def test_active_new(self):
        out=stage.menu_and_footer(fixture(),('guide','nokita'))
        self.assertEqual(out.count('aria-current="page"'),2)
        self.assertIn('href="/guide/nokita/" aria-current="page"',out)
    def test_fail_closed_if_shape_changes(self):
        with self.assertRaises(ValueError):
            stage.menu_and_footer(fixture().replace('class="ks-menu-spot"','class="updated-menu"'))
        with self.assertRaises(ValueError):
            stage.menu_and_footer(stage.menu_and_footer(fixture()))
    def test_legacy_exact_guard(self):
        old='if (ids.length !== 13 || new Set(ids).size !== 13) {} /13地点 13地点のモデル [data-ky-model-best13]'
        new=stage.legacy_js(old)
        self.assertIn('ids.length !== 15 || new Set(ids).size !== 15',new)
        self.assertNotIn('13',new)
        with self.assertRaises(ValueError):
            stage.legacy_js(new)
    def test_script_versioning(self):
        self.assertEqual(stage.asset('<script src="../../assets/app.js?v=old"></script>','app.js',stage.APP),'<script src="/assets/ks-15-app.js"></script>')
        with self.assertRaises(ValueError):
            stage.asset('<script src="unrelated.js"></script>','app.js',stage.APP)
    def test_duplicate_anchor_refused(self):
        with self.assertRaises(ValueError):
            stage.swap('x x','x','z')

if __name__=='__main__':
    unittest.main()
