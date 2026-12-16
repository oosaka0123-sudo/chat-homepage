#!/usr/bin/env python3
"""Synchronize only verified Kanto model articles and their public JSON to Lolipop.
No deletes. No LLM API calls. Restore backups if transfer/verification fails.
"""
import datetime as dt
import io
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile

REPO = 'oosaka0123-sudo/kanto-surfer-ks'
TARGET = 'https://kanto.rss7.net/'
SLUGS = ['kugenuma','yuigahama','oarai-onuki','kashima-hirai','katakai','ichinomiya','taito','onjuku','kamogawa-maruki']
IDS = ['kugenuma','yuigahama','oarai_onuki','kashima_hirai','katakai','ichinomiya','taito','onjuku','kamogawa_maruki']
PAGES = [('index.html','ranking')] + [(f'spots/{slug}/index.html',slug.replace('-','_')) for slug in SLUGS]
DATA = [f'data/{id}.json' for id in IDS] + ['data/index.json']
FILES = [rel for rel, _ in PAGES] + DATA
assert len(FILES) == 20 and len(set(FILES)) == 20
JST = dt.timezone(dt.timedelta(hours=9))
TOKEN = os.environ.get('GH_TOKEN', '')
FTP_USER = os.environ.get('FTP_USER', '')
FTP_PASSWORD = os.environ.get('FTP_PASSWORD', '')


def request(url, *, auth=False):
    headers={'User-Agent':'kanto-model-guarded-sync/1.0','Accept':'application/vnd.github+json' if auth else 'application/octet-stream'}
    if auth: headers['Authorization']='Bearer '+TOKEN
    else: headers.update({'Cache-Control':'no-cache, no-store','Pragma':'no-cache'})
    err=None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=35) as r: return r.read()
        except Exception as ex:
            err=ex;time.sleep(2+3*attempt)
    raise RuntimeError(f'HTTP request failed: {url}') from err

def api(route):
    return json.loads(request('https://api.github.com/repos/'+REPO+'/'+route,auth=True))

def selected_build():
    now = dt.datetime.now(dt.timezone.utc)
    latest=api('commits/main')['sha']
    tree=api('git/commits/'+latest)['tree']['sha']
    runs=api('actions/workflows/deploy-pages.yml/runs?per_page=30')['workflow_runs']
    valid=[]
    for r in runs:
        started=dt.datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))
        if r['conclusion']=='success' and dt.timedelta(0)<=now-started<dt.timedelta(hours=5):
            valid.append(r)
    for r in valid:
        if r['head_sha']==latest and r['head_branch']=='main' and r['event']!='pull_request':
            return r
    # A verified PR Pages artifact may be used only if its git tree is byte-identical
    # to the current main tree. This survives a slow Open-Meteo build after a merge.
    for r in valid:
        if r['event']=='pull_request' and api('git/commits/'+r['head_sha'])['tree']['sha']==tree:
            print('SOURCE FALLBACK: exact same Git tree as current main; PR build independently verified')
            return r
    return None

def wait_for_build(select=selected_build, pause=time.sleep, attempts=5, delay=45, warn=print):
    """Bounded retries for build/publisher scheduling races; never report a skipped publish as success."""
    for attempt in range(attempts):
        result = select()
        if result is not None:
            return result
        if attempt + 1 < attempts:
            warn(f'::warning::No current verified Pages build (attempt {attempt + 1}/{attempts}); retrying', flush=True)
            pause(delay)
    raise RuntimeError('No successful current-main Pages build after retries; prior production preserved')


def source_artifact(r):
    items=api(f'actions/runs/{r["id"]}/artifacts')['artifacts']
    items=[x for x in items if x['name']=='github-pages' and not x['expired']]
    if not items: raise RuntimeError('Pages artifact unavailable')
    url=f'https://api.github.com/repos/{REPO}/actions/artifacts/{items[0]["id"]}/zip'
    # curl intentionally strips GitHub Authorization on redirects to Azure artifact storage.
    dl=subprocess.run(['curl','-fsSL','--retry','3','--max-time','90','-H',
         'Authorization: Bearer '+TOKEN,'-H','Accept: application/vnd.github+json',url],
         capture_output=True,timeout=120)
    if dl.returncode:raise RuntimeError('Pages artifact download failed (curl exit '+str(dl.returncode)+')')
    with zipfile.ZipFile(io.BytesIO(dl.stdout)) as z:
        tar_data=z.read('artifact.tar')
    return tarfile.open(fileobj=io.BytesIO(tar_data),mode='r:*')

def extract_member(archive,rel):
    matches=[m for m in archive.getmembers() if m.name.lstrip('./')==rel and m.isfile()]
    if len(matches)!=1: raise RuntimeError('Missing or duplicate Pages artifact member: '+rel)
    return archive.extractfile(matches[0]).read()

class PreviousJstEdition(RuntimeError):
    """A fresh artifact still represents the immediately previous JST day."""


class NewJstEditionPending(RuntimeError):
    """Only the previous JST day's build exists after all retries."""


# Just after JST midnight the Kanto Pages build for the new day can take a few
# hours to appear. Until this hour the previous edition stays live and the run
# ends without an alarm; after it, a missing new edition fails as before.
ROLLOVER_GRACE_HOURS = 4

def in_rollover_grace(now=None):
    now = now if now is not None else dt.datetime.now(dt.timezone.utc)
    return now.astimezone(JST).hour < ROLLOVER_GRACE_HOURS


def ensure_valid(source, now=None):
    now = now if now is not None else dt.datetime.now(dt.timezone.utc)
    model=json.loads(source['data/model-ranking.json'].decode('utf-8'))
    generated=dt.datetime.fromisoformat(model['generated_at'].replace('Z','+00:00'))
    if generated.tzinfo is None or not dt.timedelta(0)<=now-generated<dt.timedelta(hours=5):
        raise RuntimeError('Generated model timestamp is stale or future')
    today=now.astimezone(JST).date()
    if model['today']['date']!=today.isoformat() or model['tomorrow']['date']!=(today+dt.timedelta(days=1)).isoformat():
        dates=(model['today']['date'],model['tomorrow']['date'])
        detail=f'expected JST {today}; artifact today={dates[0]}, tomorrow={dates[1]}'
        yesterday=today-dt.timedelta(days=1)
        if generated.astimezone(JST).date()==yesterday and dates==(yesterday.isoformat(),today.isoformat()):
            raise PreviousJstEdition('Date mismatch between website and model: '+detail)
        raise RuntimeError('Date mismatch between website and model: '+detail)
    for key in ('today','tomorrow'):
        d=model[key]
        if d['status']!='model_reference' or len(d['entries'])!=9:raise RuntimeError(key+' unavailable; keep last live edition')
        if sorted(x['rank'] for x in d['entries'])!=list(range(1,10)) or {x['id'] for x in d['entries']}!=set(IDS):
            raise RuntimeError('Invalid nine-spot rank coverage')
        for e in d['entries']:
            if not 90<=len(e['home'])<=120 or not 90<=len(e['detail'])<=120:
                raise RuntimeError('Short article character count invalid '+e['id'])
            surf=e.get('surf_size',{})
            if surf.get('status')!='experimental' or not surf.get('label') or surf.get('confidence')!='low':
                raise RuntimeError('Surf-size prediction missing its experimental label for '+e['id'])
    for id in IDS:
        d=json.loads(source[f'data/{id}.json'].decode('utf-8'))
        if d['spot']['id']!=id or d['generated_at']!=model['generated_at'] or d['daily']['rows'][0]['date']!=today.isoformat() or len(d['daily']['rows'])!=10:
            raise RuntimeError('Inconsistent model JSON '+id)
    json.loads(source['data/index.json'].decode('utf-8'))
    for rel,id in PAGES:
        p=marker_pattern(id)
        if len(p.findall(source[rel]))!=1:
            raise RuntimeError('Pages model marker missing: '+rel)
        if rel=='index.html':
            if any(token in source[rel] for token in (b'data-forecast',b'id="forecast-title"',b'id="daily-forecast"')):
                raise RuntimeError('Homepage must not contain default Kugenuma chart and 10-day table')
        elif b'data-forecast' not in source[rel] or b'id="daily-forecast"' not in source[rel]:
            raise RuntimeError('Individual spot must retain graph and 10-day table: '+rel)
    print('PASS: 9 model spots x 2 dates, 100-char articles, ten HTML, ten JSON, fresh source '+generated.isoformat())

def marker_pattern(id):
    raw=id.encode()
    return re.compile(rb'<!-- KS-MODEL:'+raw+rb':START -->.*?<!-- KS-MODEL:'+raw+rb':END -->',re.S)

FTP_RETRY_DELAYS=(60,120)

def ftp(lines, run=subprocess.run, pause=time.sleep, attempts=3, warn=print):
    common=['set cmd:fail-exit true','set ftp:ssl-force true','set ftp:ssl-protect-data true',
            'set ssl:verify-certificate true','set ftp:passive-mode true','set net:timeout 20','set net:max-retries 3',
            'open -u "'+FTP_USER+'","'+FTP_PASSWORD+'" ftp.lolipop.jp']
    script='\n'.join(common+lines+['bye'])+'\n'
    for attempt in range(attempts):
        try:
            p=run(['lftp'],input=script,text=True,capture_output=True,timeout=300)
            code,detail=p.returncode,(p.stderr or '')+(p.stdout or '')
        except subprocess.TimeoutExpired:
            code,detail=124,'lftp timed out'
        if not code:
            return
        warn(f'::warning::FTPS attempt {attempt+1}/{attempts} failed (exit {code}): {redact(detail)}', flush=True)
        if attempt+1<attempts:
            pause(FTP_RETRY_DELAYS[min(attempt,len(FTP_RETRY_DELAYS)-1)])
    raise RuntimeError('FTPS transfer failed (exit '+str(code)+')')

def redact(text):
    """Last few lftp lines for diagnosis, never the account name or password."""
    for secret in (FTP_PASSWORD,FTP_USER):
        if secret: text=text.replace(secret,'***')
    lines=[x.strip() for x in text.splitlines() if x.strip()]
    return ' | '.join(lines[-4:])[:600] or 'no lftp output'

def ftp_self_test():
    global FTP_USER,FTP_PASSWORD
    saved=(FTP_USER,FTP_PASSWORD)
    FTP_USER,FTP_PASSWORD='user-x','pass-y'
    try:
        class R:
            def __init__(self,code): self.returncode=code; self.stderr='open -u user-x,pass-y: 421 Too many connections'; self.stdout=''
        codes=iter([1,0]); warns=[]; pauses=[]
        ftp(['ls'],run=lambda *a,**k:R(next(codes)),pause=pauses.append,warn=lambda m,**k:warns.append(m))
        assert pauses==[FTP_RETRY_DELAYS[0]] and len(warns)==1
        assert 'pass-y' not in warns[0] and 'user-x' not in warns[0] and '421' in warns[0]
        warns.clear(); pauses.clear()
        try:
            ftp(['ls'],run=lambda *a,**k:R(1),pause=pauses.append,warn=lambda m,**k:warns.append(m))
        except RuntimeError as exc:
            assert 'FTPS transfer failed' in str(exc)
        else:
            raise AssertionError('Exhausted FTPS retries must fail')
        assert len(warns)==3 and len(pauses)==2
    finally:
        FTP_USER,FTP_PASSWORD=saved
    print('PASS: FTPS bounded retry, redacted diagnostics and fail-closed exhaustion')

def live_fetch(rel,salt):
    p=rel.removesuffix('index.html') if rel=='index.html' or rel.endswith('/index.html') else rel
    return request(TARGET+p+'?model_sync='+str(salt)+'-'+str(time.time_ns()))

def generation_timestamp(raw, expected_id):
    data=json.loads(raw)
    if data.get('spot',{}).get('id')!=expected_id:
        raise ValueError('Forecast spot ID mismatch: '+expected_id)
    value=data.get('generated_at')
    if not isinstance(value,str):
        raise ValueError('Forecast generation timestamp missing: '+expected_id)
    timestamp=dt.datetime.fromisoformat(value.replace('Z','+00:00'))
    if timestamp.tzinfo is None:
        raise ValueError('Forecast generation timestamp has no timezone: '+expected_id)
    return timestamp

def verify_no_regression(source, previous):
    # A delayed or retried build must not replace any newer live spot snapshot.
    # Equal times are allowed for a verified editorial-only change.
    for spot in IDS:
        rel=f'data/{spot}.json'
        old=generation_timestamp(previous[rel],spot)
        new=generation_timestamp(source[rel],spot)
        if new<old:
            raise RuntimeError('Refusing older forecast for '+spot+
                               ': source '+new.isoformat()+' < live '+old.isoformat())

# Owner-approved exact titles, confined to the nine canonical spot pages.
SPOT_NAMES = {'kugenuma':'鵠沼','yuigahama':'由比ヶ浜','oarai-onuki':'大洗・大貫','kashima-hirai':'鹿嶋・平井','katakai':'片貝','ichinomiya':'一宮','taito':'太東','onjuku':'御宿','kamogawa-maruki':'鴨川・マルキ'}
assert len(SPOT_NAMES)==9 and set(SPOT_NAMES)==set(SLUGS)
TITLE_SUFFIX = ' 波情報.予報.ライブカメラ.関東サーファーKS'
class TitleLocator(HTMLParser):
    """Locate real head/title tags, ignoring HTML comments and script content."""
    def __init__(self, page):
        super().__init__(convert_charrefs=False)
        self.page=page
        self.lines=[0]+[m.end() for m in re.finditer('\n',page)]
        self.head_starts=0
        self.head_ends=0
        self.in_head=False
        self.title_starts=0
        self.title_ends=0
        self.open_title=None
        self.span=None

    def absolute_offset(self):
        row,col=self.getpos()
        return self.lines[row-1]+col

    def handle_starttag(self,tag,attrs):
        if self.open_title is not None:
            raise RuntimeError('Unsupported markup inside title')
        if tag=='head':
            self.head_starts+=1
            self.in_head=True
        elif tag=='title':
            self.title_starts+=1
            if not self.in_head:
                raise RuntimeError('Title not inside head')
            self.open_title=self.absolute_offset()

    def handle_endtag(self,tag):
        if self.open_title is not None and tag!='title':
            raise RuntimeError('Unsupported markup inside title')
        if tag=='title':
            self.title_ends+=1
            if not self.in_head or self.open_title is None:
                raise RuntimeError('Unexpected closing title')
            end=self.absolute_offset()
            closing=re.match(r'</title\s*>',self.page[end:],re.I)
            if not closing:
                raise RuntimeError('Unsupported closing title')
            self.span=(self.open_title,end+closing.end())
            self.open_title=None
        elif tag=='head':
            self.head_ends+=1
            self.in_head=False

    def handle_startendtag(self,tag,attrs):
        if tag in ('head','title') or self.open_title is not None:
            raise RuntimeError('Unsupported self-closing head/title')

    def handle_comment(self,data):
        if self.open_title is not None:
            raise RuntimeError('Unsupported comment inside title')

def single_title(page):
    decoded=page.decode('utf-8')
    locator=TitleLocator(decoded)
    locator.feed(decoded)
    locator.close()
    if (locator.head_starts,locator.head_ends,locator.title_starts,locator.title_ends)!=(1,1,1,1) or locator.span is None:
        raise RuntimeError('Missing or duplicate HTML head/title')
    start,end=locator.span
    actual=decoded[start:end]
    if not re.fullmatch(r'<title(?:\s[^>]*)?>[^<>]*</title\s*>',actual,re.I):
        raise RuntimeError('Unsupported title markup')
    start_byte=len(decoded[:start].encode('utf-8'))
    end_byte=len(decoded[:end].encode('utf-8'))
    return start_byte,end_byte,page[start_byte:end_byte]


def sync_spot_title(rel, live, source):
    if rel=='index.html':
        return live
    slug=rel.removeprefix('spots/').removesuffix('/index.html')
    if slug not in SPOT_NAMES or rel!=f'spots/{slug}/index.html':
        raise RuntimeError('Unexpected spot title path')
    expected=('<title>'+SPOT_NAMES[slug]+TITLE_SUFFIX+'</title>').encode('utf-8')
    _,_,source_title=single_title(source)
    if source_title!=expected:
        raise RuntimeError('Unexpected source spot title '+rel)
    start,end,_=single_title(live)
    updated=live[:start]+source_title+live[end:]
    new_start,new_end,new_title=single_title(updated)
    if new_title!=expected or updated[:new_start]+updated[new_end:]!=live[:start]+live[end:]:
        raise RuntimeError('Unexpected change outside title '+rel)
    return updated

# Sync only explicitly allowed SEO head fields; keep scripts, robots, canonical and
# all other page bytes intact. Older source artifacts without OGP remain supported.
SEO_PROPERTIES=('og:type','og:site_name','og:title','og:description','og:url','og:locale')
SEO_HOME_TITLE='関東の波情報・波予報｜茨城・千葉・湘南｜関東サーファーKS'
SEO_HOME_LEGACY_TITLE='関東の波情報・予報 BEST9｜関東サーファーKS'
SEO_HOME_LEGACY_DESC='湘南・茨城・千葉の9地点を比較できる今日・明日のモデル波予想ランキング。各ポイントの波高・風・参考潮位・10日間予報と外部ライブカメラ案内（周辺・会員制を含む）。'

class MetadataLocator(TitleLocator):
    def __init__(self,page):
        super().__init__(page)
        self.fields={}

    def handle_starttag(self,tag,attrs):
        super().handle_starttag(tag,attrs)
        a=dict(attrs)
        key=None
        if tag=='meta':
            if (a.get('name') or '').lower()=='description':
                key='description'
            if (a.get('property') or '').lower() in SEO_PROPERTIES:
                if key: raise RuntimeError('Ambiguous SEO meta')
                key=a['property'].lower()
            value=a.get('content')
        elif tag=='link' and 'canonical' in (a.get('rel') or '').lower().split():
            key='canonical'
            value=a.get('href')
        if not key: return
        if not self.in_head or key in self.fields or len(attrs)!=len(a) or not isinstance(value,str) or not value.strip():
            raise RuntimeError('Invalid or duplicate SEO field '+key)
        start=self.absolute_offset()
        raw=self.get_starttag_text()
        if tag=='meta' and set(a)!=({'name','content'} if key=='description' else {'property','content'}):
            raise RuntimeError('Unexpected SEO attributes '+key)
        self.fields[key]=(start,start+len(raw),value,raw)

    def handle_startendtag(self,tag,attrs):
        if tag in ('meta','link'):
            self.handle_starttag(tag,attrs)
        else:
            super().handle_startendtag(tag,attrs)

def metadata(page):
    single_title(page)
    decoded=page.decode('utf-8')
    p=MetadataLocator(decoded)
    p.feed(decoded)
    p.close()
    return p.fields

SEO_REGIONS={'kugenuma':'湘南','yuigahama':'湘南','oarai-onuki':'茨城','kashima-hirai':'茨城','katakai':'千葉北','ichinomiya':'千葉北','taito':'千葉北','onjuku':'千葉南','kamogawa-maruki':'千葉南'}

def seo_expected(rel):
    if rel=='index.html':
        return SEO_HOME_TITLE,'茨城・千葉・湘南の主要サーフポイント9地点の波情報を毎日更新。今日・明日のモデル波予想ランキング、波高・周期・風向風速・参考潮位・10日間予報と外部ライブカメラ案内（周辺・会員制を含む）。'
    slug=rel.removeprefix('spots/').removesuffix('/index.html')
    if slug not in SPOT_NAMES or rel!=f'spots/{slug}/index.html':
        raise RuntimeError('Unexpected SEO path '+rel)
    name=SPOT_NAMES[slug]
    return name+TITLE_SUFFIX,name+'（'+SEO_REGIONS[slug]+'）の今日・明日の波情報、時間別・10日間の波予報。Open-Meteoのモデル波高・風向風速、参考潮位、外部ライブカメラ案内（周辺・会員制を含む）を掲載。'

def sync_seo_metadata(rel,live,source):
    expected_title,expected_desc=seo_expected(rel)
    canonical=TARGET+rel.removesuffix('index.html')
    src=metadata(source)
    dst=metadata(live)
    for fields in (src,dst):
        if 'canonical' not in fields or fields['canonical'][2]!=canonical or 'description' not in fields:
            raise RuntimeError('Unexpected canonical/description '+rel)
    present=set(SEO_PROPERTIES)&set(src)
    if rel=='index.html' and single_title(source)[2]==('<title>'+SEO_HOME_LEGACY_TITLE+'</title>').encode():
        if present:
            legacy={'description':SEO_HOME_LEGACY_DESC,'og:type':'website','og:site_name':'関東サーファーKS',
                    'og:title':SEO_HOME_LEGACY_TITLE,'og:description':SEO_HOME_LEGACY_DESC,'og:url':canonical,'og:locale':'ja_JP'}
            if present!=set(SEO_PROPERTIES) or any(src.get(k,(None,None,None))[2]!=v for k,v in legacy.items()):
                raise RuntimeError('Inconsistent legacy homepage SEO metadata')
        return live  # old artifacts never revert a newly released homepage

    if not present:
        allowed_titles={('<title>'+expected_title+'</title>').encode()}
        if rel=='index.html':
            allowed_titles.add('<title>関東サーファーKS｜今日・明日の波予想BEST9</title>'.encode())
        if single_title(source)[2] not in allowed_titles:
            raise RuntimeError('Unexpected legacy title '+rel)
        return live  # source predates the metadata release; preserve newer live fields
    if present!=set(SEO_PROPERTIES):
        raise RuntimeError('Incomplete source SEO metadata '+rel)
    if single_title(source)[2]!=('<title>'+expected_title+'</title>').encode():
        raise RuntimeError('Unexpected source SEO title '+rel)
    expected={'description':expected_desc,'og:type':'website','og:site_name':'関東サーファーKS','og:title':expected_title,
              'og:description':expected_desc,'og:url':canonical,'og:locale':'ja_JP','canonical':canonical}
    if any(src[k][2]!=v for k,v in expected.items()):
        raise RuntimeError('Inconsistent source SEO metadata '+rel)
    decoded=live.decode('utf-8')
    a,b,_=single_title(live)
    start=len(live[:a].decode('utf-8')); end=len(live[:b].decode('utf-8'))
    edits=[(start,end,'<title>'+expected_title+'</title>')]
    missing=[]
    for k in ('description',)+SEO_PROPERTIES:
        if k in dst:
            a,b,_,_=dst[k]
            edits.append((a,b,src[k][3]))
        else:
            missing.append(src[k][3])
    if missing:
        a,b,raw=edits[0]
        edits[0]=(a,b,raw+'\n  '+'\n  '.join(missing))
    last=len(decoded)
    for a,b,raw in sorted(edits,reverse=True):
        if not 0<=a<b<=last:
            raise RuntimeError('Overlapping SEO edits '+rel)
        decoded=decoded[:a]+raw+decoded[b:]
        last=a
    result=decoded.encode('utf-8')
    actual=metadata(result)
    if any(actual.get(k,(None,None,None))[2]!=src[k][2] for k in ('description','canonical')+SEO_PROPERTIES) or single_title(result)[2]!=single_title(source)[2]:
        raise RuntimeError('SEO verification failed '+rel)
    return result

def metadata_self_test():
    rel='spots/kugenuma/index.html'
    url=TARGET+'spots/kugenuma/'
    title=SPOT_NAMES['kugenuma']+TITLE_SUFFIX
    _,desc=seo_expected(rel)
    old=f'<html><head><title>{title}</title><meta name="description" content="old"><link rel="canonical" href="{url}"><script>const x=1;</script></head><body>日本語</body></html>'.encode()
    vals={'og:type':'website','og:site_name':'関東サーファーKS','og:title':title,'og:description':desc,'og:url':url,'og:locale':'ja_JP'}
    tags=''.join(f'<meta property="{k}" content="{v}">' for k,v in vals.items()).encode()
    src=old.replace(b'content="old"',('content="'+desc+'"').encode()).replace(b'</head>',tags+b'</head>')
    assert sync_seo_metadata(rel,old,old)==old
    new=sync_seo_metadata(rel,old,src)
    assert sync_seo_metadata(rel,new,src)==new
    assert b'<script>const x=1;</script>' in new
    assert new.split(b'</head>',1)[1]==old.split(b'</head>',1)[1]
    assert sync_seo_metadata(rel,new,old)==new
    partial=old.replace(b'</head>',b'<meta property="og:title" content="old"></head>')
    repaired=sync_seo_metadata(rel,partial,src)
    assert sync_seo_metadata(rel,repaired,src)==repaired
    assert metadata(repaired)['og:title'][2]==title
    assert new.replace(b'<script>const x=1;</script>',b'')!=new
    for bad_live,bad_src in [(old,src.replace(b'og:url',b'og:unknown')),
        (old,src.replace(desc.encode(),('誤った説明 '+desc).encode())),
        (old,old.replace(url.encode(),b'https://wrong.example/')),
        (old,old.replace(title.encode(),b'wrong title')),
        (old,src.replace(b'</head>',b'<!-- <meta property="og:title" content="decoy"> --></head>').replace(b'<meta property="og:title"',b'<meta property="og:missing"',1)),
        (old,src.replace(url.encode(),b'https://wrong.example/')),
        (old.replace(b'content="old"',b'content="old"><meta name="description" content="duplicate"'),src),
        (old,src.replace(b'</head>',b'<meta property="og:title" content="duplicate"></head>'))]:
        try: sync_seo_metadata(rel,bad_live,bad_src)
        except RuntimeError: continue
        raise AssertionError('Unsafe SEO metadata accepted')
    print('PASS: SEO allowlist, legacy artifact, idempotence, body/scripts preserved, invalid/duplicate metadata rejected')

def title_self_test():
    live=b'<html><head><title>old</title><meta name="description" content="keep"></head><body>keep</body></html>'
    for slug,name in SPOT_NAMES.items():
        rel=f'spots/{slug}/index.html'
        expected=('<title>'+name+TITLE_SUFFIX+'</title>').encode('utf-8')
        source=live.replace(b'<title>old</title>',expected)
        assert sync_spot_title(rel,live,source)==source
        assert sync_spot_title(rel,source,source)==source
    assert sync_spot_title('index.html',live,b'invalid')==live
    kugenuma=live.replace(b'<title>old</title>',('<title>'+SPOT_NAMES['kugenuma']+TITLE_SUFFIX+'</title>').encode('utf-8'))
    rel='spots/kugenuma/index.html'
    commented=live.replace(b'<title>old</title>',b'<!-- <title>decoy</title> --><title>old</title>')
    assert sync_spot_title(rel,commented,kugenuma)==commented.replace(b'<title>old</title>',single_title(kugenuma)[2])
    source_with_comment=kugenuma.replace(b'</head>',b'<!-- <title>decoy</title> --></head>')
    assert sync_spot_title(rel,live,source_with_comment)==kugenuma
    for path,old,src,error in [
        (rel,live.replace(b'<title>old</title>',b'<!-- <title>decoy</title> --><title>real < value</title>'),kugenuma,'Unsupported title markup'),
        (rel,live.replace(b'<title>old</title>',b'<!-- <title>decoy</title> -->'),kugenuma,'Missing or duplicate HTML head/title'),
        (rel,live.replace(b'<head>',b'').replace(b'</head>',b''),kugenuma,'Title not inside head'),
        (rel,live,live,'Unexpected source spot title'),
        (rel,live.replace(b'</head>',b'<title>extra</title></head>'),kugenuma,'Missing or duplicate HTML head/title'),
        (rel,live.replace(b'</head>',b'<title data-x="1">extra</title></head>'),kugenuma,'Missing or duplicate HTML head/title'),
        (rel,live.replace(b'<title>old</title>',b''),kugenuma,'Missing or duplicate HTML head/title'),
        (rel,live,kugenuma.replace(b'</head>',b'<title>extra</title></head>'),'Missing or duplicate HTML head/title'),
        ('spots/unknown/index.html',live,kugenuma,'Unexpected spot title path'),
    ]:
        try:
            sync_spot_title(path,old,src)
        except RuntimeError as exc:
            assert error in str(exc), str(exc)
            continue
        raise AssertionError('Unsafe title update accepted')
    print('PASS: nine spot titles, idempotence, homepage preservation, invalid source/path/duplicate rejected')

HOME_H1_OLD='<h1>関東9地点の波予報</h1>'.encode()
HOME_H1_NEW='<h1>茨城・千葉・湘南のサーフィン波情報・波予報</h1>'.encode()
HOME_REGION_START=b'<!-- KS-HOME-REGION:START -->'
HOME_REGION_END=b'<!-- KS-HOME-REGION:END -->'
HOME_REGION_PATTERN=re.compile(re.escape(HOME_REGION_START)+b'.*?'+re.escape(HOME_REGION_END),re.S)

def regional_section(page):
    matches=HOME_REGION_PATTERN.findall(page)
    if page.count(HOME_REGION_START)!=page.count(HOME_REGION_END) or len(matches)!=page.count(HOME_REGION_START) or len(matches)>1:
        raise RuntimeError('Broken homepage regional article markers')
    return matches[0] if matches else None

def sync_home_region(rel,live,source):
    if rel!='index.html':
        if regional_section(source) is not None:
            raise RuntimeError('Unexpected regional article on spot page')
        return live
    section=regional_section(source)
    if section is None:
        return live
    if source.count(HOME_H1_NEW)!=1 or len(re.findall(br'<h1(?:\s[^>]*)?>',source,re.I))!=1:
        raise RuntimeError('Unexpected source homepage H1')
    if any(section.count(('href="/spots/'+slug+'/"').encode())!=1 for slug in SPOT_NAMES) or len(re.findall(br'<a\s',section))!=9:
        raise RuntimeError('Unexpected regional article links')
    if any(x in section.lower() for x in (b'<script',b'<iframe',b'<style',b'<h1',b'javascript:',b'data-forecast')):
        raise RuntimeError('Unexpected regional article content')
    if len(re.findall(br'<h1(?:\s[^>]*)?>',live,re.I))!=1 or live.count(HOME_H1_OLD)+live.count(HOME_H1_NEW)!=1:
        raise RuntimeError('Unexpected production homepage H1')
    old=regional_section(live)
    result=live.replace(HOME_H1_OLD,HOME_H1_NEW,1)
    if old is not None:
        result=result.replace(old,section,1)
    else:
        if result.count(b'</main>')!=1 or result.index(b'</main>')<result.index(b'<!-- KS-MODEL:ranking:END -->'):
            raise RuntimeError('Unsafe homepage article insertion point')
        result=result.replace(b'</main>',section+b'\n</main>',1)
    if regional_section(result)!=section or result.count(HOME_H1_NEW)!=1:
        raise RuntimeError('Homepage article verification failed')
    return result

def regional_self_test():
    links=b''.join(('<a href="/spots/'+slug+'/">'+name+'</a>').encode() for slug,name in SPOT_NAMES.items())
    section=HOME_REGION_START+b'<section>'+links+b'</section>'+HOME_REGION_END
    live=b'<main>'+HOME_H1_OLD+b'<!-- KS-MODEL:ranking:END --><p>keep</p></main>'
    source=live.replace(HOME_H1_OLD,HOME_H1_NEW).replace(b'</main>',section+b'</main>')
    updated=sync_home_region('index.html',live,source)
    assert updated==live.replace(HOME_H1_OLD,HOME_H1_NEW).replace(b'</main>',section+b'\n</main>')
    assert sync_home_region('index.html',updated,source)==updated
    assert sync_home_region('index.html',updated,live)==updated
    for broken in (source.replace(HOME_REGION_END,b''), source.replace(b'/spots/kugenuma/',b'/bad/'),source.replace(HOME_H1_NEW,HOME_H1_OLD)):
        try: sync_home_region('index.html',live,broken)
        except RuntimeError: continue
        raise AssertionError('Unsafe homepage article accepted')
    print('PASS: homepage regional article, nine links, idempotence and no legacy regression')


def read_source(r):
    with source_artifact(r) as archive:
        source={rel:extract_member(archive,rel) for rel in FILES}
        source['data/model-ranking.json']=extract_member(archive,'data/model-ranking.json')
    return source


def wait_for_valid_source(select=selected_build, read=read_source, validate=ensure_valid,
                          pause=time.sleep, attempts=5, delay=45, warn=print):
    rejected={}
    def check():
        r=select()
        if r is None or r['id'] in rejected:
            return None
        source=read(r)
        try:
            validate(source)
        except PreviousJstEdition as exc:
            rejected[r['id']]=exc
            warn(f"::warning::Pages run {r['id']} is the previous JST edition; waiting for a replacement", flush=True)
            return None
        return r, source
    try:
        return wait_for_build(check,pause,attempts,delay,warn)
    except RuntimeError as exc:
        if rejected and str(exc).startswith('No successful current-main Pages build after retries'):
            raise NewJstEditionPending(f'No current JST edition after retries; prior production preserved. {list(rejected.values())[-1]}') from exc
        raise


def rollover_self_test():
    now=dt.datetime(2026,12,9,17,21,tzinfo=dt.timezone.utc)
    def fixture(today,tomorrow,generated='2026-12-09T13:20:00+00:00'):
        return {'data/model-ranking.json':json.dumps(dict(generated_at=generated,today={'date':today},tomorrow={'date':tomorrow})).encode()}
    try:
        ensure_valid(fixture('2026-12-09','2026-12-10'),now)
    except PreviousJstEdition:
        pass
    else:
        raise AssertionError('Previous JST edition must be rejected')
    for source in (fixture('2026-12-08','2026-12-09'),fixture('2026-12-09','2026-12-10','2026-12-09T11:00:00+00:00')):
        try:
            ensure_valid(source,now)
        except PreviousJstEdition:
            raise AssertionError('Unrelated validation failure must not be retried')
        except RuntimeError:
            pass
        else:
            raise AssertionError('Invalid dates or timestamp accepted')
    reads=[]; delays=[]
    def read(r):
        reads.append(r['id'])
        return r['id']
    def validate(source):
        if source==1: raise PreviousJstEdition('previous day')
        if source==3: raise RuntimeError('invalid other invariant')
    quiet=lambda *args,**kwargs:None
    candidates=iter([{'id':1},{'id':1},{'id':2}])
    assert wait_for_valid_source(lambda:next(candidates),read,validate,delays.append,3,1,quiet)==({'id':2},2)
    assert reads==[1,2] and delays==[1,1]
    reads.clear(); delays.clear()
    try:
        wait_for_valid_source(lambda:{'id':1},read,validate,delays.append,3,1,quiet)
    except RuntimeError as exc:
        assert 'prior production preserved' in str(exc)
    else:
        raise AssertionError('Previous edition was accepted on exhaustion')
    assert reads==[1] and delays==[1,1]
    delays.clear()
    try:
        wait_for_valid_source(lambda:{'id':3},read,validate,delays.append,3,1,quiet)
    except RuntimeError as exc:
        assert str(exc)=='invalid other invariant'
    else:
        raise AssertionError('Unrelated validation failure was hidden')
    assert not delays
    try:
        wait_for_valid_source(lambda:{'id':1},read,validate,delays.append,2,1,quiet)
    except NewJstEditionPending:
        pass
    else:
        raise AssertionError('Previous-edition exhaustion must be distinguishable')
    utc=lambda h,m=0:dt.datetime(2026,12,16,h,m,tzinfo=dt.timezone.utc)
    assert in_rollover_grace(utc(15,20)) and in_rollover_grace(utc(18,59))
    assert not in_rollover_grace(utc(19,0)) and not in_rollover_grace(utc(21,0))
    print('PASS: JST rollover replacement, exhaustion and immediate unrelated failure')


def self_test():
    rollover_self_test()
    ftp_self_test()
    regional_self_test()
    title_self_test()
    metadata_self_test()
    candidates = iter([None, None, {'id': 123}])
    delays = []
    assert wait_for_build(lambda: next(candidates), delays.append, attempts=3, delay=1, warn=lambda *a,**kw:None) == {'id': 123}
    assert delays == [1, 1]
    delays.clear()
    try:
        wait_for_build(lambda: None, delays.append, attempts=3, delay=1, warn=lambda *a,**kw:None)
    except RuntimeError as exc:
        assert 'prior production preserved' in str(exc)
    else:
        raise AssertionError('Skipped publish must fail')
    assert delays == [1, 1]
    print('PASS: bounded source retry, recovery and fail-closed exhaustion')
    def fixture(value):
        return {f'data/{spot}.json':json.dumps({'spot':{'id':spot},'generated_at':value}).encode() for spot in IDS}
    old=fixture('2026-11-28T08:00:00Z')
    fresh=fixture('2026-11-28T09:00:00Z')
    same=fixture('2026-11-28T17:00:00+09:00')
    verify_no_regression(fresh,old)
    verify_no_regression(same,old)
    def rejected(new,previous):
        try:
            verify_no_regression(new,previous)
        except (RuntimeError,ValueError,KeyError):
            return
        raise AssertionError('Unsafe snapshot was accepted')
    rejected(old,fresh)
    mixed=dict(fresh)
    mixed['data/taito.json']=fixture('2026-11-28T07:59:59Z')['data/taito.json']
    rejected(mixed,old)
    rejected(fresh,fixture('2026-11-28T09:00:00'))
    bad=dict(old)
    bad['data/onjuku.json']=b'{"spot":{"id":"taito"},"generated_at":"2026-11-28T08:00:00Z"}'
    rejected(fresh,bad)
    print('PASS: monotonic timestamp checks (new/equal/older/mixed/invalid timezone/wrong spot)')

def guarded_sync(source,tmp):
    backup=tmp/'backup';stage=tmp/'stage'
    for rel in FILES:
        (backup/rel).parent.mkdir(parents=True,exist_ok=True)
        (stage/rel).parent.mkdir(parents=True,exist_ok=True)
    ftp([f'get "/kanto/{rel}" -o "{backup/rel}"' for rel in FILES])
    if any(not (backup/p).is_file() for p in FILES):raise RuntimeError('Incomplete backup; production untouched')
    verify_no_regression(source,{rel:(backup/rel).read_bytes() for rel in DATA if rel!='data/index.json'})
    for rel,id in PAGES:
        old=(backup/rel).read_bytes()
        preserved=old
        if rel=='index.html':
            # Legacy chart removal is already complete in production; never delete
            # an unbounded section of an unexpected homepage during periodic sync.
            if any(x in preserved for x in [b'data-forecast',b'id="daily-forecast"',b'id="forecast-title"']):
                raise RuntimeError('Unexpected legacy homepage chart; refusing automatic removal')
        new_model=marker_pattern(id).search(source[rel]).group()
        pat=marker_pattern(id)
        current=list(pat.finditer(preserved))
        if len(current)>1:raise RuntimeError('Production duplicate model marker '+rel)
        if current:
            m=current[0]
            new=preserved[:m.start()]+new_model+preserved[m.end():]
        else:
            anchor=b'<!-- KS-RESEARCH:'+id.encode()+b':START -->'
            at=preserved.find(anchor)
            if at<0:at=preserved.find(b'</main>') if rel=='index.html' else preserved.find(b'<section class="forecast-section"')
            if at<0:raise RuntimeError('No safe insertion point '+rel)
            new=preserved[:at]+new_model+preserved[at:]
        if pat.sub(b'',new)!=pat.sub(b'',preserved) or len(pat.findall(new))!=1:
            raise RuntimeError('Change outside model article section '+rel)
        if b'</main>' not in new or (rel!='index.html' and b'data-forecast' not in new):
            raise RuntimeError('Required forecast markup lost '+rel)
        if rel=='index.html' and (b'data-forecast' in new or b'id="daily-forecast"' in new):
            raise RuntimeError('Home chart not removed')
        new=sync_spot_title(rel,new,source[rel])
        new=sync_seo_metadata(rel,new,source[rel])
        new=sync_home_region(rel,new,source[rel])
        (stage/rel).write_bytes(new)
    for rel in DATA:(stage/rel).write_bytes(source[rel])
    if len([p for p in stage.rglob('*') if p.is_file()])!=20:
        raise RuntimeError('Wrong number of files staged')
    for rel in FILES:
        if live_fetch(rel,'before')!=(backup/rel).read_bytes():
            raise RuntimeError('Live production differs from backup; refusing unsafe upload '+rel)
    changed=[rel for rel in FILES if (stage/rel).read_bytes()!=(backup/rel).read_bytes()]
    if not changed:
        print('PASS: all twenty public files are already current')
        return
    print(f'Uploading {len(changed)} of 20 files, with complete backup; no remote deletes')
    attempted=False
    try:
        attempted=True
        ftp([f'put "{stage/rel}" -o "/kanto/{rel}"' for rel in changed])
        for rel in FILES:
            if live_fetch(rel,'verify')!=(stage/rel).read_bytes():
                raise RuntimeError('Public byte verification failed for '+rel)
        print('PASS: 10 public HTML and 10 public model JSON files byte-identical on '+TARGET)
    except Exception:
        if attempted:
            try:
                # The scheduled and manual Kanto Actions publishers share one lock.
                # External/manual FTP writers must not run concurrently. A partial
                # transfer must still be restored from the complete pre-write backup.
                ftp([f'put "{backup/rel}" -o "/kanto/{rel}"' for rel in changed])
                for rel in changed:
                    if live_fetch(rel,'rollback-verify')!=(backup/rel).read_bytes():
                        raise RuntimeError('Rollback byte verification failed '+rel)
                print('ROLLBACK: verified affected HTML/JSON restored to pre-transfer backup',file=sys.stderr)
            except Exception:
                print('CRITICAL: rollback FAILED; inspect public Kanto site immediately',file=sys.stderr)
        raise

def main():
    self_test()
    if sys.argv[1:]==['--self-test']:
        return
    assert TOKEN and FTP_USER and FTP_PASSWORD, 'Existing action token and FTPS secrets required'
    try:
        r, source=wait_for_valid_source()
    except NewJstEditionPending as exc:
        if not in_rollover_grace():
            raise
        print(f'::notice::New JST edition not built yet; previous edition kept live, a later run will publish. {exc}')
        return
    print('Using exact verified source Pages run',r['id'],'commit',r['head_sha'][:12])
    with tempfile.TemporaryDirectory(prefix='kanto-model-lolipop-') as wd:
        guarded_sync(source,Path(wd))
if __name__=='__main__':main()
