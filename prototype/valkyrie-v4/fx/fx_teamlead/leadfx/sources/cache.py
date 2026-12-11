"""디스크 캐시: data_cache/<namespace>/<key>.csv + <key>.meta.json

* CSV 로 둔다 — parquet 는 pyarrow 가 있어야 읽혀, pyarrow 없는 PC 로 옮기면 캐시를 못 읽었다(2026-11-19).
* load(..., max_age_hours=N): N시간보다 오래됐으면 None (→ 호출측이 새로 받는다)
* load(..., max_age_hours=None): 나이와 무관하게 반환 (오프라인 · 접속 실패 폴백용)
* 나이는 meta 의 저장 시각으로 잰다 (압축을 풀면 파일 시각이 '방금'으로 바뀌므로).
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
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
DATE_COLS = ("month", "date")                    # 날짜로 되돌릴 열 이름


def _paths(namespace: str, key: str) -> tuple[Path, Path]:
    safe = _SAFE.sub("_", key)
    d = CACHE_DIR / namespace
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{safe}.csv", d / f"{safe}.meta.json"


def age_hours(namespace: str, key: str) -> float | None:
    p, m = _paths(namespace, key)
    if not p.exists():
        return None
    try:
        saved = json.loads(m.read_text(encoding="utf-8")).get("saved_at_utc")
        if saved:
            return (datetime.now(timezone.utc) - datetime.fromisoformat(saved)).total_seconds() / 3600.0
    except Exception:  # noqa: BLE001
        pass
    return (time.time() - p.stat().st_mtime) / 3600.0


def _read(p: Path) -> pd.DataFrame:
    df = pd.read_csv(p, index_col=0, encoding="utf-8")
    # 날짜 글자 → 날짜 (pandas 2 는 object, 3 은 str 형으로 읽으므로 형 대신 모양으로 판단)
    if len(df.index) and not isinstance(df.index, pd.DatetimeIndex) and _DATE.match(str(df.index[0])):
        df.index = pd.to_datetime(df.index)
    for c in DATE_COLS:
        if c in df.columns and len(df) and not pd.api.types.is_datetime64_any_dtype(df[c]) and _DATE.match(str(df[c].iloc[0])):
            df[c] = pd.to_datetime(df[c])
    return df


def load(namespace: str, key: str, max_age_hours: float | None = None) -> pd.DataFrame | None:
    p, _ = _paths(namespace, key)
    if not p.exists():
        return None
    if max_age_hours is not None:
        age = age_hours(namespace, key)
        if age is None or age > max_age_hours:
            return None
    try:
        return _read(p)
    except Exception:  # noqa: BLE001
        return None


def save(namespace: str, key: str, df: pd.DataFrame, meta: dict | None = None) -> None:
    p, m = _paths(namespace, key)
    tmp = p.with_suffix(".csv.tmp")
    df.to_csv(tmp, encoding="utf-8")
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
    except Exception:  # noqa: BLE001
        return {}


# ── Series 편의 함수 (단일 컬럼 'value') ─────────────────────────────────────
def load_series(namespace: str, key: str, max_age_hours: float | None = None) -> pd.Series | None:
    df = load(namespace, key, max_age_hours)
    if df is None or "value" not in df.columns:
        return None
    s = pd.to_numeric(df["value"], errors="coerce").astype("float64")
    s.name = key
    return s


def save_series(namespace: str, key: str, s: pd.Series, meta: dict | None = None) -> None:
    save(namespace, key, s.rename("value").to_frame(), meta)
