"""미 재무부 일별 국채 수익률곡선 CSV (키 없음, 당일 저녁 공표 — FRED 보다 하루 빠름).

연도별 파일을 받아 namespace 'treasury' 에 저장. 지난 연도는 사실상 고정이라 30일 TTL, 올해만 짧은 TTL.
"""
from __future__ import annotations

import io
import threading

import pandas as pd
import requests

from ..settings import TTL_HOURS_FRED, get_logger
from . import cache, net

log = get_logger(__name__)
NAMESPACE = "treasury"
URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
       "{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv")
_lock = threading.Lock()                 # US2Y·US10Y 가 같은 연도 파일을 동시에 쓰지 않게
TENORS = {"US2Y": "2 Yr", "US10Y": "10 Yr", "US3M": "3 Mo"}


class TreasuryError(RuntimeError):
    pass


def _year(y: int, refresh: bool) -> pd.DataFrame:
    with _lock:
        return _year_unlocked(y, refresh)


def _year_unlocked(y: int, refresh: bool) -> pd.DataFrame:
    key = f"curve_{y}"
    this_year = y >= pd.Timestamp.today().year
    ttl = TTL_HOURS_FRED if this_year else 24 * 30
    if not refresh or not this_year:
        df = cache.load(NAMESPACE, key, ttl)
        if df is not None:
            return df
    url = URL.format(y=y)
    try:
        net.check(url)
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=(net.CONNECT_TIMEOUT, 40))
        if "csv" not in (r.headers.get("content-type") or ""):
            raise TreasuryError(f"CSV 아님 ({r.status_code})")
        df = pd.read_csv(io.StringIO(r.text))
        df.index = pd.to_datetime(df.pop("Date"), format="%m/%d/%Y")
        df = df.sort_index().apply(pd.to_numeric, errors="coerce")
        cache.save(NAMESPACE, key, df, {"source": "US Treasury", "year": y})
        return df
    except Exception as e:  # noqa: BLE001
        net.fail(url, e)
        stale = cache.load(NAMESPACE, key, None)
        if stale is not None:
            net.note_stale("US Treasury", e, cache.read_meta(NAMESPACE, key).get("saved_at_utc"))
            return stale
        raise TreasuryError(f"재무부 {y} 수익률곡선 실패 — {type(e).__name__}: {e}") from None


def get(key: str, start: str = "2003-01-01", refresh: bool = False) -> pd.Series:
    col = TENORS[key]
    parts = []
    for y in range(pd.Timestamp(start).year, pd.Timestamp.today().year + 1):
        df = _year(y, refresh)
        if col in df:
            parts.append(df[col])
    if not parts:
        raise TreasuryError(f"재무부 {col} 없음")
    return pd.concat(parts).dropna().sort_index().rename(key)
