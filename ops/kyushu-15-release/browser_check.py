"""Read-only real Chromium browser tests of staged production pages or live site."""
import datetime as dt
import json
import mimetypes
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
import stage_15_live as stage

BASE='https://kyushu.rss7.net'
SPOTS=(*stage.OLD,*stage.ADDED)
JST=dt.timezone(dt.timedelta(hours=9))
FIXTURE_NOW=dt.datetime.now(JST)

def fixture(id):
    now=FIXTURE_NOW;dates=[(now.date()+dt.timedelta(days=i)).isoformat() for i in range(10)]
    time=[d+f'T{h:02}:00' for d in dates for h in range(24)]
    fill=lambda v:[v]*240
    return dict(id=id,retrieved=now.isoformat(),marine=dict(latitude=33,longitude=130,daily=dict(time=dates),hourly=dict(time=time,wave_height=fill(1.1),wave_period=fill(8),wave_direction=fill(315))),weather=dict(daily=dict(time=dates),hourly=dict(time=time,wind_speed_10m=fill(4),wind_direction_10m=fill(135),weather_code=fill(0),temperature_2m=fill(10),precipitation=fill(0),precipitation_probability=fill(0))),reference_tide=None,daytime_daily=[dict(date=d,wave_min=1.1,wave_max=1.1,wind_mean=4,wind_dir=135,weather_code=0) for d in dates])

def run(root=None):
    preview=root is not None
    chrome=shutil.which('google-chrome') or shutil.which('chromium')
    assert chrome,'Chrome unavailable'
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=chrome,headless=True,args=['--no-sandbox'])
        ctx=browser.new_context(viewport={'width':390,'height':840},service_workers='block',reduced_motion='reduce')
        page=ctx.new_page();errors=[];calls=[]
        page.on('pageerror',lambda err:errors.append(str(err)))
        def route(r):
            u=urlsplit(r.request.url)
            if u.netloc!='kyushu.rss7.net' or r.request.resource_type=='media':
                r.abort();return
            path=u.path
            m=re.fullmatch(r'/data/([a-z]+)\.json',path)
            if m:
                calls.append(m.group(1))
                if preview:
                    r.fulfill(status=200,content_type='application/json',body=json.dumps(fixture(m.group(1))));return
            if preview:
                f=root/(path.lstrip('/')+('index.html' if path.endswith('/') else ''))
                if f.is_file():
                    mime=mimetypes.guess_type(f.name)[0] or 'application/octet-stream'
                    if f.suffix=='.js':mime='application/javascript'
                    r.fulfill(status=200,content_type=mime+('; charset=utf-8' if f.suffix in ('.html','.js','.css','.json') else ''),body=f.read_bytes());return
            r.continue_()
        ctx.route('**/*',route)
        def visit(path):
            resp=page.goto(BASE+path+'?ks15browser=1',wait_until='domcontentloaded',timeout=45000)
            assert resp.status==200,path
        def width(w):page.set_viewport_size({'width':w,'height':840})
        def wait(expression):page.wait_for_function(expression,timeout=30000)
        for w in ((320,360,375,390,430,768,1280) if preview else (390,)):
            width(w);calls.clear();visit('/')
            map_=page.locator('#surf-map')
            map_.scroll_into_view_if_needed(timeout=30000)
            wait('document.querySelector("[data-day-text]")?.textContent.includes("モデル参考順位")')
            assert map_.locator('[data-spot]').count()==15
            assert page.locator('[data-rank-spot]').count()==15
            assert page.locator('[data-ky-spot]').count()==15
            # Scoped map styles must not inherit magazine .ksm-card layout.
            assert map_.locator('.smap-card').evaluate('(e)=>getComputedStyle(e).display')!='flex'
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            overlaps=map_.locator('.smap-p').evaluate_all('a=>a.flatMap((p,i)=>{const x=p.querySelector(".smap-hit").getBBox();return a.slice(i+1).filter(q=>{const y=q.querySelector(".smap-hit").getBBox();return x.x<y.x+y.width&&x.x+x.width>y.x&&x.y<y.y+y.height&&x.y+x.height>y.y}).map(q=>p.dataset.spot+"/"+q.dataset.spot)})')
            assert not overlaps,overlaps
            for slug in stage.ADDED:
                map_.locator(f'[data-spot="{slug}"]').dispatch_event('click')
                assert map_.locator('[data-smap=forecast]').get_attribute('href').endswith('/spots/'+slug+'/'),slug
            page.locator('[data-ky-model-best15]').scroll_into_view_if_needed()
            wait('document.querySelector("[data-ky-status]")?.textContent.includes("15地点のモデル参考順位")')
            if preview:assert len(calls)==15 and set(calls)==set(SPOTS),calls
            print('PASS home',w,'both 15-point ranks, map and CSS isolation',flush=True)
        width(390)
        for slug in (SPOTS if preview else ('kizakihama','keya','nokita','tsurikawa')):
            visit('/spots/'+slug+'/')
            wait('!!document.querySelector("[data-wave-chart] svg")')
            assert page.locator('[data-field=wave_direction]').count()==17,slug
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),slug
            for d in range(3):
                page.locator(f'[data-tabs=forecast] [data-day="{d}"]').click()
                if preview:assert page.locator('[data-field=wave_direction][data-hour="9"]').text_content()=='北西',slug
            assert page.locator('.ks-menu-spot').count()==15,slug
            visit('/guide/'+slug+'/')
            assert page.locator('.ks-menu-spot').count()==15 and page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),slug
            print('PASS spot and guide',slug,flush=True)
        visit('/blog/')
        assert page.locator('#spot-picker option').count()==15
        print('PASS forecast blog 15 options',flush=True)
        assert not errors,errors
        browser.close()

if __name__=='__main__':
    run(Path(sys.argv[2]) if sys.argv[1]=='preview' else None)
