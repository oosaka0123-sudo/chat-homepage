"""Restore reviewed guide-card changes only, never replace full live HTML."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re

import kanto_guide_release as g
import kanto_model_sync as m

FILES = tuple(f"guides/{slug}/index.html" for slug in m.SLUGS)
g.FILES, g.GUIDES, g.ASSETS = FILES, (), ()
MANIFEST = json.loads(Path(__file__).with_name("kanto_guide_card_repair_manifest.json").read_text())
PATTERN = re.compile(rb'<section class="ks-guide-section" id="([^"]+)"[^>]*>.*?</section>', re.S)
ALLOWED = {"sightseeing", "roadside", "food_stay", "sources", "swell", "caution", "course", "access", "parking", "faq"}
assert set(MANIFEST) == set(FILES) and all(set(s) <= ALLOWED for s in MANIFEST.values())

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def sections(raw):
    results = {}
    for match in PATTERN.finditer(raw):
        key = match.group(1).decode("ascii")
        g.need(key not in results, "Duplicate guide section")
        results[key] = match.group()
    return results

def patch(old, source, pins):
    before, after = sections(old), sections(source)
    g.need(before.keys() == after.keys(), "Guide sections differ; review required")
    candidate = old
    replacements = []
    for key, (old_sha, new_sha) in pins.items():
        a, b = before[key], after[key]
        g.need(sha(b) == new_sha and sha(a) in (old_sha, new_sha), "Unreviewed guide section change: " + key)
        if a != b:
            g.need(candidate.count(a) == 1, "Ambiguous guide section: " + key)
            candidate = candidate.replace(a, b, 1)
            replacements.append((a, b))
    restored = candidate
    for a, b in reversed(replacements):
        g.need(restored.count(b) == 1, "Ambiguous guide verification")
        restored = restored.replace(b, a, 1)
    g.need(restored == old, "Unexpected bytes changed outside reviewed sections")
    return candidate

def plan(before, source):
    g.need(set(before) == set(source) == set(FILES), "Wrong file scope")
    stage = {}
    for rel in FILES:
        canonical = (m.TARGET + rel.removesuffix("index.html")).encode()
        g.need(canonical in before[rel] and canonical in source[rel], "Unexpected guide page: " + rel)
        stage[rel] = patch(before[rel], source[rel], MANIFEST[rel])
    return stage

def plan_digest(before, stage, source_sha, run):
    return sha(json.dumps([source_sha, run, [[p,sha(before[p]),sha(stage[p])] for p in FILES]], separators=(",",":")).encode())

def self_test():
    old = b'<header>keep</header><section class="ks-guide-section" id="sightseeing">old</section><footer>keep</footer>'
    new = old.replace(b'>old<', b'>new<')
    a, b = sections(old)["sightseeing"], sections(new)["sightseeing"]
    pins = {"sightseeing": [sha(a),sha(b)]}
    assert patch(old,new,pins) == new
    assert patch(new,new,pins) == new
    for bad in (old.replace(b'>old<',b'>unknown<'), old+b, old.replace(a,b'')):
        try:
            patch(bad,new,pins)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Unexpected changed section accepted")
    assert patch(old.replace(b'<header>keep',b'<header>production-only'),new,pins).startswith(b'<header>production-only')
    print("PASS: exact old/new pins, conflict stop, idempotence, unrelated bytes preserved")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--local-check",type=Path)
    args=p.parse_args()
    if args.self_test:
        self_test()
        return
    if args.local_check:
        before={r:(args.local_check/"live"/r).read_bytes() for r in FILES}
        source={r:(args.local_check/"source"/r).read_bytes() for r in FILES}
        stage=plan(before,source)
        for r in FILES:
            f=args.local_check/"candidate"/r
            f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(stage[r])
        print("PASS: exact 9 guide HTML and 32 reviewed sections; preserved all other bytes")
        return
    source_sha,run=os.environ["SOURCE_SHA"],os.environ["SOURCE_RUN"]
    g.need(re.fullmatch(r"[0-9a-f]{40}",source_sha) and re.fullmatch(r"[1-9][0-9]{5,19}",run), "Invalid source")
    g.need(m.TOKEN and m.FTP_USER and m.FTP_PASSWORD,"Existing credentials unavailable")
    def gate():
        g.need(m.api("pulls/144")["merged"] and m.api("commits/main")["sha"]==source_sha,"Unapproved or stale source main")
    gate()
    source=g.source_for(run,source_sha,True)
    with g.Store() as store:
        before=g.snapshot(store)
    stage=plan(before,source)
    digest=plan_digest(before,stage,source_sha,run)
    report=["Guide card reconciliation: 9 HTML / 32 sections only", "| Path | Before | After |","|---|---|---|"]
    report += [f"| {r} | {sha(before[r])} | {sha(stage[r])} |" for r in FILES]
    report += [f"plan_digest: `{digest}`"]
    print("\n".join(report))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as out:out.write("\n".join(report)+"\n")
    if os.environ["PUBLISH"]!="true":
        print("DRY RUN: nine existing guide paths, zero writes, no backup artifact")
        return
    g.need(os.environ.get("PLAN_DIGEST")==digest,"Preflight digest changed; zero writes")
    g.transaction(g.Store,g.public,before,stage,gate)
    print("PASS: exact 9 guide HTML public/FTPS verification")

if __name__=="__main__":
    main()
