"""데이터셋 조립 — 서울 외환시장 영업일 기준 일별 패널 (서울 15:30 종가 시점에 알려진 값만).

* 'kr' 계열은 같은 날 값, 'global' 계열(뉴욕·런던 마감)은 t-1 일까지의 마지막 값 (look-ahead 없음).
* 외국인 순매수(억원)는 당일 원/달러로 나눠 억달러로 바꾼다.
* 하나라도 받지 못하면 errors 에 남기고 나머지로 계속 (원/달러 종가만 필수).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import catalog as K
from .keys import redact
from .settings import get_logger
from .sources import ecos, fred, net, treasury, yahoo

log = get_logger(__name__)
START = "2003-01-01"


@dataclass
class Dataset:
    daily: pd.DataFrame                       # 서울 영업일 × 계열 (모델 입력)
    raw: dict[str, pd.Series]                 # 원 날짜 그대로 (차트·최신값)
    errors: dict[str, str] = field(default_factory=dict)
    status: list[dict] = field(default_factory=list)
    built_at: pd.Timestamp = field(default_factory=pd.Timestamp.now)

    @property
    def last_date(self) -> pd.Timestamp:
        return self.daily["USDKRW"].dropna().index[-1]


def _fetch_one(key: str, refresh: bool) -> pd.Series:
    src, code, _, _ = K.SERIES[key]
    if src == "ecos":
        stat, item = code.split("/")
        return ecos.get_series(stat, item, "D", START.replace("-", ""), refresh=refresh).rename(key)
    if src == "yahoo":
        return yahoo.get(code, START, refresh=refresh)["close"].rename(key)
    if src == "treasury":
        try:
            return treasury.get(key, START, refresh=refresh)
        except Exception as e:  # noqa: BLE001
            log.warning("재무부 %s 실패 → FRED %s: %s", key, code, e)
    return fred.get(code, START, refresh=refresh).rename(key)


def fetch_all(refresh: bool = False, keys: list[str] | None = None) -> tuple[dict[str, pd.Series], dict[str, str]]:
    keys = keys or list(K.SERIES)
    raw, errors = {}, {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {k: ex.submit(_fetch_one, k, refresh) for k in keys}
        for k, f in futs.items():
            try:
                s = f.result()
                s = s[~s.index.duplicated(keep="last")].sort_index().dropna()
                if s.empty:
                    raise ValueError("빈 계열")
                raw[k] = s
            except Exception as e:  # noqa: BLE001
                errors[k] = redact(e)
                log.warning("%s 수집 실패: %s", k, errors[k])
    return raw, errors


def align(raw: dict[str, pd.Series]) -> pd.DataFrame:
    """서울 영업일 패널. global 계열은 t-1 까지의 마지막 값(asof)."""
    krw = raw["USDKRW"]
    idx = krw.index
    out = pd.DataFrame(index=idx)
    for k, s in raw.items():
        timing = K.SERIES[k][2]
        if timing == "kr":
            out[k] = s.reindex(idx)
        else:
            # t 일 서울 15:30 에는 (t-1) 날짜 마감까지 알려져 있다
            pos = s.index.searchsorted(idx, side="left") - 1
            vals = np.where(pos >= 0, s.to_numpy()[np.clip(pos, 0, None)], np.nan)
            age = np.where(pos >= 0, (idx - s.index[np.clip(pos, 0, None)]).days, 999)
            out[k] = np.where(age <= 10, vals, np.nan)          # 10일 넘게 끊긴 값은 쓰지 않는다
    for c in ("KR3Y", "KR10Y", "KOSPI", "KRW_OPEN", "KRW_HIGH", "KRW_LOW"):
        if c in out:
            out[c] = out[c].ffill(limit=3)
    if "US2Y" in out and "KR3Y" in out:
        out["SPREAD"] = out["US2Y"] - out["KR3Y"]
    fnb = sum(out[c].fillna(0) for c in ("FNB_KOSPI", "FNB_KOSDAQ") if c in out)
    if isinstance(fnb, pd.Series):
        has = out[[c for c in ("FNB_KOSPI", "FNB_KOSDAQ") if c in out]].notna().any(axis=1)
        out["FNB"] = fnb.where(has) / out["USDKRW"]               # 억원 / (원/$) = 억$
    return out.loc[out["USDKRW"].notna()]


def build(refresh: bool = False) -> Dataset:
    net.reset()
    raw, errors = fetch_all(refresh)
    if "USDKRW" not in raw:
        raise RuntimeError(f"원/달러 종가(ECOS 731Y003)를 받지 못했습니다: {errors.get('USDKRW', '')}")
    daily = align(raw)
    stale = net.stale_messages()
    status = []
    for k in K.SERIES:
        if k in raw:
            last = raw[k].index[-1]
            st = "✔ 정상"
            src = K.SERIES[k][0]
            src_name = {"ecos": "ECOS", "yahoo": "Yahoo", "fred": "FRED", "treasury": "US Treasury"}[src]
            if src_name in stale:
                st = "⚠ " + stale[src_name]
            status.append({"계열": K.LABEL[k], "출처": f"{src_name} {K.SERIES[k][1]}", "최근": f"{last:%Y-%m-%d}",
                           "최근값": f"{raw[k].iloc[-1]:,.2f}", "상태": st})
        else:
            status.append({"계열": K.LABEL[k], "출처": K.SERIES[k][1], "최근": "-", "최근값": "-",
                           "상태": "✖ " + errors.get(k, "")[:120]})
    return Dataset(daily=daily, raw=raw, errors=errors, status=status)
