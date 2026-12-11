"""디스크 캐시: data_cache/<namespace>/<key>.parquet + <key>.meta.json

* load(..., max_age_hours=N): N시간보다 오래됐으면 None (→ 호출측이 새로 받는다)
* load(..., max_age_hours=None): 나이와 무관하게 반환 (오프라인 폴백용)
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ..settings import CACHE_DIR

_SAFE = re.compile(r"[^A-Za-z0-9_.=-]")


def _paths(namespace: str, key: str) -> tuple[Path, Path]:
    safe = _SAFE.sub("_", key)
    d = CACHE_DIR / namespace
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{safe}.parquet", d / f"{safe}.meta.json"


def age_hours(namespace: str, key: str) -> float | None:
    p, _ = _paths(namespace, key)
    if not p.exists():
        return None
    return (time.time() - p.stat().st_mtime) / 3600.0


def load(namespace: str, key: str, max_age_hours: float | None = None) -> pd.DataFrame | None:
    p, _ = _paths(namespace, key)
    if not p.exists():
        return None
    if max_age_hours is not None:
        age = age_hours(namespace, key)
        if age is None or age > max_age_hours:
            return None
    try:
        return pd.read_parquet(p)
    except Exception:
        return None


def save(namespace: str, key: str, df: pd.DataFrame, meta: dict | None = None) -> None:
    p, m = _paths(namespace, key)
    tmp = p.with_suffix(".parquet.tmp")
    df.to_parquet(tmp)
    tmp.replace(p)                       # 원자적 교체 (쓰는 도중 읽기 방지)
    info = {"saved_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if meta:
        info.update(meta)
    m.write_text(json.dumps(info, ensure_ascii=False, default=str, indent=1), encoding="utf-8")


def read_meta(namespace: str, key: str) -> dict:
    _, m = _paths(namespace, key)
    if not m.exists():
        return {}
    try:
        return json.loads(m.read_text(encoding="utf-8"))
    except Exception:
        return {}


# ── Series 편의 함수 (단일 컬럼 'value') ─────────────────────────────────────
def load_series(namespace: str, key: str, max_age_hours: float | None = None) -> pd.Series | None:
    df = load(namespace, key, max_age_hours)
    if df is None or "value" not in df.columns:
        return None
    s = df["value"].astype("float64")
    s.name = key
    return s


def save_series(namespace: str, key: str, s: pd.Series, meta: dict | None = None) -> None:
    save(namespace, key, s.rename("value").to_frame(), meta)
