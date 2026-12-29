"""Kyushu-only menu repair; reuse the verified scoped FTPS transaction."""
import importlib.util
import os
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
# The Kyushu-specific publisher already verifies the /kyushu FTPS root, HTTPS
# equality, atomic replacement and conflict-aware rollback. Configure a new
# exact allowlist in a private module instance; no existing release is rerun.
PREVIOUS=HERE.parent/'kyushu-15-release'
sys.path.append(str(PREVIOUS))
spec=importlib.util.spec_from_file_location('ks_menu_ftps',PREVIOUS/'publish.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PAGES={
 'index.html':('ky-home-overlay.css','ky-home-overlay-v3.js'),
 'spots/aoshima/index.html':('ky-aoshima-overlay-v1.css','ky-aoshima-overlay-v1.js'),
 'spots/koigaura/index.html':('ky-koigaura-overlay-v1.css','ky-koigaura-overlay-v1.js'),
 'spots/okuragahama/index.html':('ky-okuragahama-overlay.css','ky-okuragahama-overlay.js'),
 'guide/aoshima/index.html':('ky-aoshima-guide-overlay-v1.css','ky-aoshima-guide-overlay-v1.js'),
 'guide/koigaura/index.html':('ky-koigaura-guide-overlay-v1.css','ky-koigaura-guide-overlay-v1.js'),
}
CSS='assets/ky-overlay-menu-v1.css'
JS='assets/ky-overlay-menu-v1.js'
ASSETS={CSS,JS}
base.OLD=set(PAGES);base.NEW=ASSETS;base.TARGETS=base.OLD|base.NEW
base.DATA=set();base.NEW_DIRS=set()
check=base.check
LINK=f'<link rel="stylesheet" href="/{CSS}">'
SCRIPT=f'<script type="module" src="/{JS}"></script>'
INSERT=(LINK+SCRIPT).encode()
SPOTS=set((*base.stage.OLD,*base.stage.ADDED))

def patch(path,raw):
    check(path in PAGES,'Unknown page')
    check(raw.count(b'</head>')==1,'Unexpected head '+path)
    text=raw.decode()
    css,js=PAGES[path]
    check(re.search(r'<link[^>]+href="(?:\./|/)assets/'+re.escape(css)+r'(?:\?[^"]*)?"',text) is not None,'Overlay CSS missing '+path)
    check(re.search(r'<script[^>]+src="(?:\./|/)assets/'+re.escape(js)+r'(?:\?[^"]*)?"',text) is not None,'Overlay JS missing '+path)
    menus=re.findall(r'<nav aria-label="サイトメニュー">.*?</nav>',text,re.S)
    check(len(menus)==1,'Missing unique source menu '+path)
    menu=menus[0]
    for cls,group in [('ks-menu-spot','spots'),('ks-menu-guide','guide')]:
        slugs=re.findall(r'class="'+cls+r'" href="/'+group+r'/([a-z]+)/"',menu)
        check(len(slugs)==15 and set(slugs)==SPOTS,'Wrong menu links '+path)
    check(menu.count('class="ks-menu-wave"')==15,'Wrong icon count '+path)
    if raw.count(INSERT)==1:
        check(text.count(CSS)==1 and text.count(JS)==1,'Duplicate repair assets')
        return raw
    check(CSS not in text and JS not in text,'Partial/unexpected menu repair '+path)
    new=raw.replace(b'</head>',INSERT+b'</head>',1)
    check(new.replace(INSERT,b'',1)==raw,'Unexpected HTML mutation')
    return new

def prepare():
    before=base.snapshot(base.TARGETS,ASSETS)
    after={p:patch(p,before[p]) for p in PAGES}
    for p in ASSETS:
        raw=(HERE/p).read_bytes()
        check(0<len(raw)<10_000,'Invalid repair asset')
        check(before[p] is None or before[p]==raw,'Versioned asset already differs '+p)
        after[p]=raw
    return before,after

def run(mode):
    before,after=prepare()
    from browser_check import verify
    print('PLAN: six current HTML pages, two versioned menu assets; no media, data or forecast writes.',flush=True)
    if mode=='plan':
        verify(after)
        return
    check(mode=='publish','Invalid mode')
    backup=Path(os.environ['KSMENU_BACKUP_DIR']);backup.mkdir(parents=True,exist_ok=False)
    for p,b in before.items():
        if b is not None and b!=after[p]:
            f=backup/p;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b)
    def public_verify(expected):
        check(base.snapshot(expected)==expected,'Public bytes mismatch')
        print('PASS 8 exact public files over HTTPS',flush=True)
        verify(None)
    with base.FTPS() as ftp:
        base.transaction(ftp,before,after,public_verify)
    print('PUBLISH OK: all six full-screen menus, no media or forecast changes.',flush=True)

if __name__=='__main__':
    check(len(sys.argv)==2 and sys.argv[1] in ('plan','publish'),'plan|publish required')
    run(sys.argv[1])
