"""Click the REAL cloned dialog on production-derived pages; no paid APIs/media."""
import importlib.util
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit
from urllib.request import Request,urlopen
from playwright.sync_api import sync_playwright, expect
from publish import PAGES,SPOTS,PREVIOUS,check,base

spec=importlib.util.spec_from_file_location('ks_menu_fixture',PREVIOUS/'browser_check.py')
fixtures=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixtures)
WIDTHS=(320,360,375,390,430,768,1440)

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
            with urlopen(Request(url,headers={'Cache-Control':'no-cache','Accept-Encoding':'identity','User-Agent':'KyushuMenuBrowserCheck/1.0'}),timeout=25) as r:
                value=r.status,r.headers.get('Content-Type','application/octet-stream'),r.read()
        cache[url]=value
        return value
    chrome=shutil.which('google-chrome') or shutil.which('chromium')
    check(chrome,'Chrome unavailable')
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=chrome,headless=True,args=['--no-sandbox'])
        ctx=browser.new_context(viewport={'width':390,'height':840},service_workers='block',reduced_motion='reduce')
        def route(r):
            u=urlsplit(r.request.url)
            if u.netloc!='kyushu.rss7.net' or r.request.resource_type in ('media','image','font'):
                r.abort();return
            m=re.fullmatch(r'/data/([a-z]+)\.json',u.path)
            if m and m.group(1) in SPOTS:
                r.fulfill(status=200,content_type='application/json',body=json.dumps(fixtures.fixture(m.group(1))));return
            # Ignore all nonessential document subframes and network requests.
            if r.request.resource_type not in ('document','stylesheet','script'):
                r.abort();return
            try:
                status,mime,body=response(r.request.url)
                r.fulfill(status=status,content_type=mime,body=body)
            except Exception:
                r.abort()
        ctx.route('**/*',route)
        page=ctx.new_page()
        errors=[]
        page.on('pageerror',lambda err:errors.append(str(err)))
        for path in PAGES:
            url='https://kyushu.rss7.net/'+path.removesuffix('index.html')
            for width in WIDTHS:
                page.set_viewport_size({'width':width,'height':840})
                errors.clear()
                page.goto(url,wait_until='domcontentloaded',timeout=60000)
                toggle=page.locator('.ky-overlay-btn')
                toggle.wait_for(state='visible',timeout=15000)
                toggle.click()
                dialog=page.locator('.ky-overlay-dialog[open]')
                dialog.wait_for(state='visible')
                nav=dialog.locator('.ky-overlay-links')
                assert nav.locator('.ks-menu-row').count()==15,(path,width,'row count')
                assert nav.locator('.ks-menu-spot').count()==nav.locator('.ks-menu-guide').count()==15
                assert set(nav.locator('.ks-menu-spot').evaluate_all("(xs)=>xs.map(e=>e.getAttribute('href').split('/')[2])"))==SPOTS
                assert set(nav.locator('.ks-menu-guide').evaluate_all("(xs)=>xs.map(e=>e.getAttribute('href').split('/')[2])"))==SPOTS
                assert nav.locator('.ks-menu-top a').count()==4,(path,width,'top links')
                metrics=nav.evaluate("""nav => {
                  const box=e=>e.getBoundingClientRect();
                  const rows=[...nav.querySelectorAll('.ks-menu-row')].map(r=>{
                    const icon=box(r.querySelector('.ks-menu-wave')),spot=box(r.querySelector('.ks-menu-spot')),guide=box(r.querySelector('.ks-menu-guide')),row=box(r);
                    return {iw:icon.width,ih:icon.height,rh:row.height,sw:spot.width,sh:spot.height,gw:guide.width,gh:guide.height,si:spot.left>=icon.right-1,gi:guide.left>=spot.right-1,inbounds:row.left>=-1&&row.right<=innerWidth+1};
                  });
                  const d=nav.closest('dialog');
                  return {rows,dh:box(d).height,wh:innerHeight,scroll:d.scrollHeight>d.clientHeight,overflow:document.documentElement.scrollWidth>innerWidth+1,locked:getComputedStyle(document.documentElement).overflow,cols:getComputedStyle(nav).gridTemplateColumns};
                }""")
                assert all(17<=r['iw']<=19 and 17<=r['ih']<=19 and 52<=r['rh']<=94 and r['sw']>=70 and r['sh']>=44 and r['gw']>=62 and r['gh']>=44 and r['si'] and r['gi'] and r['inbounds'] for r in metrics['rows']),(path,width,metrics)
                assert abs(metrics['dh']-metrics['wh'])<=2 and metrics['locked']=='hidden' and not metrics['overflow'],(path,width,metrics)
                if width<760:assert metrics['scroll'],(path,width,'must scroll all points')
                assert toggle.get_attribute('aria-expanded')=='true'
                close=dialog.locator('.ky-overlay-close')
                last=nav.locator('a[href]').last
                close.focus();page.keyboard.press('Shift+Tab')
                assert last.evaluate('e=>e===document.activeElement'),(path,width,'reverse focus trap')
                page.keyboard.press('Tab')
                assert close.evaluate('e=>e===document.activeElement'),(path,width,'forward focus trap')
                page.keyboard.press('Escape')
                dialog.wait_for(state='hidden')
                expect(toggle).to_be_focused(timeout=3000)
                expect(toggle).to_have_attribute('aria-expanded','false',timeout=3000)
                toggle.click()
                close.click()
                dialog.wait_for(state='hidden')
                expect(toggle).to_be_focused(timeout=3000)
                expect(toggle).to_have_attribute('aria-expanded','false',timeout=3000)
                # Same-document map link must close the full-screen dialog.
                if path=='index.html':
                    toggle.click()
                    nav.locator('a[href="/#surf-map"]').click()
                    dialog.wait_for(state='hidden')
                    expect(page).to_have_url(re.compile(r"#surf-map$"),timeout=3000)
                    expect(toggle).to_have_attribute("aria-expanded","false",timeout=3000)
                assert not errors,(path,width,errors)
                print(f'PASS {path} {width}px: 15 rows, 18px icons, full-screen modal, keyboard and close',flush=True)
        browser.close()
