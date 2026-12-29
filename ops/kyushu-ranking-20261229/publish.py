"""Homepage ranking only. Uses existing Kyushu-scoped transactional publisher."""
import importlib.util
import os
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
PREVIOUS=HERE.parent/'kyushu-15-release'
sys.path.append(str(PREVIOUS))
spec=importlib.util.spec_from_file_location('ks_rank_ftps',PREVIOUS/'publish.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
check=base.check
SPOTS=set((*base.stage.OLD,*base.stage.ADDED))
CAUTION={'hitotsuba','eguchihama'}
REPLACEMENTS={
 'assets/ks-15-surf-map.js':'assets/ks-15-surf-map-v2.js',
 'assets/ks-15-surf-map.css':'assets/ks-15-surf-map-v2.css',
 'assets/ky-model-best15-v1.js':'assets/ky-model-best15-v2.js',
}
ASSETS=set(REPLACEMENTS.values())
base.OLD={'index.html'};base.NEW=ASSETS;base.TARGETS=base.OLD|base.NEW
base.DATA=set();base.NEW_DIRS=set()
NOTE='朝9時のKS独自補正点（モデル参考・未校正）。点数は波高・周期・風・うねりの方向を連続的に評価し、表示同点は丸め前の値で比較します。完全同値は同順位。13地点を順位付け、注意2地点は参考のみ。取得1時間以上・欠測・混在時は順位保留。現地サイズ・安全の判定ではありません。'
def unique(pattern,text):
    matches=re.findall(pattern,text,re.S)
    check(len(matches)==1,'Expected one matching element')
    return matches[0]
def patch(raw):
    text=raw.decode()
    if all(text.count(new)==1 for new in ASSETS):
        check('data-rank-primary' in text and 'data-rank-cautions' in text and 'class="ks-rank-details"' in text,'Partial previous repair')
        return raw
    check(all(new not in text for new in ASSETS),'Partial prior assets')
    ranking=unique(r'<section\b[^>]*id="ranking"[^>]*>.*?</section>',text)
    offshore=unique(r'<section\b[^>]*id="model-strength"[^>]*>.*?</section>',text)
    cards=re.findall(r'<li class="spot-card" data-rank-spot="([a-z]+)"[^>]*>.*?</li>',ranking,re.S)
    lis=re.findall(r'<li class="spot-card" data-rank-spot="[a-z]+"[^>]*>.*?</li>',ranking,re.S)
    check(len(cards)==len(lis)==15 and set(cards)==SPOTS,'Expected precisely 15 ranking cards')
    original_list=unique(r'<ul class="spot-cards">.*?</ul>',ranking)
    check(original_list=='<ul class="spot-cards">'+''.join(lis)+'</ul>','Unknown rank list structure')
    check(set(re.findall(r'data-ky-spot="([a-z]+)"',offshore))==SPOTS,'Expected 15 offshore cards')
    primary=''.join(c for id,c in zip(cards,lis) if id not in CAUTION)
    caution=''.join(c for id,c in zip(cards,lis) if id in CAUTION)
    new=ranking.replace(original_list,'<ul class="spot-cards" data-rank-primary>'+primary+'</ul><h3 class="ks-rank-caution-title">要確認・参考2地点（順位対象外）</h3><ul class="spot-cards" data-rank-cautions>'+caution+'</ul>')
    title=unique(r'<h2>.*?</h2>',new)
    new=new.replace(title,'<h2>今日・明日のKS参考 BEST15</h2>')
    note=unique(r'<p class="forecast-note">.*?</p>',new)
    new=new.replace(note,'<p class="forecast-note">'+NOTE+'</p>')
    for c in lis:check(new.count(c)==1,'Lost or changed original card')
    heading=unique(r'<div class="section-title">.*?</div>',offshore)
    folded=offshore.replace(heading,'<details class="ks-rank-details"><summary>沖合モデルの波の強さ順（参考15地点）</summary>',1).replace('</section>','</details></section>',1)
    text=text.replace(ranking,new,1).replace(offshore,folded,1)
    for old,newasset in REPLACEMENTS.items():
        check(text.count(old)==1,'Missing or repeated old version '+old)
        text=text.replace(old,newasset,1)
    return text.encode()
def prepare():
    before=base.snapshot(base.TARGETS,ASSETS)
    after={'index.html':patch(before['index.html'])}
    for p in ASSETS:
        raw=(HERE/p).read_bytes()
        check(0<len(raw)<60000,'Invalid ranking asset')
        check(before[p] is None or before[p]==raw,'Versioned asset differs '+p)
        after[p]=raw
    return before,after
def run(mode):
    before,after=prepare()
    from browser_check import verify
    print('PLAN: one Kyushu homepage and three versioned ranking assets only.',flush=True)
    if mode=='plan':
        verify(after);return
    check(mode=='publish','Invalid mode')
    backup=Path(os.environ['KSRANK_BACKUP_DIR']);backup.mkdir(parents=True,exist_ok=False)
    for p,b in before.items():
        if b is not None and b!=after[p]:
            f=backup/p;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b)
    def public_verify(expected):
        check(base.snapshot(expected)==expected,'Public bytes mismatch')
        print('PASS 4 exact public files over HTTPS',flush=True)
        verify(None,expected=expected)
    with base.FTPS() as ftp:
        base.transaction(ftp,before,after,public_verify)
    print('PUBLISH OK: Kyushu homepage ranking only.',flush=True)
if __name__=='__main__':
    check(len(sys.argv)==2 and sys.argv[1] in ('plan','publish'),'plan|publish required')
    run(sys.argv[1])
