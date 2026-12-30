"""Offline tests for the independent icon-only mode; no network or credentials."""
import contextlib, io, tempfile, unittest
from pathlib import Path
from favicon import ICON, INDEX, PROTECTED, candidate, execute, published_paths
from release import ORIGIN, route

DAY="2026-12-30"
ARTICLE="blog/"+DAY+"/index.html"
OLD="blog/2026-12-29/index.html"


def body(path):
    html=f'<html><head><link rel="canonical" href="{ORIGIN+route(path)}"></head><body class="os-weather-blog">'
    if path==INDEX:
        html+='<ul class="os-journal-list">'
        for day in (DAY,"2026-12-29"):
            html+=f'<li><article class="os-journal-card"><a href="{day}/">title</a></article></li>'
        html+='</ul>'
    else: html+='<section id="os-weather">Weather</section>'
    return (html+'</body></html>').encode()


class FakeStore:
    def __init__(self):
        self.files={p:body(p) for p in (INDEX,ARTICLE,OLD)}
        self.allowed=set()
        self.writes=[]
    def current(self,p):
        assert p in self.allowed
        return self.files.get(p)
    def replace(self,p,old,new):
        assert p in self.allowed and self.files[p]==old and new is not None
        self.files[p]=new;self.writes.append(p)
    def get(self,p):
        if p in PROTECTED:
            return 200,b'<svg>fixture</svg>' if p=='/os-favicon.svg' else b'protected'
        for q,b in self.files.items():
            if route(q)==p:return 200,b
        return 404,b''


def check(get,path,raw):
    assert get(path)==(200,raw)


class Tests(unittest.TestCase):
    def run_execute(self,s,expected=None,backup=None,wait=check):
        with contextlib.redirect_stdout(io.StringIO()):
            return execute(s,s.get,DAY,expected,backup,wait)
    def test_preflight_publish_idempotent(self):
        s=FakeStore();orig=s.files.copy()
        sha=self.run_execute(s);self.assertEqual(s.writes,[])
        with tempfile.TemporaryDirectory() as d:
            self.run_execute(s,sha,Path(d)/"backup")
        self.assertEqual(s.writes,[INDEX,ARTICLE,OLD])
        for p,raw in s.files.items():
            self.assertEqual(raw.replace(ICON,b'',1),orig[p]);self.assertEqual(raw.count(ICON),1)
        s.writes.clear();sha=self.run_execute(s)
        with tempfile.TemporaryDirectory() as d:
            self.run_execute(s,sha,Path(d)/"backup")
        self.assertEqual(s.writes,[])
    def test_drift_fail_closed(self):
        s=FakeStore();sha=self.run_execute(s);s.files[OLD]+=b'changed'
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError,"baseline changed"):
                self.run_execute(s,sha,Path(d)/"backup")
        self.assertEqual(s.writes,[])
    def test_rollback_on_readback(self):
        s=FakeStore();orig=s.files.copy();sha=self.run_execute(s)
        def fail(get,p,raw):
            if p==route(ARTICLE) and ICON in raw:raise ValueError("test readback mismatch")
            check(get,p,raw)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError,"test readback mismatch"):
                self.run_execute(s,sha,Path(d)/"backup",fail)
        self.assertEqual(s.files,orig)
    def test_refuse_missing_unrelated_duplicate(self):
        s=FakeStore();del s.files[OLD]
        with self.assertRaises(ValueError):self.run_execute(s)
        self.assertEqual(s.writes,[])
        raw=body(ARTICLE)
        for b in (raw.replace(b'</head>',ICON+ICON+b'</head>'),
                  raw.replace(b'</head>',b'<link rel="icon" href="/other.svg"></head>'),
                  raw.replace(b'id="os-weather"',b'id="other"')):
            with self.assertRaises(ValueError):candidate(b,ARTICLE)
        with self.assertRaises(ValueError):
            published_paths(body(INDEX).replace(b'2026-12-29',DAY.encode()),DAY)


if __name__=="__main__":
    unittest.main()
