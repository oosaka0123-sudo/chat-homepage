#!/usr/bin/env python3
"""CI guardrail auditor for GitHub Actions workflows and repository scripts.

Enforces public-repository backup safety rules without impacting existing
scheduled auto-update workflows:
  1. Prohibits full-site production mirror + actions/upload-artifact.
  2. Prohibits unencrypted actions/upload-artifact of server-side / sensitive
     files (.php, .env, .htaccess, admin/, secret/, config.php, etc.).
  3. Scans workflows and scripts for high-confidence hardcoded secret literals
     (never prints secret values).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import List, Sequence

from backup_artifact_guard import SECRET_PATTERNS

# Detects lftp mirror targeting whole site roots (/kansai, /nami, /kanto, /okinawa, /kyushu, /tohoku, /chat, /, or $FTP_SERVER_DIR)
FULL_SITE_MIRROR_RE = re.compile(
    r"""(?i)\bmirror\b[^\n]*(?:["']/(?:kansai|nami|kanto|okinawa|kyushu|tohoku|chat)?["']|\s/(?:kansai|nami|kanto|okinawa|kyushu|tohoku|chat)(?:\s|$)|["']?\$FTP_SERVER_DIR["']?|\$\{?ROOT\}?["']?\s)"""
)

UPLOAD_ARTIFACT_RE = re.compile(r"uses:\s*actions/upload-artifact@", re.IGNORECASE)

SENSITIVE_UPLOAD_PATH_RE = re.compile(
    r"""(?i)(?:\.php\b|\.phtml\b|\.env\b|\.htaccess\b|\.htpasswd\b|\.sql\b|\.log\b|\.pem\b|\.key\b|config\.php|users\.php|webhook\.php|(?:^|/)admin/|(?:^|/)secret/)"""
)

ENCRYPTED_SUFFIX_RE = re.compile(r"(?i)\.(?:gpg|age|enc)\s*$")


def _extract_upload_artifact_paths(workflow_text: str) -> List[tuple[int, str]]:
    """Extract (line_number, path_value) entries inside actions/upload-artifact steps."""
    lines = workflow_text.splitlines()
    results: List[tuple[int, str]] = []
    in_upload_block = False
    in_path_multiline = False
    upload_indent = 0
    path_indent = 0

    for idx, line in enumerate(lines, 1):
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))

        if UPLOAD_ARTIFACT_RE.search(line):
            in_upload_block = True
            in_path_multiline = False
            upload_indent = indent
            continue

        if in_upload_block:
            # New step starts when we see '- ' at <= upload_indent
            if stripped.startswith("- ") and indent <= upload_indent:
                in_upload_block = False
                in_path_multiline = False
                continue
            if not stripped or stripped.startswith("#"):
                continue

            if in_path_multiline:
                if indent > path_indent:
                    results.append((idx, stripped))
                    continue
                in_path_multiline = False

            m = re.match(r"^path:\s*(.*)$", stripped)
            if m:
                val = m.group(1).strip()
                if val in ("|", ">", "|-", ">-"):
                    in_path_multiline = True
                    path_indent = indent
                elif val:
                    results.append((idx, val))

    return results


def _has_unfiltered_full_site_mirror(workflow_text: str) -> bool:
    for line in workflow_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if not re.search(r"(?i)\bmirror\b", stripped):
            continue
        # Reverse upload (mirror -R / --reverse) is not a production download backup
        if re.search(r"(?i)\bmirror\b[^\n]*(?:\s-R\b|\s--reverse\b)", stripped):
            continue
        # Narrowly scoped --include-glob mirrors are not full-site dumps
        if "--include-glob" in stripped:
            continue
        if FULL_SITE_MIRROR_RE.search(stripped):
            return True
    return False


def audit_workflow_file(path: Path, repo_root: Path) -> List[str]:
    """Audit a single GitHub Actions workflow file."""
    violations: List[str] = []
    rel = str(path.relative_to(repo_root))
    text = path.read_text(encoding="utf-8", errors="replace")

    has_upload = bool(UPLOAD_ARTIFACT_RE.search(text))

    # Rule 1: Prohibit unfiltered full-site lftp mirror download combined with upload-artifact
    if has_upload and _has_unfiltered_full_site_mirror(text):
        violations.append(
            f"[FULL_SITE_PUBLIC_BACKUP] {rel}: combines full-site lftp mirror with actions/upload-artifact"
        )

    # Rule 2: Prohibit unencrypted upload-artifact of sensitive paths/extensions
    if has_upload:
        for line_no, upload_path in _extract_upload_artifact_paths(text):
            if SENSITIVE_UPLOAD_PATH_RE.search(upload_path) and not ENCRYPTED_SUFFIX_RE.search(upload_path):
                violations.append(
                    f"[UNENCRYPTED_SENSITIVE_ARTIFACT] {rel}:{line_no}: upload-artifact path '{upload_path}' targets a sensitive file/dir without encryption (.gpg/.age/.enc)"
                )

    # Rule 3: Scan workflow file for high-confidence hardcoded secret literals
    for line_no, line in enumerate(text.splitlines(), 1):
        for rule_name, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                violations.append(
                    f"[HARDCODED_SECRET] {rel}:{line_no}: matched rule '{rule_name}'"
                )

    # Rule 4: Workflows using encrypt-backup must fail-closed when the key is missing
    if "backup_artifact_guard.py encrypt-backup" in text:
        if "encrypted=false" in text:
            violations.append(
                f"[NON_FAIL_CLOSED_ENCRYPTION] {rel}: must fail-closed (exit 1) when backup encryption key is unset instead of skipping"
            )

    return violations


def audit_script_file(path: Path, repo_root: Path) -> List[str]:
    """Scan a script file for high-confidence hardcoded secret literals."""
    violations: List[str] = []
    rel = str(path.relative_to(repo_root))
    # Skip unit test files that intentionally contain synthetic test tokens
    name_lower = path.name.lower()
    if name_lower.startswith("test_") or ".test." in name_lower:
        return violations

    text = path.read_text(encoding="utf-8", errors="replace")
    for line_no, line in enumerate(text.splitlines(), 1):
        for rule_name, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                violations.append(
                    f"[HARDCODED_SECRET] {rel}:{line_no}: matched rule '{rule_name}'"
                )
    return violations


def audit_repository(repo_root: Path) -> List[str]:
    """Audit all workflows and scripts in repo_root."""
    violations: List[str] = []

    wf_dir = repo_root / ".github" / "workflows"
    if wf_dir.is_dir():
        for wf in sorted(wf_dir.glob("*.y*ml")):
            violations.extend(audit_workflow_file(wf, repo_root))

    scripts_dir = repo_root / "scripts"
    if scripts_dir.is_dir():
        for sc in sorted(scripts_dir.rglob("*")):
            if sc.is_file() and sc.suffix.lower() in {".py", ".sh", ".js", ".cjs", ".mjs", ".php"}:
                violations.extend(audit_script_file(sc, repo_root))

    return violations


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit repository workflows/scripts for public backup risks.")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root directory (default: parent of scripts/).",
    )
    args = parser.parse_args(argv)

    violations = audit_repository(args.repo_root.resolve())
    if violations:
        print("PUBLIC BACKUP GUARDRAIL AUDIT FAILED:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return 1

    print(f"PASS: public backup guardrail audit passed ({args.repo_root.resolve()})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
