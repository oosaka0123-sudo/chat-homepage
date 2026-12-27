#!/usr/bin/env python3
"""Guardrails for backup artifacts in public repositories.

Provides:
  1. check-dir: Validates a staging directory (and nested zip/tar archives)
     before actions/upload-artifact to prevent leaking server-side files,
     full-site dumps, or secrets.
  2. encrypt-backup: Archives and AES-256 GPG-encrypts a backup directory with
     round-trip verification and automatic plaintext cleanup.
  3. decrypt-backup: Safely decrypts and extracts a .tar.gpg backup archive
     with path-traversal protection.

Secret values are never printed in stdout or stderr.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Iterable, List, Sequence, Tuple

DEFAULT_MAX_TOTAL_BYTES = 50 * 1024 * 1024  # 50 MiB (blocks full-site dumps)
MIN_PASSPHRASE_LENGTH = 32

FORBIDDEN_EXTENSIONS = frozenset({
    ".php",
    ".phtml",
    ".phar",
    ".env",
    ".ini",
    ".conf",
    ".cfg",
    ".htaccess",
    ".htpasswd",
    ".sql",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".bak",
    ".backup",
    ".old",
    ".orig",
    ".log",
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
    ".crt",
    ".der",
})

FORBIDDEN_FILENAMES = frozenset({
    ".env",
    ".htaccess",
    ".htpasswd",
    "config.php",
    "wp-config.php",
    "users.php",
    "webhook.php",
    "cron_key.php",
    "state.php",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "service-account.json",
})

FORBIDDEN_PATH_SEGMENTS = (
    "admin",
    "secret",
    "secret_data",
    ".git",
    ".ssh",
)

TEXT_SCAN_EXTENSIONS = frozenset({
    ".html",
    ".htm",
    ".js",
    ".mjs",
    ".cjs",
    ".css",
    ".json",
    ".txt",
    ".xml",
    ".svg",
    ".yml",
    ".yaml",
    ".md",
    ".csv",
    ".php",
    ".env",
    ".sh",
    ".py",
})

# High-confidence secret patterns. Values are NEVER echoed on match.
SECRET_PATTERNS: Sequence[Tuple[str, re.Pattern[str]]] = (
    ("anthropic_api_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("github_pat", re.compile(r"\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----")),
    (
        "hardcoded_credential_assignment",
        re.compile(
            r"""(?i)\b(?:anthropic_api_key|claude_api_key|gemini_api_key|openai_api_key|channel_secret|channel_access_token|ftp_password|db_password|smtp_password)\b\s*['"]?\s*(?:=>|=|:)\s*['"][^'"\s]{12,}['"]"""
        ),
    ),
)

ARCHIVE_EXTENSIONS = (".zip", ".tar", ".tar.gz", ".tgz")


def _normalize_rel_path(rel_path: str) -> str:
    norm = rel_path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def check_path_safety(rel_path: str) -> List[str]:
    """Return a list of policy violations for a single relative file path."""
    violations: List[str] = []
    norm = _normalize_rel_path(rel_path)
    if not norm:
        return violations

    parts = [p.lower() for p in norm.split("/") if p]
    basename = parts[-1]

    if basename in FORBIDDEN_FILENAMES or basename.startswith(".env."):
        violations.append(f"forbidden filename: {norm}")

    for seg in parts[:-1]:
        if seg in FORBIDDEN_PATH_SEGMENTS:
            violations.append(f"forbidden directory segment '{seg}': {norm}")
            break

    # Check extension (also handles dotfiles like .htaccess)
    _, ext = os.path.splitext(basename)
    if ext in FORBIDDEN_EXTENSIONS:
        violations.append(f"forbidden extension '{ext}': {norm}")

    if "line/webhook" in norm.lower():
        violations.append(f"forbidden LINE webhook path: {norm}")

    return violations


# Public referrer-restricted Google Maps browser embed attributes intentionally
# rendered in public HTML pages (never server/Gemini API keys).
PUBLIC_HTML_MAPS_KEY_RE = re.compile(
    r"""(?:https://www\.google\.com/maps/embed/v1/[a-z]+\?[^"'\s<>]*\bkey=AIza[0-9A-Za-z_-]{35}|<script\s+id="guide-places-ui"\s+data-key="AIza[0-9A-Za-z_-]{35}")"""
)


def scan_bytes_for_secrets(rel_path: str, raw: bytes) -> List[str]:
    """Scan file bytes for high-confidence secrets without printing values."""
    norm = _normalize_rel_path(rel_path)
    _, ext = os.path.splitext(norm.lower())
    if ext and ext not in TEXT_SCAN_EXTENSIONS:
        return []
    if len(raw) > 5 * 1024 * 1024:
        return []

    is_html = ext in {".html", ".htm"}
    text = raw.decode("utf-8", errors="ignore")
    findings: List[str] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        scan_line = PUBLIC_HTML_MAPS_KEY_RE.sub("<PUBLIC_MAPS_EMBED_KEY>", line) if is_html else line
        for rule_name, pattern in SECRET_PATTERNS:
            if pattern.search(scan_line):
                findings.append(
                    f"secret pattern '{rule_name}' detected in {norm} (line {line_no})"
                )
    return findings


def _inspect_archive_bytes(
    archive_rel_path: str, raw: bytes, depth: int = 0
) -> Tuple[List[str], int]:
    """Inspect nested zip/tar archives recursively up to depth 2."""
    violations: List[str] = []
    total_unpacked = 0
    if depth > 2:
        return violations, total_unpacked

    lower = archive_rel_path.lower()
    if lower.endswith(".zip"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    inner = f"{archive_rel_path}!{info.filename}"
                    total_unpacked += info.file_size
                    violations.extend(check_path_safety(info.filename))
                    inner_bytes = zf.read(info.filename)
                    violations.extend(scan_bytes_for_secrets(inner, inner_bytes))
                    if info.filename.lower().endswith(ARCHIVE_EXTENSIONS):
                        sub_v, sub_sz = _inspect_archive_bytes(inner, inner_bytes, depth + 1)
                        violations.extend(sub_v)
                        total_unpacked += sub_sz
        except zipfile.BadZipFile:
            violations.append(f"unreadable zip archive: {archive_rel_path}")
    elif lower.endswith((".tar", ".tar.gz", ".tgz")):
        try:
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
                for member in tf.getmembers():
                    if not member.isfile():
                        continue
                    inner = f"{archive_rel_path}!{member.name}"
                    total_unpacked += member.size
                    violations.extend(check_path_safety(member.name))
                    fobj = tf.extractfile(member)
                    if fobj is not None:
                        inner_bytes = fobj.read()
                        violations.extend(scan_bytes_for_secrets(inner, inner_bytes))
                        if member.name.lower().endswith(ARCHIVE_EXTENSIONS):
                            sub_v, sub_sz = _inspect_archive_bytes(inner, inner_bytes, depth + 1)
                            violations.extend(sub_v)
                            total_unpacked += sub_sz
        except tarfile.TarError:
            violations.append(f"unreadable tar archive: {archive_rel_path}")

    return violations, total_unpacked


def check_directory(
    root_dir: Path,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> List[str]:
    """Validate all files under root_dir before public artifact upload."""
    violations: List[str] = []
    if not root_dir.exists():
        return [f"staging path does not exist: {root_dir}"]

    total_bytes = 0
    files: Iterable[Path]
    if root_dir.is_file():
        files = [root_dir]
        base = root_dir.parent
    else:
        files = sorted(p for p in root_dir.rglob("*") if p.is_file())
        base = root_dir

    for path in files:
        rel = _normalize_rel_path(str(path.relative_to(base)))
        size = path.stat().st_size
        total_bytes += size
        violations.extend(check_path_safety(rel))
        raw = path.read_bytes()
        violations.extend(scan_bytes_for_secrets(rel, raw))
        if rel.lower().endswith(ARCHIVE_EXTENSIONS):
            sub_v, sub_sz = _inspect_archive_bytes(rel, raw)
            violations.extend(sub_v)
            total_bytes += sub_sz

    if total_bytes > max_total_bytes:
        violations.append(
            f"total backup size ({total_bytes:,} bytes) exceeds limit ({max_total_bytes:,} bytes); full-site public backups are prohibited"
        )

    return violations


def _require_passphrase(env_var: str) -> str:
    passphrase = os.environ.get(env_var, "")
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(
            f"Environment variable {env_var} must be set to a random passphrase of at least {MIN_PASSPHRASE_LENGTH} characters."
        )
    return passphrase


def encrypt_backup(src_path: Path, out_gpg: Path, env_var: str = "BACKUP_ENCRYPTION_KEY") -> None:
    """Create a tar archive from src_path and AES-256 GPG-encrypt it with verification."""
    if not src_path.exists():
        raise FileNotFoundError(f"Source path does not exist: {src_path}")
    passphrase = _require_passphrase(env_var)

    old_umask = os.umask(0o077)
    try:
        out_gpg.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="ks-enc-backup-") as td:
            tar_path = Path(td) / "backup.tar"
            with tarfile.open(tar_path, "w") as tf:
                if src_path.is_file():
                    tf.add(src_path, arcname=src_path.name)
                else:
                    for item in sorted(src_path.rglob("*")):
                        tf.add(item, arcname=str(item.relative_to(src_path)))

            # Encrypt with AES-256 symmetric GPG
            subprocess.run(
                [
                    "gpg",
                    "--batch",
                    "--yes",
                    "--no-symkey-cache",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase-fd",
                    "0",
                    "--symmetric",
                    "--cipher-algo",
                    "AES256",
                    "--output",
                    str(out_gpg),
                    str(tar_path),
                ],
                input=(passphrase + "\n").encode("utf-8"),
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )

            # Round-trip decrypt verification
            dec_proc = subprocess.run(
                [
                    "gpg",
                    "--batch",
                    "--no-symkey-cache",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase-fd",
                    "0",
                    "--decrypt",
                    str(out_gpg),
                ],
                input=(passphrase + "\n").encode("utf-8"),
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            if dec_proc.stdout != tar_path.read_bytes():
                out_gpg.unlink(missing_ok=True)
                raise RuntimeError("Encrypted backup round-trip verification failed.")
    finally:
        os.umask(old_umask)


def decrypt_backup(src_gpg: Path, dest_dir: Path, env_var: str = "BACKUP_ENCRYPTION_KEY") -> None:
    """Decrypt a .tar.gpg archive into dest_dir with path-traversal protection."""
    if not src_gpg.is_file():
        raise FileNotFoundError(f"Encrypted archive does not exist: {src_gpg}")
    passphrase = _require_passphrase(env_var)

    old_umask = os.umask(0o077)
    try:
        dec_proc = subprocess.run(
            [
                "gpg",
                "--batch",
                "--no-symkey-cache",
                "--pinentry-mode",
                "loopback",
                "--passphrase-fd",
                "0",
                "--decrypt",
                str(src_gpg),
            ],
            input=(passphrase + "\n").encode("utf-8"),
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        dest_dir.mkdir(parents=True, exist_ok=True)
        resolved_dest = dest_dir.resolve()
        with tarfile.open(fileobj=io.BytesIO(dec_proc.stdout), mode="r:*") as tf:
            for member in tf.getmembers():
                target = (resolved_dest / member.name).resolve()
                if not str(target).startswith(str(resolved_dest) + os.sep) and target != resolved_dest:
                    raise ValueError(f"Refusing unsafe tar member path: {member.name}")
            tf.extractall(path=resolved_dest, filter="data")
    finally:
        os.umask(old_umask)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Public backup artifact security guard.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check-dir", help="Validate staging directory before artifact upload.")
    p_check.add_argument("path", type=Path, help="File or directory to inspect.")
    p_check.add_argument(
        "--max-mb",
        type=int,
        default=50,
        help="Maximum allowed total size in MiB (default: 50).",
    )

    p_enc = sub.add_parser("encrypt-backup", help="Archive and AES-256 GPG-encrypt a backup.")
    p_enc.add_argument("--src", type=Path, required=True, help="Source file or directory.")
    p_enc.add_argument("--out", type=Path, required=True, help="Output .tar.gpg path.")
    p_enc.add_argument(
        "--env-var",
        default="BACKUP_ENCRYPTION_KEY",
        help="Environment variable holding the encryption passphrase (min 32 chars).",
    )

    p_dec = sub.add_parser("decrypt-backup", help="Decrypt and extract a .tar.gpg backup.")
    p_dec.add_argument("--src", type=Path, required=True, help="Input .tar.gpg path.")
    p_dec.add_argument("--dest", type=Path, required=True, help="Destination directory.")
    p_dec.add_argument(
        "--env-var",
        default="BACKUP_ENCRYPTION_KEY",
        help="Environment variable holding the encryption passphrase.",
    )

    args = parser.parse_args(argv)

    if args.command == "check-dir":
        violations = check_directory(args.path, max_total_bytes=args.max_mb * 1024 * 1024)
        if violations:
            print("BACKUP GUARDRAIL FAILED:", file=sys.stderr)
            for v in violations:
                print(f"  - {v}", file=sys.stderr)
            return 1
        print(f"PASS: backup artifact staging check passed for {args.path}")
        return 0

    if args.command == "encrypt-backup":
        try:
            encrypt_backup(args.src, args.out, env_var=args.env_var)
        except Exception as exc:
            print(f"ENCRYPT BACKUP FAILED: {exc}", file=sys.stderr)
            return 1
        print(f"PASS: encrypted and verified backup written to {args.out}")
        return 0

    if args.command == "decrypt-backup":
        try:
            decrypt_backup(args.src, args.dest, env_var=args.env_var)
        except Exception as exc:
            print(f"DECRYPT BACKUP FAILED: {exc}", file=sys.stderr)
            return 1
        print(f"PASS: decrypted backup extracted to {args.dest}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
