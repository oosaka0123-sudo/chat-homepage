"""index.html のヘッダー・フッターを下層ページへ書き写し、下層ページを作る。
使い方: python3 -I sync_layout.py <site フォルダ>
下層ページの本文は pages/ の *.html（<!--title:...--> <!--desc:...--> と本文）から作る。"""
import sys, os, re, html
site = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
idx = open(os.path.join(site, "index.html"), encoding="utf-8").read()
def block(name):
    m = re.search(r"(<!-- ===== %s .*?<!-- ===== /%s ===== -->)" % (name, name), idx, re.S)
    return m.group(1)
header, footer = block("HEADER"), block("FOOTER")
tpl = """<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{title}｜PHOTO REEL</title>
<meta name="description" content="{desc}">
<meta name="theme-color" content="#0d0c0b">
<link rel="canonical" href="https://photo-reel.rss7.net{path}">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<meta property="og:type" content="website">
<meta property="og:site_name" content="PHOTO REEL">
<meta property="og:title" content="{title}｜PHOTO REEL">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="https://photo-reel.rss7.net{path}">
<meta property="og:image" content="https://photo-reel.rss7.net/assets/brand/og.jpg">
<meta name="twitter:card" content="summary_large_image">
{robots}<link rel="stylesheet" href="/assets/css/style.css">
</head>
<body>
<a class="skip" href="#main">本文へスキップ</a>

{header}

<main id="main" class="page">
  <div class="wrap">
{body}
  </div>
</main>

{footer}

<script src="/assets/js/main.js" defer></script>
</body>
</html>
"""
pages_dir = os.path.join(here, "pages")
for fn in sorted(os.listdir(pages_dir)):
    src = open(os.path.join(pages_dir, fn), encoding="utf-8").read()
    meta = dict(re.findall(r"<!--(\w+):(.*?)-->", src))
    body = re.sub(r"<!--\w+:.*?-->\n?", "", src).rstrip()
    path = meta["path"]
    out = os.path.join(site, path.strip("/"), "index.html") if path.endswith("/") else os.path.join(site, path.strip("/"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    robots = '<meta name="robots" content="noindex">\n' if meta.get("noindex") == "1" else ""
    open(out, "w", encoding="utf-8").write(tpl.format(title=html.escape(meta["title"]), desc=html.escape(meta["desc"]),
        path=path, robots=robots, header=header, footer=footer, body=body))
    print("wrote", os.path.relpath(out, site))
