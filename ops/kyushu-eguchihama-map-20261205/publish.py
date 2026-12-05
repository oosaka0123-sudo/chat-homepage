"""Scoped regional-map button for the two Eguchihama pages."""
import importlib.util
from pathlib import Path
import re
import sys

previous=Path(__file__).resolve().parents[1]/"kyushu-verified-access-20261205"/"publish.py"
spec=importlib.util.spec_from_file_location("access_release",previous)
release=importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
release.paths={f"{kind}/eguchihama/index.html" for kind in ("spots","guide")}
release.base.ROUTES=release.paths
release.protected |= {"spots/hitotsuba/index.html","guide/hitotsuba/index.html"}
LINK="https://maps.app.goo.gl/VXJ6YuMT9PMsDY8x5"
LABEL="江口浜周辺を地図で見る（入水地点ではありません）"
OLD="地図・経路は公園の場所を示します。"
NEW="施設の地図・経路は公園の場所を示します。"

def transform(path, data):
    assert path in release.paths, path
    guide=path.startswith("guide/")
    section_id="access" if guide else "map"
    doc=data.decode("utf-8")
    matches=list(re.finditer(r'<section class="forecast-section(?: ks-guide-section)?" id="'+section_id+r'">.*?</section>',doc,re.S))
    assert len(matches)==1, path
    m=matches[0]
    section=m.group()
    assert release.note in section and release.park in section and "dir_action=navigate" not in section, path
    anchor='<a class="'+("ks-guide-map" if guide else "external")+'" href="'+LINK+'" target="_blank" rel="noopener noreferrer">'+LABEL+' <span aria-hidden="true">↗</span></a>'
    if LINK in section:
        assert section.count(anchor)==1 and (not guide or NEW in section), path
        return data
    if guide:
        target='<div class="ks-guide-actions">'
        assert "（施設の目印）を地図で見る" in section and "施設までの経路（入水案内ではありません）" in section, path
        section=release.one(section, "<p>"+OLD, "<p>"+NEW)
        section=release.one(section,target,target+anchor)
    else:
        target='<a class="external" href="/guide/eguchihama/#access">'
        section=release.one(section,target,"<p>"+anchor+"</p>"+target)
    assert LINK not in doc[:m.start()]+doc[m.end():],path
    return (doc[:m.start()]+section+doc[m.end():]).encode("utf-8")

def test():
    for kind, section_id, cls, body in [
      ("spots","map","forecast-section",'<a class="external" href="/guide/eguchihama/#access">Guide</a>'),
      ("guide","access","forecast-section ks-guide-section",'<div class="ks-guide-actions">（施設の目印）を地図で見る 施設までの経路（入水案内ではありません）</div><p>'+OLD+'</p>')
    ]:
        path=f"{kind}/eguchihama/index.html"
        html=f'<meta name="robots" content="index,follow"><section class="{cls}" id="{section_id}"><p>{release.note} {release.park}</p>{body}</section><aside>unchanged</aside>'
        out=transform(path,html.encode())
        assert transform(path,out)==out and out.count(LINK.encode())==1 and out.startswith(b'<meta name="robots" content="index,follow">') and out.endswith(b'<aside>unchanged</aside>')
    print("PASS: two allowed pages; area map only; warnings and SEO retained.",flush=True)

release.transform=transform
release.test=test
if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in {"test","preflight","publish"}:
        raise SystemExit("Expected test, preflight, or publish")
    release.run(sys.argv[1])
