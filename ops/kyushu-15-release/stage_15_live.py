"""Offline-only 15-spot release rehearsal. Never contacts or writes production.

Input: exact current Kyushu public snapshot, separately generated SEO-ready
site, separately generated forecast blog. Output: allowlisted changed files,
SHA-256 manifest for a subsequent approved release, no credentials required.
Refuse ambiguous anchors rather than overwrite newer production changes.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import xml.etree.ElementTree as ET

ADDED = {"nokita": "野北", "tsurikawa": "釣川河口"}
OLD = ("kizakihama", "okuragahama", "keya", "aoshima", "eguchihama",
       "koigaura", "kanegahama", "hitotsuba", "hatsu", "ikuragahama",
       "mitoma", "tategami", "umegahama")
PAGES = {"index.html", "guide/index.html", "app/index.html", "about/index.html",
         "privacy/index.html", "contact/index.html", "contact/thanks/index.html", "blog/index.html",
         "surf-magazine/index.html", "local-blog/index.html"} | {
             f"{d}/{s}/index.html" for d in ("spots", "guide") for s in OLD}
MENU = r'<details class="menu">.*?</details>'
FOOTERS = r'<nav class="footer-spot-grid"[^>]*>.*?</nav>'
HEADER = r'<header class="site-header">.*?</header>'
FOOTER = r'<footer class="site-footer">.*?</footer>'
MAIN = r'<main[^>]*>.*?</main>'
DAY_DIRECTIONS = r'<div class="cell label"><span>波向</span></div>(?:<div class="cell value" data-field="wave_direction" data-hour="\d+">—</div>){17}'
PERIOD = r'(?:<div class="cell value" data-field="wave_period" data-hour="\d+">—</div>){17}'
APP = 'assets/ks-15-app.js'
MAP = 'assets/ks-15-surf-map.js'
MAP_CSS = 'assets/ks-15-surf-map.css'
APP_MANIFEST = 'kyushu-app-manifest.json'
MODEL = 'assets/ky-model-best15-v1.js'
MODEL_CSS = 'assets/ky-model-best15-v1.css'

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def one(pattern, text):
    matches = list(re.finditer(pattern, text, re.S))
    require(len(matches) == 1, f"Expected one anchor, got {len(matches)}: {pattern}")
    return matches[0].group()

def swap(text, old, new):
    require(text.count(old) == 1, "Ambiguous replacement: " + old[:100])
    return text.replace(old, new, 1)

def section(text, id_):
    return one(r'<section\b[^>]*\bid="' + re.escape(id_) + r'"[^>]*>.*?</section>', text)

def menu_and_footer(text, active=None):
    menu = one(MENU, text)
    require(menu.count('class="ks-menu-spot"') == 13 and menu.count('class="ks-menu-guide"') == 13, "Old menu does not contain 13 spots")
    row = one(r'<div class="ks-menu-row(?: is-active)?">(?:(?!</div>).)*href="/spots/keya/"(?:(?!</div>).)*</div>', menu)
    extras = ''
    for slug, name in ADDED.items():
        r = row.replace(' is-active', '').replace(' aria-current="page"', '').replace('keya', slug).replace('芥屋', name)
        if active and active[1] == slug:
            r = r.replace('class="ks-menu-row"', 'class="ks-menu-row is-active"').replace(f'href="/{active[0]}/{slug}/"', f'href="/{active[0]}/{slug}/" aria-current="page"')
        extras += r
    if active:
        menu = menu.replace(' is-active', '').replace(' aria-current="page"', '')
        original = one(MENU, text)
    else:
        original = menu
    text = swap(text, original, swap(menu, '</nav>', extras + '</nav>'))
    grids = list(re.finditer(FOOTERS, text, re.S))
    require(len(grids) == 2, 'Expected both old footer link grids')
    for i, m in enumerate(grids):
        grid = m.group()
        require(grid.count('<a ') == 13, 'Unexpected footer size')
        group = ('spots', 'guide')[i]
        r = grid.replace(' aria-current="page"', '') if active else grid
        links = ''.join(f'<a href="/{group}/{s}/"'+ (' aria-current="page"' if active==(group,s) else '') + f'>{n}</a>' for s,n in ADDED.items())
        text = swap(text, grid, swap(r, '</nav>', links + '</nav>'))
    return re.sub(r'13(?=地点|ポイント|スポット|サーフポイント)', '15', text)

def asset(text, name, target, required=True):
    pattern = r'(src=")(?:\.\./|\./|/)*assets/'+ re.escape(name) + r'(?:\?[^"]*)?"'
    result,n = re.subn(pattern, lambda m: m.group(1)+'/'+target+'"', text)
    require(n == 1 or (not required and n == 0), f'Unexpected script reference: {name} ({n})')
    return result

def top_page(text, generated):
    oldmap = section(text, 'surf-map')
    newmap = section(generated, 'surf-map')
    require(newmap.count('data-spot=') == 15 and oldmap.count('data-spot=') == 13, 'Map point count')
    text = swap(text, oldmap, newmap)
    existing = section(text, 'ranking')
    require(existing.count('data-ky-spot=') == 13, 'Legacy ranking not 13')
    row = one(r'<li class="spot-card" data-ky-spot="keya".*?</li>', existing)
    extra = ''.join(row.replace('keya',s).replace('芥屋',n) for s,n in ADDED.items())
    legacy = swap(existing, '</ul>', extra+'</ul>').replace('id="ranking"', 'id="model-strength"').replace('今日・明日の参考BEST13', '沖合モデルの波の強さ順（参考15地点）').replace('data-ky-model-best13','data-ky-model-best15')
    new = section(generated,'ranking')
    require(new.count('data-rank-spot=')==15,'KS model reading count')
    text = swap(text, existing, new+legacy)
    text = asset(text,'app.js', APP)
    text = asset(text,'ks-surf-map.js',MAP)
    map_style = one(r'<link rel="stylesheet" href="\./assets/ks-surf-map\.css(?:\?[^"]*)?">',text)
    text=swap(text,map_style,'<link rel="stylesheet" href="/'+MAP_CSS+'">')
    text = asset(text,'ky-model-best13-v1.js',MODEL)
    text = swap(text, './assets/ky-model-best13-v1.css', '/'+MODEL_CSS)
    # Load the shared cache before either ranking can read it.
    tag = one(r'<script type="module" src="/'+re.escape(MODEL)+r'"></script>',text)
    map_tag = one(r'<script type="module" src="/'+re.escape(MAP)+r'"></script>',text)
    text = swap(text, tag, '')
    text = swap(text, map_tag, map_tag+tag)
    return text

def new_page(live_keya, candidate, group, slug):
    # Head comes from the self-canonical candidate. Preserve production's
    # shared navigation, socials, share UI and related article containers.
    result = swap(candidate,one(HEADER,candidate),one(HEADER,live_keya))
    result = swap(result,one(FOOTER,result),one(FOOTER,live_keya))
    between = one(r'</main>(.*?)<footer class="site-footer">', live_keya)
    extras = between[len('</main>'):-len('<footer class="site-footer">')]
    area={'nokita':'keya','tsurikawa':'hatsu'}[slug]
    extras=extras.replace('data-spot="keya" data-area="keya"',f'data-spot="{slug}" data-area="{slug}"').replace('data-klb-cards data-area="keya"',f'data-klb-cards data-area="{area}"')
    result = swap(result,'</main>','</main>'+extras)
    for tag in re.findall(r'<(?:link|script)\b[^>]*(?:ks-share|ks-header-share)[^>]*>(?:</script>)?', live_keya):
        if tag not in result:
            result=swap(result,'</head>',tag+'</head>')
    return menu_and_footer(result,(group,slug))

def guide_index(text, generated):
    old = section(text,'fukuoka')
    new = section(generated,'fukuoka')
    cards = re.findall(r'<li class="spot-card ks-guide-card">.*?</li>',new,re.S)
    add = [c for c in cards if any(f'href="./{s}/"' in c or f'href="../{s}/"' in c or f'href="/guide/{s}/"' in c or f'href="{s}/"' in c for s in ADDED)]
    require(len(add)==2,'New Fukuoka guide cards not found')
    updated=swap(old,'</ul>',''.join(add)+'</ul>').replace('糸島・福岡市東区・岡垣 · 3地点','糸島・福岡市東区・岡垣・宗像 · 5地点')
    require('5地点' in updated,'Fukuoka count')
    return swap(text,old,updated)

def legacy_js(text):
    require(text.count('ids.length !== 13 || new Set(ids).size !== 13')==1,'Legacy script changed')
    return text.replace('ids.length !== 13 || new Set(ids).size !== 13','ids.length !== 15 || new Set(ids).size !== 15').replace('/13地点','/15地点').replace('13地点のモデル','15地点のモデル').replace('data-ky-model-best13','data-ky-model-best15')

def stage(live, candidate, blog, out):
    require(not out.exists(), 'Output directory must be new')
    before,after = {},{}
    def read(p):
        before[p]=(live/p).read_bytes()
        return before[p].decode()
    for p in sorted(PAGES):
        raw=read(p)
        t=menu_and_footer(raw)
        if p=='index.html':
            t=top_page(t,(candidate/p).read_text())
        elif p=='guide/index.html':
            t=guide_index(t,(candidate/p).read_text())
        elif p=='blog/index.html':
            new=blog.read_text()
            for pattern in (r'<select id="spot-picker">.*?</select>',r'<script>.*?</script>'):
                t=swap(t,one(pattern,t),one(pattern,new))
        elif p.startswith('spots/'):
            gen=(candidate/'spots/keya/index.html').read_text()
            row=one(DAY_DIRECTIONS,gen)
            t=swap(t,one(PERIOD,t),one(PERIOD,t)+row)
            t=asset(t,'app.js',APP)
        after[p]=t.encode()
    for s in ADDED:
        for g in ('spots','guide'):
            p=f'{g}/{s}/index.html'
            require(not (live/p).exists(),'New target already exists: '+p)
            t=new_page(before[f'{g}/keya/index.html'].decode(),(candidate/p).read_text(),g,s)
            t=asset(t,'app.js',APP)
            require(f'href="https://kyushu.rss7.net/{g}/{s}/"' in t,'Canonical mismatch')
            after[p]=t.encode()
    for p,src in ((APP,'assets/app.js'),(MAP,'assets/ks-surf-map.js'),(MAP_CSS,'assets/ks-surf-map.css')):
        require(not (live/p).exists(),'Versioned asset destination exists')
        after[p]=(candidate/src).read_bytes()
    after[MODEL]=legacy_js(read('assets/ky-model-best13-v1.js')).encode()
    css=read('assets/ky-model-best13-v1.css')
    require('[data-ky-model-best13]' in css,'Legacy style not found')
    after[MODEL_CSS]=css.replace('[data-ky-model-best13]','[data-ky-model-best15]').encode()
    require(not any((live/p).exists() for p in (MODEL,MODEL_CSS)), 'Versioned model asset already exists')
    manifest_text=read(APP_MANIFEST)
    manifest_obj=json.loads(manifest_text)
    require('九州13地点' in manifest_obj['description'], 'Unexpected app description')
    after[APP_MANIFEST]=swap(manifest_text,'九州13地点','九州15地点').encode()
    require(json.loads(after[APP_MANIFEST]) == {**manifest_obj, 'description':manifest_obj['description'].replace('九州13地点','九州15地点')}, 'Manifest fields changed')
    robots=read('robots.txt')
    sitemap=read('sitemap.xml')
    urls=[f'/{g}/{s}/' for g in ('spots','guide') for s in ADDED]
    for url in urls:
        require(url not in robots and url not in sitemap,'Unexpected new route present')
    sitemap_line='Sitemap: https://kyushu.rss7.net/sitemap.xml'
    after['robots.txt']=swap(robots,sitemap_line,''.join('Allow: '+u+'$\n' for u in urls)+sitemap_line).encode()
    after['sitemap.xml']=swap(sitemap,'</urlset>',''.join(f'<url><loc>https://kyushu.rss7.net{u}</loc></url>\n' for u in urls)+'</urlset>').encode()
    ET.fromstring(after['sitemap.xml'])
    for p,data in after.items():
        if p.endswith('index.html'):
            t=data.decode()
            require(t.count('class="ks-menu-spot"')==15 and t.count('class="ks-menu-guide"')==15,p+' menu count')
            require(all(g.count('<a ')==15 for g in re.findall(FOOTERS,t,re.S)),p+' footer count')
            for slug in ADDED:
                require(f'/spots/{slug}/' in t and f'/guide/{slug}/' in t,p+' missing link')
    digest=lambda b:hashlib.sha256(b).hexdigest()
    out.mkdir()
    manifest={p:{'before':digest(before[p]) if p in before else None,'after':digest(data)} for p,data in sorted(after.items())}
    for p,data in after.items():
        target=out/'site'/p
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(data)
    (out/'manifest.json').write_text(json.dumps({'inputs':{p:digest(b) for p,b in sorted(before.items())},'targets':manifest},indent=2)+'\n')
    print(f'OFFLINE ONLY: {len(after)} files staged, {len(before)} live inputs, no upload.')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('live',type=Path)
    parser.add_argument('candidate',type=Path)
    parser.add_argument('blog',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    stage(args.live,args.candidate,args.blog,args.out)
