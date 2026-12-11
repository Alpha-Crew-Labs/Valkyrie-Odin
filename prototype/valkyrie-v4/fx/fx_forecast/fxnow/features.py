"""신호·적정가(STFV) 계산 — 모두 t 시점(서울 15:30)에 알려진 값만 사용.

방향 신호 (부호는 경제적 사전 가정으로 고정, 계수 학습 없음 → 과적합 방지):
  riskprem   위험프리미엄: 주가(S&P·SOX·KOSPI) 20일 상승·VIX 하락 → 위험보상 축소 → 이후 원화 약세(+)
             (위험회피로 원화가 과매도되면 이후 회복). 2008~ 20일 IC +0.11, 연도별 95% 같은 부호
  dollar_mom 달러인덱스 20일 모멘텀(+)
  spot_mom   원/달러 20일 모멘텀(+, 단기 추세)
  carry      한미 금리차(미2Y−국3Y) 수준(+)
  valuation  STFV 괴리(−, 60일 되돌림)
  lt_rev     원/달러 1년 모멘텀(−, 장기 되돌림)
각 신호는 직전 3년(750일) 기준 z-점수, ±3 으로 자름.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

Z_WIN = 750
STFV_WIN = 500                       # 적정가 회귀 창 (약 2년)
STFV_DRIVERS = ["DXY", "CNY", "KOSPI", "SPREAD", "VIX"]
LOG_DRIVERS = {"DXY", "CNY", "KOSPI", "VIX", "SOX", "JPY"}

SIGNALS = {
    "riskprem": "위험프리미엄 (주가·VIX 역행)",
    "dollar_mom": "달러 모멘텀 (DXY 20일)",
    "spot_mom": "원/달러 단기 추세 (20일)",
    "carry": "한미 금리차 (미2Y−국3Y)",
    "valuation": "적정가 괴리 되돌림",
    "lt_rev": "장기 되돌림 (1년 추세 반대)",
}
# 시계별 가중치 (합 1). 위험프리미엄이 유일하게 견고한 신호라 중심, 나머지는 보조
WEIGHTS = {
    5: {"riskprem": 0.50, "spot_mom": 0.20, "dollar_mom": 0.15, "carry": 0.15},
    20: {"riskprem": 0.50, "dollar_mom": 0.20, "spot_mom": 0.15, "carry": 0.15},
    60: {"riskprem": 0.35, "valuation": 0.25, "lt_rev": 0.20, "carry": 0.20},
}


def zscore(s: pd.Series, win: int = Z_WIN) -> pd.Series:
    m = s.rolling(win, min_periods=win // 3).mean()
    sd = s.rolling(win, min_periods=win // 3).std()
    return ((s - m) / sd).clip(-3, 3)


@dataclass
class Stfv:
    fv: pd.Series                 # 적정가 (원)
    mis: pd.Series                # log(실제/적정)
    mis_z: pd.Series              # 괴리 / 직전 1년 표준편차
    betas: pd.DataFrame           # 일자별 계수 (const + drivers)
    r2: pd.Series
    X: pd.DataFrame               # 회귀 설명변수 (로그 변환 후)
    half_life: float              # 괴리 반감기 (영업일)


def driver_matrix(daily: pd.DataFrame, drivers=STFV_DRIVERS) -> pd.DataFrame:
    X = pd.DataFrame(index=daily.index)
    for k in drivers:
        X[k] = np.log(daily[k]) if k in LOG_DRIVERS else daily[k]
    return X.ffill(limit=5)


def stfv(daily: pd.DataFrame, win: int = STFV_WIN, drivers=STFV_DRIVERS) -> Stfv:
    """롤링 OLS: log(USDKRW) = c + Σβ·driver.  t 일 계수는 [t-win+1, t] 로 추정 (t 에 모두 알려진 값)."""
    y = np.log(daily["USDKRW"])
    X = driver_matrix(daily, drivers)
    Z = pd.concat([y.rename("y"), X], axis=1).dropna()
    arr = Z.to_numpy()
    n, k = len(Z), len(drivers)
    fv = np.full(n, np.nan)
    r2 = np.full(n, np.nan)
    B = np.full((n, k + 1), np.nan)
    for i in range(win - 1, n):
        seg = arr[i - win + 1:i + 1]
        A = np.c_[np.ones(win), seg[:, 1:]]
        b, *_ = np.linalg.lstsq(A, seg[:, 0], rcond=None)
        B[i] = b
        fv[i] = b[0] + arr[i, 1:] @ b[1:]
        resid = seg[:, 0] - A @ b
        r2[i] = 1 - resid.var() / seg[:, 0].var()
    idx = Z.index
    mis = pd.Series(arr[:, 0] - fv, index=idx)
    mis_z = (mis / mis.rolling(250, min_periods=120).std()).clip(-4, 4)
    m = mis.dropna()
    phi = float(np.corrcoef(m.iloc[:-1].to_numpy(), m.iloc[1:].to_numpy())[0, 1]) if len(m) > 50 else 0.97
    hl = float(np.log(0.5) / np.log(phi)) if 0 < phi < 1 else float("inf")
    return Stfv(fv=pd.Series(np.exp(fv), index=idx), mis=mis, mis_z=mis_z,
                betas=pd.DataFrame(B, index=idx, columns=["const"] + list(drivers)),
                r2=pd.Series(r2, index=idx), X=X.loc[idx], half_life=hl)


def attribution(sf: Stfv, start: pd.Timestamp, end: pd.Timestamp) -> pd.Series:
    """기간 중 적정가 변화(%)를 드라이버별로 분해 (종료일 계수 × 드라이버 변화) + 괴리 변화."""
    X = sf.X.loc[:end].dropna()
    s = X.index[X.index.searchsorted(start)] if start > X.index[0] else X.index[0]
    e = X.index[-1]
    b = sf.betas.loc[e]
    out = {k: float(b[k] * (X.loc[e, k] - X.loc[s, k]) * 100) for k in X.columns}
    out["괴리 변화"] = float((sf.mis.loc[e] - sf.mis.loc[s]) * 100)
    return pd.Series(out)


def signals(daily: pd.DataFrame, sf: Stfv | None = None) -> pd.DataFrame:
    p = np.log(daily["USDKRW"])
    r = p.diff()
    sd250 = r.rolling(250, min_periods=60).std()

    def lr(k, n=20):
        x = np.log(daily[k].ffill(limit=5))
        return x - x.shift(n)

    mom20 = (p - p.shift(20)) / (sd250 * np.sqrt(20))
    mom250 = (p - p.shift(250)) / (sd250 * np.sqrt(250))
    S = pd.DataFrame(index=daily.index)
    S["riskprem"] = (zscore(lr("SPX")) + zscore(lr("SOX")) + zscore(lr("KOSPI"))
                     - zscore(np.log(daily["VIX"].ffill(limit=5)))) / 4
    S["dollar_mom"] = zscore(lr("DXY"))
    S["spot_mom"] = zscore(mom20)
    S["carry"] = zscore(daily["SPREAD"].ffill(limit=5))
    sf = sf or stfv(daily)
    S["valuation"] = -zscore(sf.mis.reindex(daily.index), 500)
    S["lt_rev"] = -zscore(mom250)
    return S


def composite(S: pd.DataFrame, h: int) -> pd.Series:
    w = WEIGHTS[h]
    num = sum(S[k].fillna(0) * v for k, v in w.items())
    den = sum(S[k].notna() * v for k, v in w.items())
    return (num / den.replace(0, np.nan)).rename(f"score{h}")


def context(daily: pd.DataFrame) -> dict:
    """수급·속도·위치 지표 (방향 점수에는 넣지 않는 참고 지표)."""
    p = daily["USDKRW"]
    r = np.log(p).diff()
    sd = r.rolling(250, min_periods=60).std()
    last = p.dropna().index[-1]
    w52 = p.loc[last - pd.Timedelta(days=365):last]
    fnb = daily["FNB"] if "FNB" in daily else pd.Series(dtype=float)
    speed5 = float((np.log(p.loc[last]) - np.log(p.shift(5).loc[last])) / (sd.loc[last] * np.sqrt(5)))
    rng = np.log(daily["KRW_HIGH"] / daily["KRW_LOW"]).dropna() if {"KRW_HIGH", "KRW_LOW"} <= set(daily) else pd.Series(dtype=float)
    return {
        "speed5": speed5,                                      # 5일 변화 / 5일 σ
        "pos52": float((p.loc[last] - w52.min()) / (w52.max() - w52.min())) if w52.max() > w52.min() else np.nan,
        "hi52": float(w52.max()), "lo52": float(w52.min()),
        "fnb5": float(fnb.loc[:last].tail(5).sum()) if len(fnb) else np.nan,
        "fnb20": float(fnb.loc[:last].tail(20).sum()) if len(fnb) else np.nan,
        "fnb20_z": float(zscore(fnb.rolling(20).sum()).loc[last]) if len(fnb) else np.nan,
        "range_ewm": float(rng.ewm(alpha=0.1).mean().iloc[-1] * p.loc[last]) if len(rng) else np.nan,  # 원
        "vol20": float(r.tail(20).std() * np.sqrt(250) * 100),
        "vol250": float(r.tail(250).std() * np.sqrt(250) * 100),
    }
