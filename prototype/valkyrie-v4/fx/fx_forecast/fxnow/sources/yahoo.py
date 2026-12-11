"""Yahoo Finance 차트 API (키 없음) — 달러인덱스·아시아 통화·주가·VIX·유가 일별 종가.

URL: https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?period1=0&period2=now&interval=1d
* 날짜는 거래소 현지 날짜. FX(=X) 일봉은 런던 자정 무렵(서울 08~09시) 값 — 뉴욕 마감이 아니다 (research/A Q1).
* 디스크 캐시(namespace 'yahoo') + 실패 시 오래된 캐시 폴백.
"""
from __future__ import annotations

import time

import pandas as pd
import requests

from ..settings import TTL_HOURS_MARKET, get_logger
from . import cache, net

log = get_logger(__name__)
NAMESPACE = "yahoo"
HOSTS = ("query1", "query2")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0 Safari/537.36"}


class YahooError(RuntimeError):
    pass


def fetch(ticker: str, start: str = "2000-01-01") -> pd.DataFrame:
    """일별 OHLC (컬럼 open/high/low/close, 인덱스 = 거래소 현지 날짜)."""
    p1 = int(pd.Timestamp(start, tz="UTC").timestamp())
    err = ""
    for host in HOSTS:
        url = f"https://{host}.finance.yahoo.com/v8/finance/chart/{ticker}"
        try:
            net.check(url)
            r = requests.get(url, params={"period1": p1, "period2": int(time.time()) + 86400, "interval": "1d",
                                          "includePrePost": "false"}, headers=UA, timeout=(net.CONNECT_TIMEOUT, 40))
            js = r.json()["chart"]
            if js.get("error") or not js.get("result"):
                err = str(js.get("error"))[:160]
                continue
            res = js["result"][0]
            tz = res["meta"].get("exchangeTimezoneName") or "UTC"
            q = res["indicators"]["quote"][0]
            idx = pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert(tz).tz_localize(None).normalize()
            df = pd.DataFrame({k: q.get(k) for k in ("open", "high", "low", "close")}, index=idx).astype("float64")
            df = df[~df.index.duplicated(keep="last")].dropna(subset=["close"]).sort_index()
            if df.empty:
                err = "빈 응답"
                continue
            return df
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            net.fail(url, e)
    raise YahooError(f"Yahoo {ticker} 실패 — {err}")


def get(ticker: str, start: str = "2000-01-01", refresh: bool = False,
        max_age_hours: float = TTL_HOURS_MARKET) -> pd.DataFrame:
    if not refresh:
        df = cache.load(NAMESPACE, ticker, max_age_hours)
        if df is not None:
            return df
    try:
        df = fetch(ticker, start)
        cache.save(NAMESPACE, ticker, df, {"source": "Yahoo", "ticker": ticker})
        return df
    except Exception as e:  # noqa: BLE001
        stale = cache.load(NAMESPACE, ticker, None)
        if stale is not None:
            log.warning("Yahoo %s 갱신 실패 → 캐시 사용: %s", ticker, e)
            net.note_stale("Yahoo", e, cache.read_meta(NAMESPACE, ticker).get("saved_at_utc"))
            return stale
        raise YahooError(str(e)) from None
