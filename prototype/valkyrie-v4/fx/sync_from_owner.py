"""One-way sync: the FX owner's live projects -> prototype/valkyrie-v4/fx/ (allowlist only). Run on the owner's PC.

  python fx/sync_from_owner.py                       # dry run: what would be added, updated or deleted
  python fx/sync_from_owner.py --apply               # copy, then write fx/SYNC_MANIFEST.json
  python fx/sync_from_owner.py --apply --prune       # also delete repo copies of files that disappeared upstream
  python fx/sync_from_owner.py --apply --code-only   # code only (no data_cache/ or inputs/)

Source folders: FX_FORECAST_DIR and FX_TEAMLEAD_DIR in prototype/valkyrie-v4/.env (or --forecast / --teamlead).
What is copied is exactly fx/allowlist.json. Every file is checked first, and one hit stops the whole sync before
anything is written:
  - scripts/public_repo_guard.py path and content rules (keys, Bloomberg, DRM-locked files, third-party material,
    a logo inside a page, and the fixed fx/ deny list that allowlist.json cannot widen);
  - an exact scan for this PC's key values (from .env and the environment; the values stay in memory and are never
    printed: a hit is reported as the file name only).
Text files are copied with LF line endings, binaries (.parquet) byte for byte, with the source file time kept.
The owner's own HTML report is never copied: it carries reference panels whose raw data may not be redistributed.
The public '채권리서치 원달러 Quant 모델 (2)' page web/fx/report.html is rebuilt from the in-repo copy without them
(pipeline/collect_fx.py with FX_PUBLIC_REPORT=1: the GitHub Pages workflow once a weekday, or by hand). Never sync
the other way: change the live project first, then sync.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

FX_DIR = Path(__file__).resolve().parent
V4 = FX_DIR.parent
REPO = V4.parent.parent
sys.path.insert(0, str(V4))
from valkyrie.paths import load_env  # noqa: E402

KST = timezone(timedelta(hours=9))
TEXT_SUFFIXES = {".py", ".md", ".json", ".csv", ".txt", ".toml", ".html"}


def _guard():
    spec = importlib.util.spec_from_file_location("public_repo_guard", REPO / "scripts" / "public_repo_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _secret_values(env: dict) -> list[bytes]:
    vals = set()
    for k, v in list(env.items()) + list(os.environ.items()):
        if v and len(v) >= 12 and (k.endswith(("_KEY", "_TOKEN", "_SECRET")) or k in ("ECOS_API_KEY", "FRED_API_KEY")):
            vals.add(v.strip())
    return [v.encode() for v in vals if v]


def _read(src: Path) -> bytes:
    data = src.read_bytes()
    if src.suffix.lower() in TEXT_SUFFIXES:
        data = data.replace(b"\r\n", b"\n")
    return data


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _candidates(src: Path, patterns: list[str]) -> dict[str, Path]:
    out = {}
    for pat in patterns:
        for f in sorted(src.glob(pat)):
            if f.is_file() and "__pycache__" not in f.parts:
                out[f.relative_to(src).as_posix()] = f
    return out


def _newest_saved(files: dict[str, Path]) -> str | None:
    best = None
    for rel, f in files.items():
        if rel.endswith(".meta.json"):
            try:
                v = json.loads(f.read_text(encoding="utf-8")).get("saved_at_utc")
            except (OSError, ValueError):
                v = None
            if v and (best is None or v > best):
                best = v
    return best


def main() -> int:
    ap = argparse.ArgumentParser(description="FX owner projects -> prototype/valkyrie-v4/fx (allowlist only)")
    ap.add_argument("--apply", action="store_true", help="write the files (default: dry run)")
    ap.add_argument("--prune", action="store_true", help="delete repo copies of allowlisted files gone upstream")
    ap.add_argument("--code-only", action="store_true", help="code only: skip data_cache/ and inputs/")
    ap.add_argument("--forecast", help="fx_forecast folder (default: FX_FORECAST_DIR in .env)")
    ap.add_argument("--teamlead", help="fx_teamlead folder (default: FX_TEAMLEAD_DIR in .env)")
    a = ap.parse_args()

    G = _guard()
    allow = json.loads((FX_DIR / "allowlist.json").read_text(encoding="utf-8"))
    fx_allowed = G.fx_patterns()
    env = load_env()
    secrets = _secret_values(env)
    override = {"fx_forecast": a.forecast, "fx_teamlead": a.teamlead}

    try:                      # a project skipped below keeps its entry from the last sync
        kept = json.loads((FX_DIR / "SYNC_MANIFEST.json").read_text(encoding="utf-8")).get("projects") or {}
    except (OSError, ValueError):
        kept = {}
    plan, problems, manifest = [], [], {"version": 1, "projects": dict(kept)}
    synced = 0
    for name, proj in allow["projects"].items():
        raw = (override[name] or env.get(proj["env"]) or "").strip()
        src = Path(raw) if raw else None      # never Path(""): that is the current folder
        if src is None or not src.is_dir():
            print(f"[skip] {name}: {proj['env']} not set or not a folder")
            continue
        synced += 1
        groups = ["code"] if a.code_only else ["code", "inputs", "data"]
        files = {}
        for g in groups:
            files.update(_candidates(src, proj.get(g, [])))
        dest_root = FX_DIR / name
        entry = {"files": {}, "caches": {}}
        for rel, f in files.items():
            repo_path = f"prototype/valkyrie-v4/fx/{name}/{rel}"
            data = _read(f)
            why = G.reason(repo_path, fx_allowed) or G.content_reason(repo_path, data)[0]
            if not why and any(s in data for s in secrets):
                why = "contains a key value from this PC"
            if why:
                problems.append(f"{name}/{rel}: {why}")
                continue
            dest = dest_root / rel
            old = dest.read_bytes() if dest.is_file() else None
            act = "add" if old is None else ("same" if old == data else "update")
            plan.append((act, dest, data, f))
            entry["files"][rel] = {"sha256": _sha(data), "size": len(data)}
        code = sorted((r, v["sha256"]) for r, v in entry["files"].items()
                      if any(Path(r).match(p) for p in proj.get("code", [])))
        entry["code_sha"] = _sha("".join(f"{r}:{h}\n" for r, h in code).encode())[:12]
        for ns in sorted({r.split("/")[1] for r in files if r.startswith("data_cache/")}):
            sub = {r: f for r, f in files.items() if r.startswith(f"data_cache/{ns}/")}
            entry["caches"][ns] = {"files": len(sub), "bytes": sum(f.stat().st_size for f in sub.values()),
                                   "newest_saved_at_utc": _newest_saved(sub)}
        if a.prune:
            patterns = [p for g in groups for p in proj.get(g, [])]
            for f in sorted(dest_root.rglob("*")) if dest_root.is_dir() else []:
                rel = f.relative_to(dest_root).as_posix()
                if f.is_file() and rel not in files and any(f.relative_to(dest_root).match(p) for p in patterns):
                    plan.append(("delete", f, None, None))
        prev = kept.get(name) or {}
        if a.code_only and prev:              # data and inputs were not looked at: keep their last record
            entry["files"] = {**{r: v for r, v in prev.get("files", {}).items()
                                 if not any(Path(r).match(p) for p in proj.get("code", []))}, **entry["files"]}
            entry["caches"] = prev.get("caches", {})
        entry["synced_at"] = datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
        manifest["projects"][name] = entry

    if not synced:
        print("nothing synced: no owner project folder (set FX_FORECAST_DIR / FX_TEAMLEAD_DIR in .env or pass --forecast / --teamlead)")
        return 0
    if problems:
        print("STOPPED — nothing was written. Fix these upstream (or narrow fx/allowlist.json):")
        for p in problems:
            print("  -", p)
        return 1

    counts = {}
    for act, dest, data, _ in plan:
        counts[act] = counts.get(act, 0) + 1
        if act != "same":
            size = f"{len(data):>9,d} B" if data is not None else " " * 11
            print(f"  {act:<6} {size}  {dest.relative_to(V4).as_posix()}")
    print("summary:", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "nothing to do")
    if not a.apply:
        print("dry run — add --apply to write")
        return 0

    for act, dest, data, src in plan:
        if act == "delete":
            dest.unlink()
        elif act in ("add", "update"):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            st = src.stat()
            os.utime(dest, (st.st_atime, st.st_mtime))
    manifest["synced_at"] = datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
    manifest["excluded"] = allow.get("never", [])
    (FX_DIR / "SYNC_MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote fx/SYNC_MANIFEST.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
