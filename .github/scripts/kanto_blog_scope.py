#!/usr/bin/env python3
"""Read-only Kanto publishing-scope preflight; does not approve or deploy."""
import argparse
import datetime
import re
import subprocess
import sys

COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
POST = re.compile(rb"blog/(\d{4}-\d{2}-\d{2})-[a-z0-9]+(?:-[a-z0-9]+)*/(?:index\.html|hero\.webp)")
REGULAR = b"100644"

def allowed_path(path):
    if path == b"blog/index.html":
        return True
    m = POST.fullmatch(path)
    if not m:
        return False
    try:
        datetime.date.fromisoformat(m[1].decode("ascii"))
        return True
    except ValueError:
        return False

def check(raw):
    if not raw or not raw.endswith(b"\0"):
        raise ValueError("No changes or incomplete git diff")
    entries = raw[:-1].split(b"\0")
    if len(entries) % 2:
        raise ValueError("Unexpected diff structure")
    seen = set()
    for header, path in zip(entries[::2], entries[1::2]):
        parts = header.split(b" ")
        if len(parts) != 5 or not parts[0].startswith(b":"):
            raise ValueError("Unexpected diff record")
        prior, current, _, _, status = parts
        if current != REGULAR or (prior, status) not in {
            (b":000000", b"A"), (b":100644", b"M")
        } or path in seen or not allowed_path(path):
            raise ValueError(f"Outside automatic blog scope: {path!r} ({status!r})")
        seen.add(path)
    return len(seen)

def audit(base, head, cwd=None):
    if not all(COMMIT.fullmatch(ref) for ref in (base, head)):
        raise ValueError("Use full lower-case commit IDs")
    # Refuse to rely on merge-base/three-dot semantics: reviewers must supply the
    # actual before/after trees they intend to publish and separately pin both.
    for ref in (base, head):
        kind = subprocess.check_output(["git", "cat-file", "-t", ref], cwd=cwd)
        if kind.strip() != b"commit":
            raise ValueError("Expected a commit object")
    raw = subprocess.check_output(
        ["git", "diff-tree", "-r", "--no-commit-id", "--raw", "-z",
         "--no-renames", base, head, "--"], cwd=cwd)
    return check(raw)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base")
    p.add_argument("head")
    a = p.parse_args()
    try:
        print(f"Blog-only path check PASS ({audit(a.base, a.head)} paths); not a release approval")
    except (ValueError, subprocess.CalledProcessError, OSError) as exc:
        print(f"Blog-only path check FAIL: {exc}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
