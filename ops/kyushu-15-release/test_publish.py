import unittest
from datetime import datetime
import json
import publish as p

class Fake:
    def __init__(self,before):self.data=dict(before);self.calls=[]
    def read(self,path):return self.data[path]
    def store(self,path,b):self.data[path]=b;self.calls.append(path)
    def remove_new(self,path,expected):
        assert self.data[path]==expected
        self.data[path]=None
    def cleanup_dirs(self):pass

class Tests(unittest.TestCase):
    def fixture(self):
        before={x:(None if x in p.NEW else b'before') for x in p.OLD|p.NEW}
        after={x:b'after' for x in p.TARGETS}
        return before,after
    def test_scope_and_order(self):
        self.assertEqual(len(p.TARGETS),48)
        self.assertEqual(len(p.NEW),9)
        self.assertEqual(len(p.DATA),15)
        self.assertEqual(len(p.NEW_DIRS),4)
        with self.assertRaises(RuntimeError):p.url('../outside')
        before,after=self.fixture();fake=Fake(before)
        p.transaction(fake,before,after,lambda a:self.assertEqual(a,after))
        self.assertTrue(all(fake.data[k]==v for k,v in after.items()))
        self.assertLess(fake.calls.index(p.stage.APP),fake.calls.index('spots/nokita/index.html'))
        self.assertLess(fake.calls.index('spots/nokita/index.html'),fake.calls.index('index.html'))
        self.assertLess(fake.calls.index('index.html'),fake.calls.index('sitemap.xml'))
    def test_rollback(self):
        before,after=self.fixture();fake=Fake(before)
        def fail(_):raise RuntimeError('verify failure')
        with self.assertRaises(RuntimeError):p.transaction(fake,before,after,fail)
        self.assertEqual(fake.data,before)
    def test_concurrent_change_no_writes(self):
        before,after=self.fixture();fake=Fake(before);fake.data['index.html']=b'changed'
        with self.assertRaises(RuntimeError):p.transaction(fake,before,after,lambda _:None)
        self.assertFalse(fake.calls)
    def test_forecast_gate(self):
        now=datetime(2026,12,29,12,30,tzinfo=p.JST)
        d={k:json.dumps(dict(id=k.split('/')[-1][:-5],retrieved=now.isoformat(),marine=dict(hourly=dict(wave_height=[1]*240,wave_period=[8]*240,wave_direction=[270]*240)),weather=dict(hourly=dict(wind_speed_10m=[1]*240,wind_direction_10m=[270]*240)))).encode() for k in p.DATA}
        self.assertEqual(p.check_data(d,now),now)
        d.pop('data/nokita.json')
        with self.assertRaises(RuntimeError):p.check_data(d,now)

if __name__=='__main__':unittest.main()
