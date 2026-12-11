"""변동성 예측 — GARCH(1,1) + EWMA(빠름·느림) 혼합, 시계 h 의 누적 분산.

검증(2008~ 표본외): 혼합 분산 × 경험적 표준화 분위수 → 80%·95% 구간 적중률이 1·5·20·60일 모두 명목치 ±3%p.
단위: 일별 로그수익률 × 100 (%).  GARCH 계수는 해마다 '전년 말까지' 자료(최근 10년)로 다시 추정.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.signal import lfilter

LAM_FAST, LAM_SLOW = 0.94, 0.99
GARCH_WIN = 2500


def _garch_var(x: np.ndarray, w: float, a: float, b: float, v0: float) -> np.ndarray:
    """s2[i] = w + a·x[i-1]² + b·s2[i-1]  (s2[0]=v0).  반환 길이 len(x)+1 — 마지막은 다음 날 예측."""
    u = np.r_[v0, w + a * x ** 2]                      # y[n] = u[n] + b·y[n-1], y[0] = v0
    return lfilter([1.0], [1.0, -b], u)


def fit_garch(x: np.ndarray) -> tuple[float, float, float]:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    v0 = float(x.var())

    def nll(th):
        w, a, b = th
        if w <= 0 or a < 0 or b < 0 or a + b >= 0.999:
            return 1e12
        s2 = _garch_var(x, w, a, b, v0)[:-1]
        return 0.5 * float(np.sum(np.log(s2) + x ** 2 / s2))

    res = minimize(nll, [v0 * 0.03, 0.06, 0.91], method="Nelder-Mead",
                   options={"maxiter": 3000, "xatol": 1e-7, "fatol": 1e-7})
    w, a, b = res.x
    return float(w), float(a), float(b)


def garch_params_by_year(r: pd.Series, first_year: int | None = None) -> dict[int, tuple]:
    """연도 y 에 쓸 계수 = (y-1) 년 말까지 최근 GARCH_WIN 일로 추정."""
    r = r.dropna()
    years = sorted(set(r.index.year))
    first_year = first_year or years[0] + 3
    out = {}
    for y in years:
        if y < first_year:
            continue
        tr = r[r.index.year < y].iloc[-GARCH_WIN:]
        if len(tr) > 500:
            out[y] = fit_garch(tr.to_numpy())
    return out


def one_step_var(r: pd.Series, params: dict[int, tuple]) -> pd.DataFrame:
    """각 t 에서 '다음 날' 분산 예측: garch, ewm_fast, ewm_slow (+ 해당 garch 계수)."""
    r = r.dropna()
    out = pd.DataFrame(index=r.index, columns=["garch", "w", "a", "b"], dtype=float)
    x = r.to_numpy()
    for y, (w, a, b) in params.items():
        end = np.searchsorted(r.index, pd.Timestamp(y + 1, 1, 1))
        start = max(0, end - 4000)
        seg = x[start:end]
        s2 = _garch_var(seg, w, a, b, float(np.var(seg[:500])))[1:]   # s2[i+1] = t=i 이후 하루 예측
        idx = r.index[start:end]
        m = idx.year == y
        out.loc[idx[m], "garch"] = s2[m]
        out.loc[idx[m], ["w", "a", "b"]] = (w, a, b)
    out["ewm_fast"] = (r ** 2).ewm(alpha=1 - LAM_FAST).mean()
    out["ewm_slow"] = (r ** 2).ewm(alpha=1 - LAM_SLOW).mean()
    return out


def horizon_var(osv: pd.DataFrame, h: int) -> pd.Series:
    """h 일 누적 분산 (%²): 0.5·GARCH 기간구조 + 0.5·h·(EWMA 빠름·느림 평균). GARCH 없으면 EWMA 만."""
    per = (osv["a"] + osv["b"]).clip(upper=0.999)
    lv = osv["w"] / (1 - per)
    # Σ_{k=0}^{h-1} [lv + per^k (s2 - lv)]
    geo = np.where(per < 1, (1 - per ** h) / (1 - per), h)
    g = h * lv + geo * (osv["garch"] - lv)
    e = h * 0.5 * (osv["ewm_fast"] + osv["ewm_slow"])
    return (0.5 * g + 0.5 * e).where(g.notna(), e)


def fan_sigma(osv_row: pd.Series, days: np.ndarray) -> np.ndarray:
    """마지막 날 상태에서 1..D 일 누적 표준편차 (%)."""
    row = pd.DataFrame([osv_row] * len(days))
    return np.sqrt(np.array([horizon_var(row.iloc[[i]], int(d)).iloc[0] for i, d in enumerate(days)]))
