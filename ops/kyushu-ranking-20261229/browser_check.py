"""Production-derived HTML and assets; controlled forecast fixture, no paid API/media."""
import datetime as dt
import json
import mimetypes
import re
import shutil
from urllib.parse import urlsplit
from urllib.request import Request,urlopen
from playwright.sync_api import sync_playwright,expect
from publish import SPOTS,CAUTION,check
WIDTHS=(320,360,375,390,430,768,1440)
def fixture(id,stamp,now):
    dates=[(now.date()+dt.timedelta(days=i)).isoformat() for i in range(10)]
    time=[d+f'T{h:02}:00' for d in dates for h in range(24)]
    fill=lambda v:[v]*240
    return dict(id=id,retrieved=stamp.isoformat(),marine=dict(latitude=33,longitude=130,daily=dict(time=dates),hourly=dict(time=time,wave_height=fill(1.1),wave_period=fill(8),wave_direction=fill(315))),weather=dict(daily=dict(time=dates),hourly=dict(time=time,wind_speed_10m=fill(4),wind_direction_10m=fill(135),weather_code=fill(0),temperature_2m=fill(10),precipitation=fill(0),precipitation_probability=fill(0))),reference_tide=None,daytime_daily=[dict(date=d,wave_min=1.1,wave_max=1.1,wind_mean=4,wind_dir=135,weather_code=0) for d in dates])
def verify(staged=None):
    cache={}
    def response(url):
        if url in cache:return cache[url]
        u=urlsplit(url);path=u.path.lstrip('/')+('index.html' if u.path.endswith('/') else '')
        if staged is not None and path in staged:
            mime=mimetypes.guess_type(path)[0] or 'application/octet-stream'
            if path.endswith('.js'):mime='application/javascript'
            value=200,mime,staged[path]
        else:
            with urlopen(Request(url,headers={'Cache-Control':'no-cache','Accept-Encoding':'identity','User-Agent':'KyushuRankBrowserCheck/1.0'}),timeout=25) as r:
                value=r.status,r.headers.get('Content-Type','application/octet-stream'),r.read()
        cache[url]=value
        return value
    chrome=shutil.which('google-chrome') or shutil.which('chromium')
    check(chrome,'Chrome unavailable')
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=chrome,headless=True,args=['--no-sandbox'])
        ctx=browser.new_context(viewport={'width':390,'height':840},service_workers='block',reduced_motion='reduce')
        mode='fresh';calls=[]
        now=dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))-dt.timedelta(seconds=5)
        def route(r):
            u=urlsplit(r.request.url)
            if u.netloc!='kyushu.rss7.net' or r.request.resource_type in ('media','image','font'):
                r.abort();return
            m=re.fullmatch(r'/data/([a-z]+)\.json',u.path)
            if m and m.group(1) in SPOTS:
                id=m.group(1);calls.append(id)
                if mode=='missing' and id=='tsurikawa':r.fulfill(status=404,body='missing');return
                stamp=now-dt.timedelta(minutes=70 if mode=='stale' else 2 if mode=='mixed' and id=='tsurikawa' else 0)
                r.fulfill(status=200,content_type='application/json',body=json.dumps(fixture(id,stamp,now)));return
            if r.request.resource_type not in ('document','stylesheet','script'):
                r.abort();return
            try:
                status,mime,body=response(r.request.url);r.fulfill(status=status,content_type=mime,body=body)
            except Exception:r.abort()
        ctx.route('**/*',route)
        page=ctx.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        def visit(width):
            calls.clear();errors.clear()
            page.set_viewport_size({'width':width,'height':840})
            page.goto('https://kyushu.rss7.net/',wait_until='domcontentloaded',timeout=60000)
            page.locator('#ranking').scroll_into_view_if_needed()
            page.wait_for_function('document.querySelectorAll("[data-rank-metrics]").length===15')
            assert page.locator('[data-rank-primary] [data-rank-spot]').count()==13
            assert set(page.locator('[data-rank-cautions] [data-rank-spot]').evaluate_all('(xs)=>xs.map(x=>x.dataset.rankSpot)'))==CAUTION
            assert page.locator('#model-strength details').get_attribute('open') is None
            assert not page.locator('[data-ky-model-best15]').is_visible()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            assert page.locator('#ranking [data-rank-spot] a').count()==15
        def open_reference():
            page.locator('#model-strength summary').click()
            expect(page.locator('[data-ky-model-best15]')).to_be_visible()
        for width in WIDTHS:
            visit(width)
            expect(page.locator('[data-day-text]')).to_contain_text('モデル参考順位',timeout=15000)
            assert page.locator('[data-rank-primary] [data-rank-result]').count()==13
            assert all(re.match(r'\d+位',x) for x in page.locator('[data-rank-primary] [data-rank-result]').all_text_contents())
            assert all('要確認' in x and '位' not in x for x in page.locator('[data-rank-cautions] [data-rank-result]').all_text_contents())
            assert len(set(calls))==15 and len(calls)==15,(width,calls)
            page.locator('#ranking button[data-day="1"]').click()
            expect(page.locator('[data-day-text]')).to_contain_text('明日')
            open_reference()
            expect(page.locator('[data-ky-status]')).to_contain_text('15地点の沖合モデル参考順位',timeout=15000)
            assert page.locator('[data-ky-metrics]').count()==15
            # identical modeled offshore wave power is exactly tied
            assert set(page.locator('.ky-rank-number').all_text_contents())=={'1位'}
            assert len(calls)==15,(width,calls)
            page.locator('#model-strength button[data-day="1"]').click()
            expect(page.locator('[data-ky-status]')).to_contain_text((now.date()+dt.timedelta(days=1)).strftime('%m/%d'))
            assert not errors,(width,errors)
            print(f'PASS {width}px: 13 ranked + 2 caution, fold, 15 shared requests, both day tabs',flush=True)
        for mode in ('stale','mixed','missing'):
            visit(390)
            expect(page.locator('[data-day-text]')).to_contain_text('順位保留',timeout=15000)
            # Wait for fetch to finish rather than accepting the initial empty state.
            page.wait_for_function('document.querySelector("[data-day-text]").textContent.includes("'+('14/15' if mode=='missing' else '15/15')+'")')
            assert all(x=='順位保留' for x in page.locator('[data-rank-primary] [data-rank-result]').all_text_contents())
            open_reference()
            expect(page.locator('[data-ky-status]')).to_contain_text('参考順位は保留',timeout=15000)
            assert page.locator('[data-ky-metrics]').count()==0
            assert not errors,(mode,errors)
            print('PASS held data:',mode,flush=True)
        browser.close()
