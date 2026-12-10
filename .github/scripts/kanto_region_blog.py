#!/usr/bin/env python3
"""Put the 「地域ブログ」 picture cards just before the footer of live Kanto spot and guide pages.

The Kanto Pages build (oosaka0123-sudo/kanto-surfer-ks) renders, on each of the nine spot
pages and nine guide pages, a block between <!-- ks-region-blog:start --> and
<!-- ks-region-blog:end --> right before <footer class="site-footer">: the newest posts of
that spot's region as picture cards. The live pages on Lolipop are not rebuilt from Pages,
so this script copies only that block from the newest successful build of current main
into the live pages, replacing an older copy. Run every hour after the blog sync, the
cards follow new posts.

Safety: only these 18 pages; nothing outside the block changes (proved per page); the block
must be plain markup (no script, no event handlers, links only to existing /blog/ pages);
fail closed on unexpected markup; backup, byte verification and restore on failure; no
remote deletes; shares the Kanto Lolipop lock.

Modes:
  --self-test     offline tests only
  --plan-public   read-only: newest build + live pages over HTTPS, print the plan
  (no argument)   publish over FTPS
"""
import re
import sys

import kanto_blog_sync as sync
import kanto_model_sync as model

SLUGS = model.SLUGS
PAGES = tuple(f"spots/{x}/index.html" for x in SLUGS) + tuple(f"guides/{x}/index.html" for x in SLUGS)
START = "<!-- ks-region-blog:start -->"
END = "<!-- ks-region-blog:end -->"
FOOTER = '<footer class="site-footer">'
CARD = 'class="ks-lb-card"'
BLOCK = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
MAX_BLOCK = 300_000
HREF = re.compile(r'\b(?:href|src|xlink:href|action|formaction)\s*=\s*"([^"]*)"', re.I)
POST_LINK = re.compile(r"/blog/(\d{4}-\d{2}-\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*)/")
OTHER_LINK = re.compile(r"/blog/(?:#(?:shonan|ibaraki|chiba-north|chiba-south))?")
need = sync.need


def allowed(rel):
    return rel in PAGES


def block_of(rel, html):
    """The single region block of a page, or None when the page has none."""
    found = BLOCK.findall(html)
    need(len(found) <= 1, f"{rel}: more than one region block")
    need(html.count(START) == len(found) and html.count(END) == len(found), f"{rel}: broken region block markers")
    return found[0] if found else None


def check_block(rel, block):
    """Validate a block from the build. Returns the post routes it links to."""
    need(len(block.encode("utf-8")) <= MAX_BLOCK, f"{rel}: region block too large")
    inner = block[len(START):-len(END)]
    need(START not in inner and END not in inner and FOOTER not in inner, f"{rel}: nested markers in block")
    low = inner.lower()
    for bad in ("<script", "<iframe", "<object", "<embed", "<form", "<image", "<foreignobject",
                "<link", "<meta", "<base", "javascript:", "data:", "@import", "url(http", "<title"):
        need(bad not in low, f"{rel}: region block contains {bad}")
    need(re.search(r"\son[a-z]+\s*=", low) is None, f"{rel}: region block has an event handler")
    posts = set()
    for url in HREF.findall(inner):
        m = POST_LINK.fullmatch(url)
        if m:
            posts.add(f"blog/{m.group(1)}/")
            continue
        need(OTHER_LINK.fullmatch(url) is not None, f"{rel}: unexpected link in region block: {url}")
    # The only absolute URL allowed is the SVG namespace.
    need(re.search(r"https?://", inner.replace("http://www.w3.org/2000/svg", "")) is None,
         f"{rel}: external URL in region block")
    return posts


def patch(rel, live_raw, block):
    """Return the live page with exactly `block` before its footer, and whether it changed."""
    live = live_raw.decode("utf-8")
    old = block_of(rel, live)
    base = live.replace(old, "", 1) if old is not None else live
    need(base.count(FOOTER) == 1, f"{rel}: expected exactly one site footer")
    new = base.replace(FOOTER, block + FOOTER, 1)
    # Proof: only the block differs.
    need(new.replace(block, "", 1) == base and block_of(rel, new) == block, f"{rel}: patch changed more than the block")
    return new.encode("utf-8"), new != live


def read_build_pages(run):
    pages = {}
    with model.source_artifact(run) as archive:
        for rel in PAGES:
            pages[rel] = model.extract_member(archive, rel)
    return pages


def plan(build, live, exists):
    """build/live: rel -> bytes. Returns (stage of changed pages, report lines)."""
    stage, report, routes = {}, [], set()
    blocks = {}
    for rel in PAGES:
        src = build[rel].decode("utf-8")
        block = block_of(rel, src)
        if block is None:
            raw = live.get(rel)
            ready = raw is not None and raw.decode("utf-8", "replace").count(FOOTER) == 1
            report.append(f"{rel}: build has no region block yet; left as is "
                          f"(live footer {'ready' if ready else 'NOT found'})")
            continue
        routes |= check_block(rel, block)
        blocks[rel] = block
    missing = sorted(r for r in routes if not exists(r))
    need(not missing, "Region cards link to posts missing on the live site: " + ", ".join(missing))
    for rel, block in blocks.items():
        raw = live[rel]
        need(raw is not None, "Live page missing: " + rel)
        new, changed = patch(rel, raw, block)
        cards = block.count(CARD)
        report.append(f"{rel}: {'update' if changed else 'current'} ({cards} cards)")
        if changed:
            stage[rel] = new
    return stage, report


def main():
    import test_kanto_region_blog
    test_kanto_region_blog.run()
    if sys.argv[1:] == ["--self-test"]:
        return
    need(model.TOKEN, "Action token required")
    run = sync.select_source()
    if run is None:
        print("::notice::No successful Pages build of the current Kanto main yet; nothing to do.")
        return
    print("Using Kanto Pages run", run["id"], "commit", run["head_sha"][:12])
    build = read_build_pages(run)
    if sys.argv[1:] == ["--plan-public"]:
        live = {rel: sync.public(rel, allowed) for rel in PAGES}
        stage, report = plan(build, live, sync.public_exists)
        print("\n".join(report))
        print(f"PLAN OK: {len(stage)} of {len(PAGES)} pages would change")
        return
    need(model.FTP_USER and model.FTP_PASSWORD, "FTPS secrets required")
    with sync.Store(allowed) as store:
        before = sync.snapshot(store, PAGES, lambda rel: sync.public(rel, allowed))
    stage, report = plan(build, before, sync.public_exists)
    print("\n".join(report))
    if not stage:
        print("PASS: region cards already current on all pages")
        return
    sync.transaction(lambda: sync.Store(allowed), lambda rel: sync.public(rel, allowed),
                     {rel: before[rel] for rel in stage}, stage)


if __name__ == "__main__":
    main()
