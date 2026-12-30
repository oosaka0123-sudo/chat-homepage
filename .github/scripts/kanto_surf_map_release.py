#!/usr/bin/env python3
"""Insert (or update) only the reviewed surf map block on the Kanto homepage.

Manual only, dry run by default (kanto-surf-map-release.yml). The block is taken from the exact
successful main Pages build of kanto-surfer-ks. Every other homepage byte is preserved.
"""
import os
from pathlib import Path
import re
import sys

import kanto_guide_release as g
import kanto_model_sync as m

PAGE = 'index.html'
START = b'<!-- KS-SURF-MAP:START -->'
END = b'<!-- KS-SURF-MAP:END -->'
ANCHOR = b'<!-- KS-MODEL:ranking:START -->'
HERO = b'<section class="beta-intro ko-full-hero" id="spots"'


def block(page):
    """The single map block with its markers, or None when the page has no map."""
    if START not in page and END not in page:
        return None
    g.need(page.count(START) == page.count(END) == 1 and page.index(START) < page.index(END), 'Broken surf map markers')
    return page[page.index(START):page.index(END) + len(END)]


def reviewed_block(source):
    new = block(source)
    g.need(new is not None, 'Source page has no surf map')
    slugs = re.findall(rb'<button type="button" data-point="([a-z-]+)"', new)
    g.need(sorted(slugs) == sorted(s.encode() for s in m.SLUGS), 'Surf map must have the nine spots')
    g.need(new.count(b'<style>') == new.count(b'</style>') == 1 and new.count(b'<script>') == new.count(b'</script>') == 1,
           'Unexpected surf map assets')
    g.need(not re.search(rb'https?://|<iframe|</main>|<h1|KS-MODEL|KS-RESEARCH|KS-HOME-REGION', new), 'Unexpected surf map content')
    g.need('地球地図日本 © 国土地理院'.encode() in new, 'Map data credit missing')
    return new


def patch(live, source):
    new = reviewed_block(source)
    g.need(live.count(HERO) == 1 and live.count(ANCHOR) == 1 and live.index(HERO) < live.index(ANCHOR), 'Unexpected homepage layout')
    old = block(live)
    if old is not None:
        g.need(live.index(HERO) < live.index(START) < live.index(ANCHOR), 'Existing surf map is misplaced')
        out = live.replace(old, new, 1)
        g.need(out.replace(new, old, 1) == live, 'Homepage preservation failed')
    else:
        out = live.replace(ANCHOR, new + b'\n' + ANCHOR, 1)
        g.need(out.replace(new + b'\n', b'', 1) == live, 'Homepage preservation failed')
    g.need(block(out) == new, 'Surf map verification failed')
    return out


def self_test():
    buttons = ''.join(f'<button type="button" data-point="{s}">' for s in m.SLUGS)
    good = START + ('<style></style>' + buttons + '地球地図日本 © 国土地理院<script></script>').encode() + END
    live = b'<main>' + HERO + b'>x</section>' + ANCHOR + b'keep</main>'
    source = live.replace(ANCHOR, good + ANCHOR)
    once = patch(live, source)
    assert once.replace(good + b'\n', b'') == live and patch(once, source) == once
    newer = source.replace(b'<style></style>', b'<style>a{}</style>')
    assert patch(once, newer) == once.replace(b'<style></style>', b'<style>a{}</style>')
    for bad_live, bad_source in [(live, live), (live, source.replace(b'"taito"', b'"other"')), (live, source.replace(END, b'')),
                                 (live, source.replace(b'<script></script>', b'<script src="https://x/"></script>')),
                                 (live.replace(ANCHOR, b''), source), (live + START, source), (good + live, source)]:
        try:
            patch(bad_live, bad_source)
        except RuntimeError:
            continue
        raise AssertionError('Unsafe surf map change accepted')
    print('PASS: surf map insert, update, idempotence, preservation and unsafe input rejection')


def main():
    self_test()
    if sys.argv[1:] == ['--self-test']:
        return
    sha, run_id = os.environ['SOURCE_SHA'], os.environ['SOURCE_RUN']
    g.need(m.TOKEN and m.FTP_USER and m.FTP_PASSWORD, 'Existing credentials unavailable')
    g.FILES = (PAGE,)
    g.GUIDES = ()
    source = g.source_for(run_id, sha, True)  # exact successful build of the current main
    with g.Store() as store:
        before = g.snapshot(store)
    stage = {PAGE: patch(before[PAGE], source[PAGE])}
    g.record(Path(os.environ['RUNNER_TEMP']) / 'kanto-surf-map', before, stage)
    print('PASS: homepage only; map block', len(reviewed_block(source[PAGE])), 'bytes; all other bytes preserved')
    if os.environ.get('PUBLISH') != 'true':
        print('DRY RUN: zero writes')
        return
    g.transaction(g.Store, g.public, before, stage,
                  lambda: g.need(m.api('commits/main')['sha'] == sha, 'Main moved during release'))
    print('PASS: public homepage verified')


if __name__ == '__main__':
    main()
