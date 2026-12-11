"""BIS 실효환율(Effective exchange rates) — 키 없는 SDMX API.

  M.R.B.KR  실질실효환율(REER, broad 64개국, CPI 기준, 월평균, 2020=100)   — 매월 중순 무렵 전월분 갱신
  M.N.B.KR  명목실효환율(NEER, broad, 월평균)
  D.N.B.KR  명목실효환율(NEER, broad, 일별)                                — 주 1회 갱신(약 1주 지연)
지수 상승 = 원화 강세(교역상대국 통화 대비). 디스크 캐시(namespace 'bis') + 실패 시 오래된 캐시 폴백.
"""
from __future__ import annotations

import io

import pandas as pd
import requests

from ..settings import get_logger
from . import cache, net

log = get_logger(__name__)
NAMESPACE = "bis"
URL = "https://stats.bis.org/api/v1/data/WS_EER/{key}/all?detail=dataonly&format=csv"
TTL_HOURS = 12
KEYS = {"REER_M": "M.R.B.KR", "NEER_M": "M.N.B.KR", "NEER_D": "D.N.B.KR"}


class BisError(RuntimeError):
    pass


def fetch(key: str) -> pd.Series:
    url = URL.format(key=key)
    net.check(url)
    try:
        r = requests.get(url, timeout=(net.CONNECT_TIMEOUT, 60), headers={"Accept": "text/csv"})
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text)).dropna(subset=["OBS_VALUE"])
    except Exception as e:  # noqa: BLE001
        net.fail(url, e)
        raise BisError(f"BIS {key} 실패 — {type(e).__name__}: {e}") from None
    if df.empty:
        raise BisError(f"BIS {key} 빈 응답")
    s = pd.Series(df["OBS_VALUE"].to_numpy(dtype=float), index=pd.to_datetime(df["TIME_PERIOD"]), name=key)
    return s[~s.index.duplicated(keep="last")].sort_index()


def get(name: str, refresh: bool = False, max_age_hours: float = TTL_HOURS) -> pd.Series:
    """name: 'REER_M' | 'NEER_M' | 'NEER_D'."""
    key = KEYS[name]
    if not refresh:
        s = cache.load_series(NAMESPACE, name, max_age_hours)
        if s is not None:
            return s.rename(name)
    try:
        s = fetch(key)
        cache.save_series(NAMESPACE, name, s, {"source": "BIS WS_EER", "key": key})
        return s.rename(name)
    except Exception as e:  # noqa: BLE001
        stale = cache.load_series(NAMESPACE, name, None)
        if stale is not None:
            log.warning("BIS %s 갱신 실패 → 캐시 사용: %s", name, e)
            net.note_stale("BIS", e, cache.read_meta(NAMESPACE, name).get("saved_at_utc"))
            return stale.rename(name)
        raise BisError(str(e)) from None
