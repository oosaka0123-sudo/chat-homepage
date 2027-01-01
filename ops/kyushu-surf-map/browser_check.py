"""公開前の本番ページに変更を重ねて、実データで動作を見る（本番には書き込まない）。"""
import sys
from playwright.sync_api import sync_playwright
import publish as pub

MODE = sys.argv[1]  # preview=変更を重ねる / live=公開後の本番そのもの
before = pub.snapshot(pub.ALLOWED) if MODE == "preview" else {}
after = pub.desired("publish", before) if MODE == "preview" else {}
CHECK = """()=>{const R=e=>e.getBoundingClientRect(),hit=(a,b)=>a.left<b.right-.5&&b.left<a.right-.5&&a.top<b.bottom-.5&&b.top<a.bottom-.5;
const t=[...document.querySelectorAll('.smap svg text:not(.smap-bang)')];let overlap=0;for(let i=0;i<t.length;i++)for(let j=i+1;j<t.length;j++)overlap+=hit(R(t[i]),R(t[j]));
return {overlap,overflow:document.documentElement.scrollWidth-innerWidth,h:Math.round(R(document.querySelector('.smap')).height),
values:[...document.querySelectorAll('.smap-p')].map(e=>e.dataset.name+e.querySelector('.smap-v').textContent).join(' '),
rank:document.querySelector('[data-ky-status]')?.textContent.slice(0,90),bg:getComputedStyle(document.querySelector('.smap h2')).color}}"""


def is_url(target):
    return lambda url: url.split("?")[0].split("#")[0] == target


def serve(body, kind):
    return lambda route: route.fulfill(body=body, content_type=kind + "; charset=utf-8")


failed = False
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome")
    for width in (320, 390, 1100):
        page = browser.new_context(viewport={"width": width, "height": 800}, has_touch=True).new_page()
        errors, data = [], []
        page.on("pageerror", lambda e: errors.append(str(e)[:160]))
        page.on("request", lambda r: data.append(r.url) if "/data/" in r.url else None)
        for path, body in after.items():
            if path in (pub.HOME, pub.RANK, *pub.NEW):
                kind = "text/html" if path == pub.HOME else "text/css" if path == pub.CSS else "text/javascript"
                target = pub.BASE + ("" if path == pub.HOME else path)
                page.route(is_url(target), serve(body, kind))
        page.goto(pub.BASE)
        page.locator("#ranking").scroll_into_view_if_needed()
        page.wait_for_timeout(5000)
        ok = 0
        pins = page.locator(".smap-p")
        for i in range(pins.count()):
            spot = pins.nth(i).locator(".smap-hit")
            spot.scroll_into_view_if_needed()
            page.evaluate("n=>{const r=document.querySelectorAll('.smap-hit')[n].getBoundingClientRect();scrollBy(0,r.top-300)}", i)
            box = spot.bounding_box()
            page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            ok += page.inner_text("[data-smap=name]") == pins.nth(i).get_attribute("data-name")
        info = page.evaluate(CHECK)
        print(width, "taps", ok, "json", len(data), "errors", errors, page.inner_text("[data-smap=status]"), info)
        # マガジンの記事カードに地図の余白が付いていないこと
        padding = page.evaluate("[...document.querySelectorAll('.ksm-card')].map(e=>getComputedStyle(e).paddingTop)")
        note = page.evaluate("getComputedStyle(document.querySelector('.smap-note')).borderTopWidth")
        print("  magazine padding", padding, "note border", note)
        failed |= any(p != "0px" for p in padding) or note != "0px"
        failed |= ok != 13 or len(data) != 13 or bool(errors) or info["overlap"] > 0 or info["overflow"] > 0
    browser.close()
raise SystemExit(failed)
