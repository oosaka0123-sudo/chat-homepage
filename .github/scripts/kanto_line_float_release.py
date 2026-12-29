#!/usr/bin/env python3
"""Guarded nine-spot LINE floating button color release; no archive or unrelated transfer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

import kanto_guide_release as g
import kanto_model_sync as m

FILES = tuple(f"spots/{slug}/index.html" for slug in m.SLUGS)
assert len(FILES) == 9
STYLE = re.compile(rb'<style id="ks-line-float-style">[\s\S]*?</style>')
BUTTON = re.compile(rb'<a class="ks-line-float"[^>]*>[\s\S]*?</a>')
PINNED = (
    "277de0fa533ad77ce9406860218ecc2e86c61f120d511e271277398a5e3b735e",
    "c0de59d22c54dc1720a83cbbda09a330e6b06ab1cde5ee5a0fe01703a5f9899b",
)
PRIOR_STYLE_SHA = "b6000c5d139a4d50b244e7c3b937e0afbdbc233e7e8fb27416286d8269187e9d"
APPROVED_HEAD = "05fbc5d2c20fce41609b48ca92a99792cb4cd070"
# Existing FTPS/HTTPS helper, restricted to nine existing spot HTML files.
g.FILES = FILES
g.GUIDES = ()
g.ASSETS = ("line/index.html",)  # public read-only destination validation

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def require_page(raw, rel):
    g.need(rel in FILES, "Path outside nine-spot allowlist")
    g.need(raw.count(b"</head>") == raw.count(b"</body>") == 1, "Ambiguous HTML anchors: " + rel)
    g.need(b'data-forecast' in raw and b'id="daily-forecast"' in raw and
           ('href="'+m.TARGET+rel.removesuffix("index.html")+'"').encode() in raw,
           "Not expected spot forecast page: " + rel)

def fragments(source, rel):
    require_page(source, rel)
    matches = []
    for expr, sha in zip((STYLE, BUTTON), PINNED):
        found = expr.findall(source)
        g.need(len(found) == 1 and digest(found[0]) == sha, "Unapproved or duplicate fragment: " + rel)
        matches.append(found[0])
    g.need(b'href="/line/"' in matches[1] and b'target=' not in matches[1], "Unexpected destination")
    return tuple(matches)

def patch(raw, rel, parts, prior_style_sha=PRIOR_STYLE_SHA):
    require_page(raw, rel)
    style, button = parts
    old_style, old_button = STYLE.findall(raw), BUTTON.findall(raw)
    g.need(len(old_style) == 1 and old_button == [button] and
           raw.count(b'id="ks-line-float-style"') == raw.count(b'class="ks-line-float"') == 1,
           "Missing, duplicate or altered LINE float: " + rel)
    if old_style[0] == style:
        return raw
    g.need(digest(old_style[0]) == prior_style_sha, "Unapproved previous LINE style: " + rel)
    candidate = raw.replace(old_style[0], style, 1)
    g.need(candidate.replace(style, old_style[0], 1) == raw,
           "Unrelated HTML bytes changed: " + rel)
    return candidate

def plan(source, before):
    g.need(set(source) == set(before) == set(FILES), "Unexpected file scope")
    return {rel: patch(before[rel], rel, fragments(source[rel], rel)) for rel in FILES}

def plan_digest(before, stage, sha, run):
    manifest = {"source_sha": sha, "source_run": run,
                "files": [[p, digest(before[p]), digest(stage[p])] for p in FILES]}
    return digest(json.dumps(manifest, separators=(",", ":")).encode())

def destination():
    raw = g.public("line/index.html")
    g.need('関東のサーフィン仲間募集'.encode() in raw and
           b'href="https://kanto.rss7.net/line/"' in raw, "Recruitment destination unavailable")

def transaction(before, stage, gate, store_factory=g.Store, fetch=g.public):
    attempted = []
    try:
        with store_factory() as store:
            g.need(g.snapshot(store, fetch) == before, "Production changed after preflight")
            gate()
            for rel in FILES:
                if before[rel] == stage[rel]:
                    continue
                g.need(store.read(rel) == before[rel] and fetch(rel) == before[rel],
                       "Concurrent change before write: " + rel)
                attempted.append(rel)
                # All paths existed at snapshot; never intentionally create files or directories.
                made = []
                store.put(rel, stage[rel], made)
                g.need(not made and store.read(rel) == stage[rel] and fetch(rel) == stage[rel],
                       "Verification failed: " + rel)
            g.need(g.snapshot(store, fetch) == stage, "Final 9/9 verification failed")
        print("PASS: exact FTPS/HTTPS verification of all nine Kanto spot HTML files")
    except Exception:
        if attempted:
            try:
                with store_factory() as store:
                    for rel in reversed(attempted):
                        current = store.read(rel)
                        if current == before[rel]:
                            continue
                        if current != stage[rel]:
                            print("CRITICAL: unexpected concurrent content; not restoring " + rel, file=sys.stderr)
                            continue
                        store.put(rel, before[rel], [])
                    g.need(all(store.read(rel) == before[rel] and fetch(rel) == before[rel] for rel in attempted),
                           "Rollback verification failed")
                print("ROLLBACK: exact previously existing affected pages restored", file=sys.stderr)
            except Exception:
                print("CRITICAL: rollback incomplete; inspect affected Kanto HTML", file=sys.stderr)
        raise

def self_test():
    rel = FILES[0]
    previous = b'<style id="ks-line-float-style">.ks-line-float{background:#087b39}</style>'
    style = b'<style id="ks-line-float-style">.ks-line-float{background:#8bdd43}</style>'
    btn = b'<a class="ks-line-float" href="/line/">LINE</a>'
    before_html = ('<html><head><link rel="canonical" href="'+m.TARGET+rel.removesuffix("index.html")+'"></head>'
                   '<body><main data-forecast><div id="daily-forecast">keep</div></main></body></html>').encode()
    markup = before_html.replace(b"</head>", previous+b"</head>").replace(b"</body>",btn+b"</body>")
    stage = patch(markup, rel, (style, btn), digest(previous))
    assert stage.replace(style, previous, 1) == markup
    assert patch(stage, rel, (style, btn), digest(previous)) == stage
    for damaged in (before_html, markup.replace(btn,b''), markup.replace(previous,previous+previous),
                    markup.replace(previous,previous.replace(b'#087b39',b'#ff0000')), markup.replace(btn,btn.replace(b'/line/',b'/wrong/')),
                    stage.replace(btn,btn+btn), markup+b"</body>"):
        try:
            patch(damaged, rel, (style, btn), digest(previous))
        except RuntimeError:
            pass
        else:
            raise AssertionError("invalid previous LINE button accepted")
    try:
        patch(markup, "guides/taito/index.html", (style, btn), digest(previous))
    except RuntimeError:
        pass
    else:
        raise AssertionError("non-spot path accepted")
    before = {p: b"old"+p.encode() for p in FILES}
    staged = {p: b"new"+p.encode() for p in FILES}
    assert plan_digest(before, staged, "a", "1") != plan_digest(before, staged, "b", "1")
    state = dict(before)
    writes = []
    class FakeStore:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def read(self,p): return state[p]
        def put(self,p,raw,made):
            state[p] = raw
            writes.append(p)
            if raw == staged[p] and p == FILES[2]:
                raise RuntimeError("injected failure")
    try:
        transaction(before, staged, lambda: None, FakeStore, lambda p: state[p])
    except RuntimeError:
        assert state == before and set(writes) == set(FILES[:3])
    else:
        raise AssertionError("failure not raised")
    print("PASS: allowlist, exact old-to-new style only, unchanged button, idempotence, conflict stop, pinned manifest, rollback affected subset")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--local-check", type=Path)
    args = p.parse_args()
    if args.self_test:
        self_test()
        return
    if args.local_check:
        source = {rel: (args.local_check/rel).read_bytes() for rel in FILES}
        destination()
        before = {rel: g.public(rel) for rel in FILES}
        stage = plan(source, before)
        print("PASS: public HTTPS baseline + local approved build; exact scope", sum(before[p]!=stage[p] for p in FILES))
        return
    sha, run = os.environ["SOURCE_SHA"], os.environ["SOURCE_RUN"]
    publish = os.environ["PUBLISH"] == "true"
    g.need(re.fullmatch(r"[0-9a-f]{40}", sha) and re.fullmatch(r"[1-9][0-9]{5,19}", run), "Invalid source")
    g.need(m.TOKEN and m.FTP_USER and m.FTP_PASSWORD, "Existing credentials unavailable")
    def gate():
        pr = m.api("pulls/204")
        g.need(pr["merged"] and pr["base"]["ref"] == "main" and pr["head"]["sha"] == APPROVED_HEAD,
               "Approved Kanto PR #204 not merged at reviewed head")
        g.need(m.api("commits/main")["sha"] == sha, "Kanto main advanced; refresh source and preflight")
        merged = pr["merge_commit_sha"]
        if merged != sha:
            cmp = m.api("compare/"+merged+"..."+sha)
            g.need(cmp["status"] == "ahead" and cmp["behind_by"] == 0 and cmp["merge_base_commit"]["sha"] == merged,
                   "Source is not descendant of approved merge")
    gate()
    source = g.source_for(run, sha, True)
    destination()
    with g.Store() as store:
        before = g.snapshot(store)
    stage = plan(source, before)
    expected = plan_digest(before, stage, sha, run)
    report = ["Nine spot HTML only", "", "| Path | Before SHA-256 | After SHA-256 |", "|---|---|---|"]
    report += [f"| {rel} | {digest(before[rel])} | {digest(stage[rel])} |" for rel in FILES]
    report += ["", "plan_digest: `"+expected+"`", ""]
    print("\n".join(report))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as out:
            out.write("\n".join(report)+"\n")
    if not publish:
        print("DRY RUN: 9 paths verified; zero writes; no backup artifact")
        return
    g.need(os.environ.get("PLAN_DIGEST") == expected, "Preflight digest changed; zero writes")
    transaction(before, stage, gate)

if __name__ == "__main__":
    main()
