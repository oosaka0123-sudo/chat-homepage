"""Pure, offline transforms for showing four more Kyushu pages in search: /blog/, /about/, /privacy/, /contact/.

Each page changes only in these ways: noindex,nofollow becomes index,follow (with a canonical link when it has none),
the preview footer and notice go, and the privacy page's 'during the preview' wording becomes 'on this site'.
robots.txt gains exact Allow lines for the four routes (and any asset they load that is not allowed yet);
sitemap.xml gains the four URLs just before the local blog's marked block. Everything else stays byte for byte.
"""
from html.parser import HTMLParser
import re
from urllib.parse import urljoin, urlsplit
import xml.etree.ElementTree as ET

ORIGIN = "https://kyushu.rss7.net"
PAGES = {"blog/index.html": "/blog/", "about/index.html": "/about/",
         "privacy/index.html": "/privacy/", "contact/index.html": "/contact/"}
ROBOTS = "robots.txt"
SITEMAP = "sitemap.xml"
ORDER = (*PAGES, SITEMAP, ROBOTS)  # robots.txt last: until then the old crawl rules still apply
OLD_META = '<meta name="robots" content="noindex,nofollow">'
NEW_META = '<meta name="robots" content="index,follow">'
FOOTER_OLD, FOOTER_NEW = "KYUSHU SURFER KS · 開発プレビュー", "KYUSHU SURFER KS"
NOTICE = "現在は開発プレビューです。"
PRIVACY_OLD = "開発プレビューではアクセス解析や問い合わせ情報の収集を行う機能を実装していません。"
PRIVACY_NEW = "このサイトではアクセス解析や問い合わせ情報の収集を行う機能を実装していません。"
TRACKERS = ("googletagmanager", "google-analytics", "gtag(", "clarity.ms", "fbq(")
ASSET = re.compile(r"/(?:assets|css|js|img|images)/[A-Za-z0-9_./-]+\.(?:css|js|mjs|png|jpg|jpeg|svg|webp|avif|woff|woff2|ico)(?:\?[A-Za-z0-9=&_.-]+)?")
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
BLOG_MARK = "<!--ks-local-blog-sitemap-->"


class Stop(Exception):
    pass


def check(ok, why):
    if not ok:
        raise Stop(why)


class Head(HTMLParser):
    def __init__(self, text, url):
        super().__init__(convert_charrefs=True)
        self.url, self.inhead, self.heads = url, False, 0
        self.robots, self.canonical, self.assets = [], [], set()
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attributes):
        a = {k: (v or "") for k, v in attributes}
        if tag == "head":
            self.inhead, self.heads = True, self.heads + 1
        if tag == "meta" and a.get("name", "").lower() in {"robots", "googlebot", "bingbot"}:
            self.robots.append(a.get("content", "").replace(" ", "").lower())
        if tag == "link":
            rel = set(a.get("rel", "").lower().split())
            if "canonical" in rel:
                self.canonical.append(a.get("href", ""))
            if rel & {"stylesheet", "preload", "modulepreload", "icon"}:
                self.asset(a.get("href", ""))
        if tag in {"script", "img", "source"}:
            self.asset(a.get("src", ""))

    def handle_endtag(self, tag):
        if tag == "head":
            self.inhead = False

    def asset(self, value):
        if not value:
            return
        u = urlsplit(urljoin(self.url, value))
        if u.scheme == "https" and u.netloc == "kyushu.rss7.net":
            path = u.path + ("?" + u.query if u.query else "")
            if ASSET.fullmatch(path) and ".." not in u.path.split("/") and "//" not in u.path:
                self.assets.add(path)


def is_open(raw, route):
    """True when the page already reads as a normal public page."""
    text = raw.decode("utf-8")
    h = Head(text, ORIGIN + route)
    return h.robots == ["index,follow"] and h.canonical == [ORIGIN + route] and "開発プレビュー" not in text


def open_page(raw, route):
    """Return (new bytes, same-site assets the page loads)."""
    url = ORIGIN + route
    text = raw.decode("utf-8")
    h = Head(text, url)
    check(h.heads == 1 and text.count("</head>") == 1, "Unexpected page layout: " + route)
    check(h.robots == ["noindex,nofollow"] and text.count(OLD_META) == 1, "Unexpected robots tag: " + route)
    check(h.canonical in ([], [url]), "Unexpected canonical link: " + route)
    lowered = text.lower()
    check(not any(t in lowered for t in TRACKERS), "Page loads an analytics script; privacy wording would be wrong: " + route)
    new_tag = NEW_META + ("" if h.canonical else '<link rel="canonical" href="' + url + '">')
    steps = [(OLD_META, new_tag)]
    for old, new in ((FOOTER_OLD, FOOTER_NEW), (NOTICE, ""), (PRIVACY_OLD, PRIVACY_NEW)):
        n = text.count(old)
        check(n <= 1, "Repeated preview wording: " + route)
        if n:
            steps.append((old, new))
    out = text
    for old, new in steps:
        out = out.replace(old, new, 1)
    check("開発プレビュー" not in out and "noindex" not in out, "Preview wording would remain: " + route)
    after = Head(out, url)
    check(after.robots == ["index,follow"] and after.canonical == [url], "Rewrite check failed: " + route)
    return out.encode("utf-8"), h.assets


def patch_robots(raw, assets):
    text = raw.decode("utf-8")
    end = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    rows = [l.rstrip("\r\n") for l in lines]
    check([r for r in rows if r.lower().startswith("user-agent:")] == ["User-agent: *"], "Unexpected user-agent layout")
    check("Disallow: /" in rows and sum(r.lower().startswith("disallow:") for r in rows) == 1,
          "robots.txt no longer blocks the rest of the site; leaving it alone")
    check(rows.count("Sitemap: " + ORIGIN + "/sitemap.xml") == 1, "robots.txt sitemap line changed")
    allowed = {r for r in rows if r.startswith("Allow: ")}
    wanted = ["Allow: " + p + "$" for p in PAGES.values()] + ["Allow: " + a + "$" for a in sorted(assets)]
    add = [w for w in wanted if w not in allowed]
    if not add:
        return raw
    # Insert after the last exact rule ending in '$' so the local blog's own line (placed before Sitemap) is untouched.
    exact = [i for i, r in enumerate(rows) if r.startswith("Allow: ") and r.endswith("$")]
    check(exact != [], "robots.txt has no exact allow list")
    at = exact[-1] + 1
    if at == len(lines) and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += end
    out = "".join(lines[:at] + [a + end for a in add] + lines[at:])
    kept = [l for l in out.splitlines(keepends=True) if l.rstrip("\r\n") not in add]
    check("".join(kept) in (text, text + end), "robots.txt addition would change other lines")
    return out.encode("utf-8")


def patch_sitemap(raw):
    text = raw.decode("utf-8")
    check(text.count("</urlset>") == 1 and text.count(BLOG_MARK) <= 1, "Unexpected sitemap layout")
    urls = [ORIGIN + r for r in PAGES.values()]
    present = [u for u in urls if "<loc>" + u + "</loc>" in text]
    if len(present) == len(urls):
        return raw
    check(present == [], "Sitemap already lists some of the four pages")
    block = "".join("<url><loc>" + u + "</loc></url>\n" for u in urls)
    at = text.index(BLOG_MARK) if BLOG_MARK in text else text.index("</urlset>")
    out = text[:at] + block + text[at:]
    check(out.replace(block, "", 1) == text, "Sitemap addition would change other lines")
    root = ET.fromstring(out.encode("utf-8"))
    locs = [e.find(NS + "loc").text for e in root]
    check(root.tag == NS + "urlset" and len(locs) == len(set(locs)), "Sitemap would hold duplicate URLs")
    return out.encode("utf-8")


def already_done(live):
    return (all(is_open(live[p], r) for p, r in PAGES.items())
            and all(("Allow: " + r + "$") in live[ROBOTS].decode("utf-8").splitlines() for r in PAGES.values())
            and all(("<loc>" + ORIGIN + r + "</loc>") in live[SITEMAP].decode("utf-8") for r in PAGES.values()))


def transform(live):
    out, assets = {}, set()
    for path, route in PAGES.items():
        out[path], found = open_page(live[path], route)
        assets |= found
    out[SITEMAP] = patch_sitemap(live[SITEMAP])
    out[ROBOTS] = patch_robots(live[ROBOTS], assets)
    return out
