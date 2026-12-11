"""FRED 일별 계열 (미 국채 2년·10년, 정책금리, VIX) — fredapi 없이 REST 직접 호출."""
from __future__ import annotations

import pandas as pd
import requests

from ..keys import fred_key, redact
from ..settings import TTL_HOURS_FRED, get_logger
from . import cache, net

log = get_logger(__name__)
NAMESPACE = "fred"
URL = "https://api.stlouisfed.org/fred/series/observations"


class FredError(RuntimeError):
    pass


def fetch(series_id: str, start: str = "2000-01-01") -> pd.Series:
    key = fred_key()
    if not key:
        raise FredError("FRED API 키가 없습니다 ('파이썬\\FRED API.txt' 또는 환경변수 FRED_API_KEY).")
    net.check(URL)
    try:
        r = requests.get(URL, params={"series_id": series_id, "api_key": key, "file_type": "json",
                                      "observation_start": start}, timeout=(net.CONNECT_TIMEOUT, 40))
        obs = r.json().get("observations")
    except Exception as e:  # noqa: BLE001
        net.fail(URL, e)
        raise FredError(redact(f"FRED {series_id} 실패 — {type(e).__name__}: {e}")) from None
    if not obs:
        raise FredError(redact(f"FRED {series_id} 빈 응답 ({r.status_code}) {r.text[:120]}"))
    s = pd.Series({pd.Timestamp(o["date"]): pd.to_numeric(o["value"], errors="coerce") for o in obs}, dtype="float64")
    return s.dropna().sort_index().rename(series_id)


def get(series_id: str, start: str = "2000-01-01", refresh: bool = False,
        max_age_hours: float = TTL_HOURS_FRED) -> pd.Series:
    if not refresh:
        s = cache.load_series(NAMESPACE, series_id, max_age_hours)
        if s is not None:
            return s
    try:
        s = fetch(series_id, start)
        cache.save_series(NAMESPACE, series_id, s, {"source": "FRED", "series": series_id})
        return s
    except Exception as e:  # noqa: BLE001
        stale = cache.load_series(NAMESPACE, series_id, None)
        if stale is not None:
            log.warning("FRED %s 갱신 실패 → 캐시 사용: %s", series_id, redact(e))
            net.note_stale("FRED", redact(e), cache.read_meta(NAMESPACE, series_id).get("saved_at_utc"))
            return stale
        raise FredError(redact(e)) from None
