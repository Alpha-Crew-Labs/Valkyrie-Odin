"""달러인덱스(DXY) 범위 전망 — 참고 패널 (원/달러 방향 확률에는 쓰지 않는다).

원/달러 밴드와 같은 엔진: 일별 로그수익률 변동성 = GARCH(1,1) 50% + EWMA(.94/.99) 50%, h일 누적 σ × 최근 8년 표준화 수익률의
경험분위수. 방향 신호는 넣지 않는다(중심 이동 = 분위수에 담긴 과거 추세뿐) — 주요 통화지수 방향은 랜덤워크를 넘기 어렵다.
DXY 계열은 서울 15:30 기준 전일 뉴욕 종가(데이터셋 align 규칙 그대로).

원/달러 연결: 현재 STFV(롤링 2년) 계수로 'DXY 가 그 분위수에 가면' 원/달러 조건부 수준(engine.scenario, 다른 드라이버 불변).
검증: 2010~ 매월 그 시점까지 자료로만 분위수를 다시 잡아 50%·80% 범위 적중률을 계산(표본외).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import engine as E
from . import vol as V

HS = (5, 20, 60)
LEVELS = (0.10, 0.25, 0.50, 0.75, 0.90)


@dataclass
class DxyOutlook:
    asof: pd.Timestamp
    level: float
    table: pd.DataFrame                      # index h: q0.1..q0.9 (DXY), krw_lo/krw_mid/krw_hi(조건부 원/달러), sigma_pct
    fan: pd.DataFrame                        # 0..FAN_DAYS 일 × 분위수
    fan_dates: pd.DatetimeIndex
    hist: pd.Series
    coverage: pd.DataFrame = field(default_factory=pd.DataFrame)   # 표본외 50%/80% 적중
    beta: float = np.nan


def build(fc: E.Forecast, start_bt: str = "2010-01-01") -> DxyOutlook | None:
    s = fc.daily["DXY"].dropna()
    if len(s) < 1500:
        return None
    p = np.log(s) * 100
    r = p.diff().dropna()
    params = V.garch_params_by_year(r)
    osv = V.one_step_var(r, params)
    zero = pd.Series(0.0, index=p.index)
    calibs, rows, cov = {}, [], []
    t = p.index[-1]
    level = float(s.iloc[-1])
    beta = float(fc.sf.betas.dropna().iloc[-1]["DXY"])
    for h in HS:
        sig = np.sqrt(V.horizon_var(osv, h)).reindex(p.index)
        fwd = p.shift(-h) - p
        cal = E.calibrate(zero, fwd, sig, h)
        calibs[h] = cal
        sg = float(sig.loc[t])
        q = {lv: level * np.exp(cal.qz[lv] * sg / 100) for lv in LEVELS}
        row = {"h": h, "label": E.HORIZONS[h], "sigma_pct": sg} | {f"q{lv}": v for lv, v in q.items()}
        row["krw_base"] = E.scenario(fc, {}, h)["level"]          # 드라이버 불변(괴리만 감쇠)
        for nm, lv in (("krw_lo", 0.10), ("krw_mid", 0.50), ("krw_hi", 0.90)):
            row[nm] = E.scenario(fc, {"DXY": q[lv]}, h)["level"]
        rows.append(row)
        # 표본외 적중 (매월 재보정)
        idx = sig.loc[start_bt:].dropna().index.intersection(fwd.dropna().index)
        months = pd.Series(idx, index=idx).groupby(idx.to_period("M")).first()
        hit50, hit80, n = 0, 0, 0
        for per, d0 in months.items():
            c = E.calibrate(zero, fwd, sig, h, upto=d0 - pd.Timedelta(days=1))
            days = idx[idx.to_period("M") == per]
            z = (fwd.loc[days] / sig.loc[days]).to_numpy()
            hit50 += int(((z >= c.qz[0.25]) & (z <= c.qz[0.75])).sum())
            hit80 += int(((z >= c.qz[0.10]) & (z <= c.qz[0.90])).sum())
            n += len(days)
        cov.append({"h": h, "50%": hit50 / n if n else np.nan, "80%": hit80 / n if n else np.nan, "n": n})
    table = pd.DataFrame(rows).set_index("h")
    days = np.arange(1, E.FAN_DAYS + 1)
    sig_d = V.fan_sigma(osv.loc[t], days)
    fan = {0: {lv: level for lv in LEVELS}}
    for d, sd in zip(days, sig_d):
        fan[int(d)] = {lv: level * np.exp(E._qinterp(calibs, int(d), lv) * sd / 100) for lv in LEVELS}
    return DxyOutlook(asof=t, level=level, table=table, fan=pd.DataFrame(fan).T,
                      fan_dates=pd.bdate_range(t, periods=E.FAN_DAYS + 1), hist=s.iloc[-260:],
                      coverage=pd.DataFrame(cov).set_index("h"), beta=beta)
