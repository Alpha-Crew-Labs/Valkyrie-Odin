"""의사-실시간(표본외) 백테스트 — 2010년~: 매월 첫 영업일에 그때까지 실현된 자료로만 보정(calibrate)하고
그 달의 매 영업일 예측을 실제와 비교.  신호·STFV·GARCH 는 원래부터 인과적(t 이전 자료만).

결과(data_cache/backtest)는 데이터 마지막 날짜가 같으면 다시 쓰고, 바뀌면 다시 계산 (~20초).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import engine as E
from . import features as Fe
from .settings import get_logger
from .sources import cache

log = get_logger(__name__)
NAMESPACE = "backtest"
OOS_START = "2010-01-01"
VERSION = 5          # 5: weights_for(5) → WEIGHTS[5] 수정


def run(daily: pd.DataFrame, weights: dict | None = None, start: str = OOS_START) -> pd.DataFrame:
    """행 = (날짜, h): prob, score, mu, sigma, 분위수 가격, 실제 미래값."""
    sf, S, r, params, osv = E.model_inputs(daily)
    p = np.log(daily["USDKRW"]) * 100
    spot = daily["USDKRW"]
    out = []
    for h in E.HORIZONS:
        w = (weights or {}).get(h)
        if w is not None:
            num = sum(S[k].fillna(0) * v for k, v in w.items())
            den = sum(S[k].notna() * v for k, v in w.items())
            sc = num / den.replace(0, np.nan)
        else:
            sc = Fe.composite(S, E.weights_for(h))
        sig = np.sqrt(E.V.horizon_var(osv, h))
        fwd = p.shift(-h) - p
        idx = sc.loc[start:].dropna().index
        months = pd.Series(idx, index=idx).groupby(idx.to_period("M")).first()
        for per, d0 in months.items():
            cal = E.calibrate(sc, fwd, sig, h, upto=d0 - pd.Timedelta(days=1))
            days = idx[(idx.to_period("M") == per)]
            s = sc.loc[days].to_numpy()
            sg = sig.loc[days].to_numpy()
            mu = cal.b * s * sg
            rec = pd.DataFrame({"date": days, "h": h, "score": s, "prob": 1 / (1 + np.exp(-cal.k * s)), "mu": mu,
                                "sigma": sg, "spot": spot.loc[days].to_numpy(), "fwd": fwd.loc[days].to_numpy()})
            for q in E.QLEVELS:
                rec[f"z{q}"] = cal.qz[q]
            out.append(rec)
    df = pd.concat(out, ignore_index=True)
    df["real"] = df["spot"] * np.exp(df["fwd"] / 100)
    return df


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    from sklearn.metrics import roc_auc_score
    rows = []
    for h, g in df.dropna(subset=["fwd"]).groupby("h"):
        up = (g.fwd > 0).astype(float)
        zz = (g.fwd - g.mu) / g.sigma
        call = g[(g.prob - 0.5).abs() > 1e-6]                    # 판단 보류(50%) 제외
        conv = g[(g.prob - 0.5).abs() >= 0.05]
        r = {"h": h, "시계": E.HORIZONS[h], "n": len(g),
             "적중률(판단일)": float(((call.prob > 0.5) == (call.fwd > 0)).mean()) if len(call) else np.nan,
             "판단 비중": len(call) / len(g),
             "확신(±5%p) 적중률": float(((conv.prob > 0.5) == (conv.fwd > 0)).mean()) if len(conv) else np.nan,
             "확신 비중": len(conv) / len(g),
             "부호규칙 적중률": float(((g.score > 0) == (g.fwd > 0)).mean()),
             "AUC": float(roc_auc_score(up, g.prob)) if up.nunique() > 1 else np.nan,
             "IC": float(g[["score", "fwd"]].corr("spearman").iloc[0, 1]),
             "Brier": float(((g.prob - up) ** 2).mean()), "Brier(50%)": 0.25,
             "MAE(원)": float((g.spot * np.exp(g.mu / 100) - g.real).abs().mean()),
             "MAE 랜덤워크(원)": float((g.spot - g.real).abs().mean())}
        for lo, hi, nm in ((0.25, 0.75, "50%"), (0.10, 0.90, "80%"), (0.05, 0.95, "90%"), (0.025, 0.975, "95%")):
            r[f"{nm} 적중"] = float(((zz >= g[f"z{lo}"]) & (zz <= g[f"z{hi}"])).mean())
        r["80% 폭(원)"] = float((g.spot * (np.exp((g.mu + g["z0.9"] * g.sigma) / 100)
                                          - np.exp((g.mu + g["z0.1"] * g.sigma) / 100))).mean())
        rows.append(r)
    return pd.DataFrame(rows).set_index("h")


def by_year(df: pd.DataFrame) -> pd.DataFrame:
    g = df.dropna(subset=["fwd"]).copy()
    g["hit"] = ((g.prob > 0.5) == (g.fwd > 0)).where((g.prob - 0.5).abs() > 1e-6)
    zz = (g.fwd - g.mu) / g.sigma
    g["in80"] = (zz >= g["z0.1"]) & (zz <= g["z0.9"])
    t = g.groupby([g.date.dt.year, "h"]).agg(hit=("hit", "mean"), in80=("in80", "mean")).unstack("h")
    t.columns = [f"{'적중' if a == 'hit' else '80%적중'} {E.HORIZONS[b]}" for a, b in t.columns]
    return t


def signal_ic(S: pd.DataFrame, daily: pd.DataFrame, start: str = "2008-01-01") -> pd.DataFrame:
    """신호별 순위상관(IC)과 연도별 부호 일관성 — 부호가 고정이라 전 구간이 사실상 표본외."""
    p = np.log(daily["USDKRW"])
    rows = []
    for k in S.columns:
        r = {"신호": Fe.SIGNALS.get(k, k)}
        for h in (5, 20, 60):
            df = pd.concat([S[k], p.shift(-h) - p], axis=1).dropna().loc[start:]
            df.columns = ["s", "f"]
            ic = df.corr("spearman").iloc[0, 1]
            yr = df.groupby(df.index.year).apply(lambda g: g.corr("spearman").iloc[0, 1])
            r[f"IC {E.HORIZONS[h]}"] = ic
            r[f"일관성 {E.HORIZONS[h]}"] = float((np.sign(yr) == np.sign(ic)).mean())
        rows.append(r)
    return pd.DataFrame(rows)


def ensure(ds, force: bool = False) -> dict:
    last = str(ds.last_date.date())
    meta = cache.read_meta(NAMESPACE, "records")
    if not force and meta.get("last") == last and meta.get("version") == VERSION:
        df = cache.load(NAMESPACE, "records")
        if df is not None:
            return _pack(df, ds)
    log.info("백테스트 계산 중 (%s) ...", last)
    df = run(ds.daily)
    cache.save(NAMESPACE, "records", df, {"last": last, "version": VERSION})
    return _pack(df, ds)


def _pack(df: pd.DataFrame, ds) -> dict:
    sf = Fe.stfv(ds.daily)
    S = Fe.signals(ds.daily, sf)
    return {"records": df, "summary": summarize(df), "by_year": by_year(df), "signal_ic": signal_ic(S, ds.daily)}
