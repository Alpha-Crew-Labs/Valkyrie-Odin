#!/usr/bin/env python3
"""Fail CI when unsafe files are tracked in this public repository.

It checks every tracked file, and with --range BASE..HEAD also every file added or changed in any commit of that
range (a file added and removed again inside a pull request stays public after the merge).

  A. secrets anywhere: .env files (except .env.example), key files, key memos, share bundles "with key"
  B. vendor, DRM and third-party material: Bloomberg raw data, DRM-locked documents, third-party internal material,
     a logo inside a page
  C. archives (.zip .7z .rar)
  D. prototype/valkyrie-v4/fx/: default deny, only what fx/allowlist.json lists may be tracked, and never what FX_DENY
     lists (allowlist.json cannot widen that). Patterns match like pathlib globs: '*' stays inside one folder.
  E. content: key-shaped strings in text files; Windows user paths inside data files; public pages that carry a source
     whose raw data may not be redistributed
  F. size: fail above 25 MB per file, warn above 5 MB

Path-focused and conservative. It is not a replacement for GitHub secret scanning or company security controls.
Stdlib only.

  python scripts/public_repo_guard.py
  python scripts/public_repo_guard.py --range <base_sha>..<head_sha>
  python scripts/public_repo_guard.py --untracked      # before a commit: also what `git add -A` would add
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parent.parent

FORBIDDEN_EXACT = {
    ".env",
    ".env.local",
    ".env.production",
    ".streamlit/secrets.toml",
}

FORBIDDEN_PREFIXES = (
    "data/internal/",
    "data/private/",
    "confidential/",
    "internal-data/",
    "secrets/",
)

FORBIDDEN_BASENAMES = {
    "secrets.toml",
    "credentials.json",
    "service-account.json",
    "id_rsa",
    "id_ed25519",
    "ecos_key.cfg",
    "naver_key.cfg",
}

SUSPICIOUS_SUFFIXES = (
    ".pem",
    ".p12",
    ".pfx",
    ".key",
)

ARCHIVE_SUFFIXES = (".zip", ".7z", ".rar")
VENDOR_NAME_MARKERS = ("bloomberg", "블룸버그", "환율raw", "bbg")      # lowercase basename contains
THIRD_PARTY_SEGMENTS = ("팀장님 자료", "data_cache/bbg/")              # path contains
DRM_HEADER = b"SCDSA"                                                 # header of an encrypted (DRM-locked) document
LOGO_MARKER = 'aria-label="한화자산운용"'                              # logo markup that must not ship inside a page

FX_ROOT = "prototype/valkyrie-v4/fx/"
FX_ALLOWLIST = FX_ROOT + "allowlist.json"
# Never public under fx/, whatever allowlist.json says (relative to fx/): caches whose terms forbid or do not confirm
# redistribution, ECOS tables compiled by the Korea Exchange (802Y001), the original page / fonts / outputs, owner-PC
# launchers and share bundles, research folders, and tests that need the private template.
FX_DENY = (
    "*/data_cache/yahoo/**", "*/data_cache/smbs/**", "*/data_cache/seibro/**", "*/data_cache/freesis/**",
    "*/data_cache/tradedata/**", "*/data_cache/bbg/**", "*/data_cache/ecos/802Y001*",
    "*/template/**", "*/fonts/**", "*/outputs/**", "*/dist/**", "*/research/**", "fx_teamlead/tests/**",
    "**/*.bat", "**/make_share.py", "**/register_weekly_task.ps1",
)
# Public pages that must not carry a source whose raw data may not be redistributed (the report is built without
# those panels: pipeline/collect_fx.py with FX_PUBLIC_REPORT=1).
PAGE_BANS = {"prototype/valkyrie-v4/web/fx/report.html": ("smbs.biz", "서울외국환중개")}

SIZE_FAIL = 25 * 1024 * 1024
SIZE_WARN = 5 * 1024 * 1024
TEXT_SCAN_MAX = SIZE_FAIL           # every text file below the size limit is scanned in full
BINARY_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".parquet", ".woff", ".woff2", ".ttf",
                   ".otf", ".mp3", ".mp4", ".wav", ".xlsx", ".xls", ".docx", ".pptx")

CONTENT_RULES = (
    (re.compile(r"/api/[A-Za-z]+/[0-9A-Za-z]{16,}/"), "ECOS-style API key in a URL path"),
    (re.compile(r"api_key=[0-9a-f]{32}"), "FRED-style api_key value"),
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{12,}"), "Anthropic API key"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{20,}"), "GitHub token"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key id"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key block"),
)
USER_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+", re.I)
DATA_FILE_ROOTS = ("prototype/valkyrie-v4/data/", FX_ROOT)
DATA_SUFFIXES = (".json", ".csv")


def git(*args: str, binary: bool = False):
    out = subprocess.run(["git", *args], cwd=REPO, check=True, capture_output=True)
    return out.stdout if binary else out.stdout.decode("utf-8", "replace")


def tracked_files(untracked: bool = False) -> list[str]:
    """git ls-files; with untracked=True also every file `git add -A` would add (a local pre-commit check)."""
    args = ["ls-files", "-z"] + (["--cached", "--others", "--exclude-standard"] if untracked else [])
    return sorted({line.strip() for line in git(*args).split("\0") if line.strip()})


def _glob_rx(pattern: str) -> re.Pattern:
    """pathlib-style glob as a full-match regex: '*' and '?' stay inside one folder, '**' crosses folders (this is how
    fx/sync_from_owner.py's Path.glob reads the same patterns, so the guard never allows more than the sync copies)."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def glob_match(path: str, pattern: str) -> bool:
    return _glob_rx(pattern).match(path) is not None


def fx_patterns() -> list[str]:
    """Allowed paths under fx/, from fx/allowlist.json (the guard's deny rules above, FX_DENY included, still apply)."""
    f = REPO / FX_ALLOWLIST
    if not f.is_file():
        return []
    doc = json.loads(f.read_text(encoding="utf-8"))
    pats = [FX_ROOT + p for p in doc.get("repo_owned", [])]
    for name, proj in (doc.get("projects") or {}).items():
        for group in ("code", "inputs", "data"):
            pats += [f"{FX_ROOT}{name}/{p}" for p in proj.get(group, [])]
        pats += [f"{FX_ROOT}{name}/{p}" for p in proj.get("repo_owned", [])]
    return pats


def reason(path: str, fx_allowed: list[str] | None = None) -> str | None:
    normalized = path.replace("\\", "/")
    p = PurePosixPath(normalized)
    name = p.name.lower()

    if normalized in FORBIDDEN_EXACT:
        return "forbidden secret/config file"
    if (name == ".env" or name.startswith(".env.")) and name != ".env.example":
        return "environment file (keys) — only .env.example may be tracked"
    if normalized.startswith(FORBIDDEN_PREFIXES):
        return "forbidden public-repo data path"
    if name in FORBIDDEN_BASENAMES or name.endswith("_key.cfg"):
        return "credential/secret-like filename"
    if name.endswith("api.txt"):
        return "API key memo file"
    if "withkey" in name:
        return "share bundle that carries a key"
    if normalized.lower().endswith(SUSPICIOUS_SUFFIXES):
        return "private key/certificate-like file"
    if any(m in name for m in VENDOR_NAME_MARKERS):
        return "vendor raw data (Bloomberg) or a DRM-locked document"
    if any(s in normalized for s in THIRD_PARTY_SEGMENTS):
        return "third-party internal material / vendor cache"
    if name.endswith(ARCHIVE_SUFFIXES):
        return "archive (contents cannot be checked)"
    if normalized.startswith(FX_ROOT):
        rel = normalized[len(FX_ROOT):]
        if any(glob_match(rel, pat) for pat in FX_DENY):
            return "never public under fx/ (fixed deny list in scripts/public_repo_guard.py: FX_DENY)"
        pats = fx_patterns() if fx_allowed is None else fx_allowed
        if not any(glob_match(normalized, pat) for pat in pats):
            return "not listed in prototype/valkyrie-v4/fx/allowlist.json (default deny under fx/)"
    return None


def content_reason(path: str, data: bytes) -> tuple[str | None, str | None]:
    """(failure, warning) for one file's bytes."""
    normalized = path.replace("\\", "/")
    low = normalized.lower()
    if data[:5] == DRM_HEADER:
        return "DRM-locked document (encrypted container header)", None
    if len(data) > SIZE_FAIL:
        return f"file larger than {SIZE_FAIL // 1024 // 1024} MB", None
    warn = f"large file ({len(data) / 1024 / 1024:.1f} MB)" if len(data) > SIZE_WARN else None
    if low.endswith(BINARY_SUFFIXES) or len(data) > TEXT_SCAN_MAX or b"\0" in data[:8000]:
        return None, warn
    text = data.decode("utf-8", "ignore")
    if low.endswith((".html", ".htm", ".svg")) and LOGO_MARKER in text:
        return "logo markup inside a page", warn
    for rx, why in CONTENT_RULES:
        m = rx.search(text)
        if m:
            line = text.count("\n", 0, m.start()) + 1
            return f"{why} (line {line})", warn
    if low.endswith(DATA_SUFFIXES) and normalized.startswith(DATA_FILE_ROOTS):
        m = USER_PATH.search(text)
        if m:
            return f"local Windows user path inside a data file (line {text.count(chr(10), 0, m.start()) + 1})", warn
    return None, warn


def page_reason(path: str, data: bytes) -> str | None:
    """A public page (PAGE_BANS) that names a source whose raw data may not be redistributed."""
    bans = PAGE_BANS.get(path.replace("\\", "/"))
    if not bans:
        return None
    text = data.decode("utf-8", "ignore")
    hit = [b for b in bans if b in text]
    return f"public page carries a non-redistributable source ({', '.join(hit)})" if hit else None


def check_tracked(fx_allowed: list[str], untracked: bool = False) -> tuple[list, list]:
    bad, warns = [], []
    for path in tracked_files(untracked):
        why = reason(path, fx_allowed)
        if why:
            bad.append((path, why))
            continue
        f = REPO / path
        if not f.is_file():
            continue
        data = f.read_bytes()
        why, warn = content_reason(path, data)
        why = why or page_reason(path, data)
        if why:
            bad.append((path, why))
        if warn:
            warns.append((path, warn))
    return bad, warns


def check_range(rng: str, fx_allowed: list[str]) -> list:
    """Every file added or changed in any commit of BASE..HEAD, read from that commit's blob (-m: a merge commit is
    compared with each parent, so a conflict resolution is scanned too)."""
    bad, seen = [], set()
    for commit in git("rev-list", rng).split():
        for row in git("diff-tree", "-r", "-m", "--no-commit-id", "--diff-filter=AMR", "-z", "--root", commit).split("\0:"):
            parts = row.strip("\0:").split("\0")
            if len(parts) < 2:
                continue
            meta, path = parts[0].split(), parts[-1]
            blob = meta[3] if len(meta) > 3 else None
            if not blob or (path, blob) in seen:
                continue
            seen.add((path, blob))
            why = reason(path, fx_allowed)
            if not why:
                data = git("cat-file", "-p", blob, binary=True)
                why = content_reason(path, data)[0] or page_reason(path, data)
            if why:
                bad.append((f"{path} @ {commit[:9]}", why))
    return bad


def main() -> int:
    ap = argparse.ArgumentParser(description="public repository guard")
    ap.add_argument("--range", help="also check every file added/changed in the commits of BASE..HEAD")
    ap.add_argument("--untracked", action="store_true",
                    help="also check untracked files that are not ignored (what `git add -A` would add)")
    a = ap.parse_args()
    fx_allowed = fx_patterns()

    violations, warnings = check_tracked(fx_allowed, a.untracked)
    if a.range and not re.fullmatch(r"0+\.\..*", a.range):
        try:
            violations += check_range(a.range, fx_allowed)
        except subprocess.CalledProcessError as exc:
            print(f"(range {a.range} not available: {exc}; tracked files were still checked)")

    for path, warn in warnings:
        print(f"warning: {path}: {warn}")
    if not violations:
        print("Public repository guard: OK")
        return 0

    print("Public repository guard: BLOCKED\n")
    print("The following paths are unsafe for this public repository:")
    for path, why in violations:
        print(f" - {path}: {why}")
    print(
        "\nMove sensitive/internal data outside the public repository or use an "
        "approved private/internal storage boundary."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
