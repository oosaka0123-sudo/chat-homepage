#!/usr/bin/env python3
"""Put the page share controls of kanto-surfer-ks PR 130 on the existing live Kanto pages.

The Kanto Pages build renders, on 23 pages (home, nine spots, nine guides, about,
contact, privacy, app), a fine share mark in the header (after Instagram/Facebook),
a quiet 「SHARE」 row under the footer SNS links, and two head tags that load
/page-share.css and /page-share.js. The live pages on Lolipop are not rebuilt from
Pages, so this script copies exactly those three pieces from the same page of the
newest successful build of current main into the live page. Nothing else changes.

Safety:
- Only these 23 pages are read for writing or changed. No remote deletes.
- Fail closed (no page changes at all) unless the live /page-share.css and
  /page-share.js are byte-identical to the build's, and their hashes match the
  ?v= of the head tags. Without the new CSS, the new icons would render huge.
- Every block from the build is checked: no scripts, styles or handlers, only the
  X / LINE / Facebook share links for that page's own canonical URL.
- Per page proof: removing the share pieces gives the live page back exactly
  (an older single share button in the footer is replaced, as PR 130 did).
- Backup, FTPS and public byte verification, restore on failure, shared lock.

Modes:
  --self-test     offline tests only
  --plan-public   read-only: newest build + live pages over HTTPS, print the plan
  (no argument)   publish over FTPS
"""
import hashlib
import re
import sys
import urllib.parse

import kanto_blog_sync as sync
import kanto_model_sync as model

SLUGS = model.SLUGS
PAGES = (("index.html",)
         + tuple(f"spots/{x}/index.html" for x in SLUGS)
         + tuple(f"guides/{x}/index.html" for x in SLUGS)
         + ("about/index.html", "contact/index.html", "privacy/index.html", "app/index.html"))
ASSETS = ("page-share.css", "page-share.js")

TAGS = re.compile(r'<link rel="stylesheet" href="/page-share\.css\?v=([0-9a-f]{12})">'
                  r'<script defer src="/page-share\.js\?v=([0-9a-f]{12})"></script>')
ANY_TAG = re.compile(r'<link\b[^>]*\bhref="[^"]*page-share\.css[^"]*"[^>]*>'
                     r'|<script\b[^>]*\bsrc="[^"]*page-share\.js[^"]*"[^>]*></script>')
CANONICAL = re.compile(r'<link rel="canonical" href="([^"]+)">')
HEAD_NAV = re.compile(r'<nav class="sns-buttons"[^>]*>.*?</nav>', re.S)
FOOT_NAV = re.compile(r'<nav class="footer-sns"[^>]*>.*?</nav>', re.S)
HEAD_START = '<span class="ks-share-head">'
FOOT_BLOCK = re.compile(r'<div class="ks-share" role="group" aria-label="このページを共有">.*?'
                        r'<span class="ks-page-share-status" role="status" aria-live="polite"></span></div>', re.S)
OLD_BUTTON = re.compile(r'<button type="button" class="ks-page-share"[^>]*>.*?</button>'
                        r'<span class="ks-page-share-status" role="status" aria-live="polite"></span>', re.S)
OLD_LABEL = 'class="footer-sns" aria-label="SNSリンク・ページ共有"'
NEW_LABEL = 'class="footer-sns" aria-label="SNSリンク"'
ATTR = re.compile(r'\b(href|src|action|formaction|xlink:href|data-url)\s*=\s*"([^"]*)"', re.I)
MAX_BLOCK = 20_000
need = sync.need


def allowed(rel):
    return rel in PAGES


def allowed_asset(rel):
    return rel in ASSETS


def version(data):
    return hashlib.sha256(data).hexdigest()[:12]


def share_links(canonical):
    """The only external links a share block may hold (HTML-escaped, as the build writes them)."""
    u = urllib.parse.quote(canonical, safe="")
    return ("https://x.com/intent/post?text=", "&amp;url=" + u,
            "https://social-plugins.line.me/lineit/share?url=" + u,
            "https://www.facebook.com/sharer/sharer.php?u=" + u)


def check_block(rel, block, canonical, kind):
    need(len(block.encode("utf-8")) <= MAX_BLOCK, f"{rel}: {kind} share block too large")
    low = block.lower()
    for bad in ("<script", "<style", "<iframe", "<object", "<embed", "<form", "<img", "<link",
                "<nav", "<footer", "<header", "javascript:", "style=", "srcset"):
        need(bad not in low, f"{rel}: {kind} share block holds {bad}")
    need(re.search(r"\son[a-z]+\s*=", low) is None, f"{rel}: event handler in {kind} share block")
    x, x_url, line, fb = share_links(canonical)
    hrefs = ATTR.findall(block)
    need([k.lower() for k, _ in hrefs] == ["href", "href", "href", "data-url"],
         f"{rel}: unexpected links in {kind} share block")
    (_, hx), (_, hl), (_, hf), (_, du) = hrefs
    need(hx.startswith(x) and hx.endswith(x_url)
         and re.fullmatch(r"[A-Za-z0-9%._~-]*", hx[len(x):-len(x_url)]) is not None,
         f"{rel}: unexpected X share link")
    need(hl == line and hf == fb and du == canonical, f"{rel}: share links do not target this page")
    need(low.count("<a ") == 3 and block.count('class="ks-share-copy"') == 1,
         f"{rel}: expected three share links and one copy button")
    if kind == "header":
        need(block.startswith(HEAD_START) and block.endswith("</span></span></span>")
             and block.count('class="ks-share-toggle"') == 1 and block.count('id="ks-share-pop"') == 1
             and 'aria-controls="ks-share-pop"' in block and " hidden>" in block,
             f"{rel}: unexpected header share markup")
    else:
        need(FOOT_BLOCK.fullmatch(block) is not None and block.count('class="ks-share"') == 1,
             f"{rel}: unexpected footer share markup")


def one(pattern, text, what):
    found = list(pattern.finditer(text))
    need(len(found) == 1, f"expected one {what}, found {len(found)}")
    return found[0]


def head_end(text):
    need(text.count("</head>") == 1, "expected one </head>")
    return text.index("</head>")


def source_parts(rel, raw, assets):
    """(head tags, header block, footer block, canonical) of one built page, all checked."""
    text = raw.decode("utf-8")
    canonical = sync.BASE + sync.route(rel)
    need(one(CANONICAL, text, rel + " canonical").group(1) == canonical, f"{rel}: build canonical differs")
    tags = one(TAGS, text, rel + " share head tags")
    need(tags.end() <= head_end(text), f"{rel}: share tags outside head")
    need(len(ANY_TAG.findall(text)) == 2, f"{rel}: extra share tags in build")
    need(tags.group(1) == version(assets["page-share.css"]) and tags.group(2) == version(assets["page-share.js"]),
         f"{rel}: build tag versions do not match the build's share files")
    nav = one(HEAD_NAV, text, rel + " header SNS nav").group()
    need(nav.count(HEAD_START) == 1, f"{rel}: build header lacks share mark")
    head = nav[nav.index(HEAD_START):-len("</nav>")]
    check_block(rel, head, canonical, "header")
    fnav = one(FOOT_NAV, text, rel + " footer SNS nav")
    foot = FOOT_BLOCK.match(text, fnav.end())
    need(foot is not None, f"{rel}: build footer lacks SHARE row after SNS links")
    check_block(rel, foot.group(), canonical, "footer")
    need(text.count(HEAD_START) == 1 and len(FOOT_BLOCK.findall(text)) == 1
         and OLD_BUTTON.search(text) is None, f"{rel}: unexpected extra share markup in build")
    return tags.group(), head, foot.group(), canonical


def strip(rel, text):
    """The page with every share piece taken out (the part that must never change)."""
    he = head_end(text)
    text = ANY_TAG.sub("", text[:he]) + text[he:]
    nav = one(HEAD_NAV, text, rel + " header SNS nav")
    inner = nav.group()
    if HEAD_START in inner:
        need(inner.count(HEAD_START) == 1, f"{rel}: more than one header share mark")
        inner = inner[:inner.index(HEAD_START)] + "</nav>"
    text = text[:nav.start()] + inner + text[nav.end():]
    fnav = one(FOOT_NAV, text, rel + " footer SNS nav")
    inner = OLD_BUTTON.sub("", fnav.group()).replace(OLD_LABEL, NEW_LABEL)
    after = text[fnav.end():]
    old = FOOT_BLOCK.match(after)
    if old:
        after = after[old.end():]
    text = text[:fnav.start()] + inner + after
    # The independently reviewed LINE recruitment button hides while the share menu is open.
    # Its CSS references the share toggle but is not share markup. Exempt only the exact
    # approved style fragment(s), and only on the nine spot pages; keep original text for
    # byte-identical non-share comparison and continue rejecting every other reference.
    checked = text
    line_styles = re.findall(r'<style id="ks-line-float-style">[\s\S]*?</style>', text)
    if line_styles:
        need(rel in {f"spots/{slug}/index.html" for slug in SLUGS} and len(line_styles) == 1
             and text.count('id="ks-line-float-style"') == 1
             and text.index(line_styles[0]) + len(line_styles[0]) <= head_end(text),
             f"{rel}: unexpected LINE style placement/count")
        approved = {
            "b6000c5d139a4d50b244e7c3b937e0afbdbc233e7e8fb27416286d8269187e9d",
            "277de0fa533ad77ce9406860218ecc2e86c61f120d511e271277398a5e3b735e",
        }
        need(hashlib.sha256(line_styles[0].encode("utf-8")).hexdigest() in approved,
             f"{rel}: unapproved LINE style")
        checked = text.replace(line_styles[0], "", 1)
    need(HEAD_START not in text and FOOT_BLOCK.search(text) is None and OLD_BUTTON.search(text) is None
         and "ks-share" not in checked and "page-share" not in checked,
         f"{rel}: share markup outside the expected places")
    return text


def patch(rel, raw, parts):
    """Return (new bytes, list of changed places). Raises on unexpected markup."""
    need(allowed(rel), "Share path outside Kanto allowlist")
    need(raw is not None, "Missing live page: " + rel)
    tags, head, foot, canonical = parts
    page = raw.decode("utf-8")
    need(one(CANONICAL, page, rel + " canonical").group(1) == canonical, f"{rel}: live canonical differs")
    core = strip(rel, page)
    # Build the result from the stripped page: tags before </head>, mark at the end of the
    # header SNS nav, SHARE row right after the footer SNS nav.
    he = head_end(core)
    if core[:he].endswith("\n"):
        he -= 1  # the build writes the tags just before "\n</head>"
    text = core[:he] + tags + core[he:]
    nav = one(HEAD_NAV, text, rel + " header SNS nav")
    text = text[:nav.end() - len("</nav>")] + head + text[nav.end() - len("</nav>"):]
    fnav = one(FOOT_NAV, text, rel + " footer SNS nav")
    text = text[:fnav.end()] + foot + text[fnav.end():]
    # Proof: only share pieces differ, and each new piece is there exactly once.
    need(strip(rel, text) == core, f"{rel}: change outside share pieces")
    need(text.count(tags) == 1 and text.count(head) == 1 and text.count(foot) == 1
         and len(ANY_TAG.findall(text)) == 2, f"{rel}: share verification failed")
    result = text.encode("utf-8")
    notes = []
    if result == raw:
        return result, notes
    for label, piece, old_count in (("head tags", tags, len(ANY_TAG.findall(page[:head_end(page)]))),
                                    ("header mark", head, page.count(HEAD_START)),
                                    ("footer SHARE", foot, len(FOOT_BLOCK.findall(page)))):
        if piece not in page:
            notes.append(f"{label} {'replace' if old_count else 'add'}")
    if OLD_BUTTON.search(page):
        notes.append("old footer share button removed")
    if not notes:
        notes.append("share markup normalized")
    return result, notes


def assets_gate(build_assets, live_assets, tags):
    """No page may load share files that are missing or differ on the live site."""
    for rel in ASSETS:
        need(live_assets.get(rel) is not None, f"/{rel} is missing on the live site; no page changed")
        need(live_assets[rel] == build_assets[rel],
             f"/{rel} on the live site differs from the build; no page changed")
    m = TAGS.fullmatch(tags)
    need(m is not None and m.group(1) == version(live_assets["page-share.css"])
         and m.group(2) == version(live_assets["page-share.js"]), "Share file versions differ; no page changed")


def read_build(run):
    with model.source_artifact(run) as archive:
        assets = {rel: model.extract_member(archive, rel) for rel in ASSETS}
        for rel in ASSETS:
            need(assets[rel].startswith(b"/*") and b"\0" not in assets[rel], "Unexpected build share file " + rel)
            assets[rel].decode("utf-8")
        parts = {rel: source_parts(rel, model.extract_member(archive, rel), assets) for rel in PAGES}
    need(len({p[0] for p in parts.values()}) == 1, "Build pages load different share file versions")
    return assets, parts


def main():
    import test_kanto_share_sync
    test_kanto_share_sync.run()
    if sys.argv[1:] == ["--self-test"]:
        return
    need(model.TOKEN, "Action token required")
    run = sync.select_source()
    if run is None:
        print("::notice::No successful current-main Kanto Pages build; no share changes.")
        return
    print("Using Kanto Pages run", run["id"], "commit", run["head_sha"][:12])
    build_assets, parts = read_build(run)
    live_assets = {rel: sync.public(rel, allowed_asset) for rel in ASSETS}
    assets_gate(build_assets, live_assets, next(iter(parts.values()))[0])
    print("PASS: live /page-share.css and /page-share.js match the build")
    fetch = lambda rel: sync.public(rel, allowed)
    before = {rel: fetch(rel) for rel in PAGES}
    if sys.argv[1:] != ["--plan-public"] and any(patch(rel, before[rel], parts[rel])[0] != before[rel] for rel in PAGES):
        # Only open FTPS (slow) when a page still needs the controls; the backup comes from the server itself.
        need(model.FTP_USER and model.FTP_PASSWORD, "FTPS secrets required")
        with sync.Store(allowed) as store:
            before = sync.snapshot(store, PAGES, fetch)
    stage, places = {}, 0
    for rel in PAGES:
        stage[rel], notes = patch(rel, before[rel], parts[rel])
        print(f"{rel}: " + (", ".join(notes) if notes else "current"))
        places += len(notes)
    changed = {rel: raw for rel, raw in stage.items() if raw != before[rel]}
    print(f"Share plan: {len(changed)} of {len(PAGES)} Kanto pages change, {places} places")
    if sys.argv[1:] == ["--plan-public"]:
        return
    if changed:
        sync.transaction(lambda: sync.Store(allowed), fetch, {rel: before[rel] for rel in changed}, changed)
    for rel in PAGES:
        need(fetch(rel) == stage[rel], "Final public share verification failed: " + rel)
    print(f"PASS: share controls verified on all {len(PAGES)} public Kanto pages")


if __name__ == "__main__":
    main()
