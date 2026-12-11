"""v11 적정환율 — 지수 가중 최소제곱, 매주 마지막 영업일 재추정 (방법론 v11 3절) + 검증 (5 · 6절).

min Σ_{t≤τ} w_t(τ)(s_t − α − Σβ_k x_k,t)²,  w_t(τ) = 0.5^((τ−t)/반감기) (연 단위)
매주 마지막 영업일 τ 에 2007-01-02 ~ τ 로 다시 풀고, 그 베타를 다음 영업일부터 다음 추정일까지 쓴다.
첫 추정은 756영업일이 쌓인 뒤. 반감기는 {1, 1.5, 2, 3, 5, 10년, 없음} 가운데 표본 안(2010~2022) 괴리 RMSE 최소.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

MIN_ROWS = 756
HALVES = (1.0, 1.5, 2.0, 3.0, 5.0, 10.0, None)
IS_START, IS_END = pd.Timestamp("2010-01-01"), pd.Timestamp("2022-12-31")
NW_LAG = 20
HS_CONV = (20, 60, 120)          # 되돌림: 1 · 3 · 6개월
HS_FC = (5, 20, 60)              # 예측력: 1주 · 1개월 · 3개월


@dataclass
class Fit:
    fair: pd.Series                # 적정환율 (베타가 있는 날만)
    alpha: pd.Series               # 그날 쓰인 상수항
    beta: pd.DataFrame             # 그날 쓰인 베타 (index = 날짜, 열 = 변수)
    est_dates: list                # 추정일 τ 목록
    last: dict                     # 마지막 추정: tau, alpha, beta, se, t, r2, neff, w_sd, half


def week_ends(idx: pd.DatetimeIndex) -> np.ndarray:
    """각 주(월~일)의 마지막 영업일 위치."""
    wk = idx.to_period("W-SUN")
    last = pd.Series(np.arange(len(idx)), index=wk).groupby(level=0).max().to_numpy()
    return np.sort(last)


def _wls(X: np.ndarray, y: np.ndarray, w: np.ndarray):
    sw = np.sqrt(w)
    Xa = np.column_stack([np.ones(len(y)), X])
    b, *_ = np.linalg.lstsq(Xa * sw[:, None], y * sw, rcond=None)
    return b, Xa


def hac_se(Xa: np.ndarray, e: np.ndarray, w: np.ndarray, lag: int = NW_LAG) -> np.ndarray:
    """√w 로 변환한 회귀의 잔차에 뉴이-웨스트(바틀렛) 표준오차."""
    sw = np.sqrt(w)
    Z, u = Xa * sw[:, None], e * sw
    keep = w > 1e-12
    Z, u = Z[keep], u[keep]
    S = (Z * u[:, None]).T @ (Z * u[:, None])
    for L in range(1, lag + 1):
        g = (Z[L:] * u[L:, None]).T @ (Z[:-L] * u[:-L, None])
        S += (1 - L / (lag + 1)) * (g + g.T)
    B = np.linalg.pinv(Z.T @ Z)
    return np.sqrt(np.clip(np.diag(B @ S @ B), 0, None))


def fit_weekly(df: pd.DataFrame, cols: list[str], half: float | None = 1.0, window: int | None = None,
               se: bool = True) -> Fit:
    """매주 재추정. window=None → 2007~τ 전 기간 지수 가중, window=N → 최근 N영업일 동일 가중(기존 모형 3)."""
    idx = df.index
    X, y = df[cols].to_numpy(float), df["s"].to_numpy(float)
    yrs = ((idx - idx[0]).days / 365.25).to_numpy()
    ends = [j for j in week_ends(idx) if j + 1 >= MIN_ROWS]
    n, k = len(y), len(cols)
    A = np.full(n, np.nan)
    Bt = np.full((n, k), np.nan)
    last = {}
    for i, j in enumerate(ends):
        lo = 0 if window is None else max(0, j + 1 - window)
        if window is None and half is not None:
            w = 0.5 ** ((yrs[j] - yrs[lo:j + 1]) / half)
        else:
            w = np.ones(j + 1 - lo)
        b, Xa = _wls(X[lo:j + 1], y[lo:j + 1], w)
        nxt = ends[i + 1] if i + 1 < len(ends) else n - 1
        A[j + 1:nxt + 1] = b[0]
        Bt[j + 1:nxt + 1] = b[1:]
        if i == len(ends) - 1:
            e = y[lo:j + 1] - Xa @ b
            yb = np.average(y[lo:j + 1], weights=w)
            r2 = 1 - np.sum(w * e ** 2) / np.sum(w * (y[lo:j + 1] - yb) ** 2)
            mu = np.average(X[lo:j + 1], axis=0, weights=w)
            sd = np.sqrt(np.average((X[lo:j + 1] - mu) ** 2, axis=0, weights=w))
            sev = hac_se(Xa, e, w) if se else np.full(k + 1, np.nan)
            last = {"tau": idx[j], "alpha": b[0], "beta": pd.Series(b[1:], index=cols), "se": pd.Series(sev[1:], index=cols),
                    "t": pd.Series(b[1:] / sev[1:], index=cols), "r2": float(r2), "neff": float(w.sum() ** 2 / (w ** 2).sum()),
                    "w_sd": pd.Series(sd, index=cols), "half": half}
    fair = pd.Series(A + np.einsum("ij,ij->i", np.nan_to_num(Bt), X), index=idx)
    fair[np.isnan(A)] = np.nan
    return Fit(fair=fair.dropna(), alpha=pd.Series(A, index=idx).dropna(),
               beta=pd.DataFrame(Bt, index=idx, columns=cols).dropna(), est_dates=[idx[j] for j in ends], last=last)


def in_rmse(s: pd.Series, f: pd.Series) -> float:
    g = (s - f).dropna()
    g = g[(g.index >= IS_START) & (g.index <= IS_END)]
    return float(np.sqrt(np.mean(g ** 2)))


def pick_half(df: pd.DataFrame, cols: list[str]) -> tuple[float | None, dict]:
    table = {}
    for h in HALVES:
        f = fit_weekly(df, cols, half=h, se=False).fair
        table[h] = in_rmse(df["s"], f)
    best = min(table, key=table.get)
    return best, table


def label(h: float | None) -> str:
    return "없음(동일)" if h is None else (f"{h:g}년")


# ── 검증 ────────────────────────────────────────────────────────────────────
def _ols_nw(y: np.ndarray, x: np.ndarray, lag: int):
    X = np.column_stack([np.ones(len(x)), x])
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b
    se = hac_se(X, e, np.ones(len(y)), lag)
    return b, se


def tracking(s: pd.Series, f: pd.Series) -> dict:
    g = (s - f).dropna()
    ins = g[(g.index >= IS_START) & (g.index <= IS_END)]
    oos = g[g.index > IS_END]
    so, fo = s.reindex(oos.index), f.reindex(oos.index)
    return {"in_rmse": float(np.sqrt(np.mean(ins ** 2))), "in_mean": float(ins.mean()),
            "out_rmse": float(np.sqrt(np.mean(oos ** 2))) if len(oos) else np.nan,
            "out_mae": float(oos.abs().mean()) if len(oos) else np.nan, "out_mean": float(oos.mean()) if len(oos) else np.nan,
            "chg_corr": float(so.diff(20).corr(fo.diff(20))) if len(oos) > 40 else np.nan,
            "lvl_corr": float(so.corr(fo)) if len(oos) > 2 else np.nan, "n_out": int(len(oos))}


def conv(s: pd.Series, f: pd.Series, oos: bool = True) -> dict:
    """되돌림: Δs = a_s + b_s g, Δf = a_f + b_f g, 실제가 메운 몫 = −b_s/(b_f − b_s)."""
    idx = f.index
    sv, fv = s.reindex(idx).to_numpy(), f.to_numpy()
    out = {}
    for h in HS_CONV:
        if len(idx) <= h:
            continue
        g = sv[:-h] - fv[:-h]
        ds, df_ = sv[h:] - sv[:-h], fv[h:] - fv[:-h]
        d0, d1 = idx[:-h], idx[h:]
        m = (d0 > IS_END) if oos else ((d0 >= IS_START) & (d1 <= IS_END))
        if m.sum() < 30:
            continue
        bs, ses = _ols_nw(ds[m], g[m], h)
        bf, _ = _ols_nw(df_[m], g[m], h)
        den = bf[1] - bs[1]
        out[h] = {"b_s": float(bs[1]), "t_s": float(bs[1] / ses[1]) if ses[1] > 0 else np.nan, "b_f": float(bf[1]),
                  "share": float(-bs[1] / den) if abs(den) > 1e-12 else np.nan, "n": int(m.sum())}
    return out


def forecast(s: pd.Series, f: pd.Series, h: int) -> dict:
    """s_{t+h} − s_t = a + b g_t (표본 안 추정) → 표본 외에서 랜덤워크와 비교 (RMSE 비, Clark-West t, 적중률)."""
    idx = f.index
    sv, fv = s.reindex(idx).to_numpy(), f.to_numpy()
    if len(idx) <= h:
        return {}
    g, ds = sv[:-h] - fv[:-h], sv[h:] - sv[:-h]
    d0, d1 = idx[:-h], idx[h:]
    ins = (d0 >= IS_START) & (d1 <= IS_END)
    oos = d0 > IS_END
    if ins.sum() < 50 or oos.sum() < 20:
        return {}
    b, se = _ols_nw(ds[ins], g[ins], h)
    pred = b[0] + b[1] * g[oos]
    y = ds[oos]
    e_m, e_rw = y - pred, y
    adj = e_rw ** 2 - (e_m ** 2 - pred ** 2)
    X1 = np.ones((len(adj), 1))
    cw_se = hac_se(X1, adj - adj.mean(), np.ones(len(adj)), h)[0]
    nz = y != 0
    return {"b": float(b[1]), "t_b": float(b[1] / se[1]) if se[1] > 0 else np.nan,
            "rmse_m": float(np.sqrt(np.mean(e_m ** 2))), "rmse_rw": float(np.sqrt(np.mean(e_rw ** 2))),
            "ratio": float(np.sqrt(np.mean(e_m ** 2)) / np.sqrt(np.mean(e_rw ** 2))),
            "r2_oos": float(1 - np.mean(e_m ** 2) / np.mean(e_rw ** 2)),
            "cw_t": float(adj.mean() / cw_se) if cw_se > 0 else np.nan,
            "hit": float(np.mean(np.sign(pred[nz]) == np.sign(y[nz])) * 100), "up": float(np.mean(y[nz] > 0) * 100),
            "n": int(oos.sum())}


def fixed_ols(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    """2022년까지로 계수를 고정한 같은 변수 OLS — 비교용."""
    ins = df[df.index <= IS_END]
    Xa = np.column_stack([np.ones(len(ins)), ins[cols].to_numpy(float)])
    b, *_ = np.linalg.lstsq(Xa, ins["s"].to_numpy(float), rcond=None)
    return pd.Series(b[0] + df[cols].to_numpy(float) @ b[1:], index=df.index)


def shares(last: dict) -> pd.Series:
    """가중치 비중 = |β| × 가중 표준편차(1σ 영향) ÷ 합."""
    imp = (last["beta"] * last["w_sd"]).abs()
    return (imp / imp.sum()).sort_values(ascending=False)


def week_contrib(df: pd.DataFrame, fit: Fit, back: int = 5) -> tuple[pd.Series, float]:
    """1주간 적정환율 변화 = 가중치 변경(베타 교체) + Σ β_new × Δx."""
    d1, d0 = fit.fair.index[-1], fit.fair.index[-1 - back]
    cols = list(fit.beta.columns)
    b1, b0 = fit.beta.loc[d1], fit.beta.loc[d0]
    a1, a0 = fit.alpha.loc[d1], fit.alpha.loc[d0]
    x1, x0 = df.loc[d1, cols], df.loc[d0, cols]
    reweight = (a1 + (b1 * x0).sum()) - (a0 + (b0 * x0).sum())
    parts = b1 * (x1 - x0)
    out = pd.concat([pd.Series({"_w": reweight}), parts])
    return out, float(fit.fair.loc[d1] - fit.fair.loc[d0])
