"""예측 엔진 — 시계별 방향 확률·기대 변화·분위수 밴드 + 팬차트.

calibrate(): 방향 점수(score) → 상승확률(로지스틱, 절편 0) · 기대변화(z 기울기, 절편 0) · 표준화 수익률 분위수.
  ※ 절편 0 = 추세(드리프트) 가정 없음. 학습은 'asof − h' 까지 실현된 자료만, 최근 8년 (백테스트와 같은 함수).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import features as Fe
from . import vol as V

HORIZONS = {1: "1일", 5: "1주", 20: "1개월", 60: "3개월"}
QLEVELS = [0.025, 0.05, 0.10, 0.16, 0.25, 0.50, 0.75, 0.84, 0.90, 0.95, 0.975]
CAL_START = "2006-01-01"
GRID = np.linspace(0.005, 0.995, 199)
# 보정 방식 (2010~ 표본외 비교: 확장창은 2008 위기 표본에 끌려 2010~19년 부호가 뒤집힘 → 롤링 8년 + 하한 0 채택.
#   1개월 AUC 0.519→0.591, 판단일 적중 51%→60%(판단 비중 57%), 60일 MAE 랜덤워크 대비 41.1→38.6원)
CAL_YEARS = 8               # 보정 창 (년, None = 전체 확장창)
CAL_FLOOR = True            # 기울기 음수 → 0 (최근 8년 신호가 사전 부호와 반대면 '판단 보류' = 50%)
CAL_PRIOR = None            # (k, b) 고정 사전값 — 지정 시 학습 안 함 (비교용)
FAN_DAYS = 65
OC_WIN, OC_QWIN = 500, 2000     # 시가→종가 분산 비중 창 · 표준화 분위수 창 (영업일, 모두 과거만)


def weights_for(h: int) -> int:
    """시계 → 가중치 세트: 1·5일 → WEIGHTS[5], 20일 → [20], 60일 → [60].
    (2026-10-22 수정: 이전엔 5일이 [20] 을 썼다. 고친 뒤 2010~22 AUC 동일, 2023~ 홀드아웃 +0.010)"""
    return 5 if h <= 5 else (20 if h < 60 else 60)


@dataclass
class Calib:
    h: int
    k: float                    # 로지스틱 기울기  P(up) = 1/(1+exp(-k·score))
    b: float                    # 기대 z = b·score
    qz: dict[float, float]      # 표준화 수익률 경험분위수
    n: int
    grid: np.ndarray | None = None   # 0.5%~99.5% 분위수 (임의 레벨 확률용)


def calibrate(score: pd.Series, fwd: pd.Series, sig: pd.Series, h: int, upto: pd.Timestamp | None = None,
              start: str = CAL_START) -> Calib:
    """upto 시점에 실현이 끝난 표본(t ≤ upto 의 h 영업일 전)만 사용."""
    D = pd.concat([score.rename("s"), fwd.rename("f"), sig.rename("sig")], axis=1).loc[start:].dropna()
    if upto is not None:
        pos = D.index.searchsorted(upto, side="right")       # upto 까지의 행
        D = D.iloc[:max(0, pos - h)]
    if CAL_YEARS and len(D):
        D = D.loc[D.index[-1] - pd.DateOffset(years=CAL_YEARS):]
    if len(D) < 250:
        return Calib(h, 0.0, 0.0, {q: float(np.quantile(np.random.default_rng(0).standard_normal(5000), q)) for q in QLEVELS}, len(D))
    z = (D.f / D.sig).clip(-8, 8)
    s = D.s.to_numpy()
    yb = (D.f > 0).to_numpy().astype(float)
    # 1-파라미터 로지스틱 (뉴턴법, 약한 L2)
    k = 0.0
    for _ in range(30):
        pr = 1 / (1 + np.exp(-k * s))
        g = np.sum((yb - pr) * s) - 1.0 * k
        H = -np.sum(pr * (1 - pr) * s * s) - 1.0
        step = g / H
        k -= step
        if abs(step) < 1e-8:
            break
    b = float(np.sum(s * z.to_numpy()) / np.sum(s * s)) if np.sum(s * s) > 0 else 0.0
    if CAL_FLOOR:
        k, b = max(k, 0.0), max(b, 0.0)
    if CAL_PRIOR:
        k, b = CAL_PRIOR
    qz = {q: float(np.quantile(z, q)) for q in QLEVELS}
    return Calib(h, float(k), b, qz, len(D), np.quantile(z, GRID))


def prob_up(cal: Calib, score: float) -> float:
    return float(1 / (1 + np.exp(-cal.k * score)))


@dataclass
class Forecast:
    asof: pd.Timestamp
    spot: float
    table: pd.DataFrame                   # index h: score·prob_up·mu·sigma·q*
    fan: pd.DataFrame                     # index 일수 0..: 분위수 가격
    fan_dates: pd.DatetimeIndex
    signals: pd.DataFrame                 # 신호 이력 (z)
    scores: pd.DataFrame                  # 시계별 합성 점수 이력
    sf: Fe.Stfv
    ctx: dict
    calibs: dict[int, Calib]
    osv: pd.DataFrame
    hvar: dict[int, pd.Series]
    daily: pd.DataFrame
    raw: dict = field(default_factory=dict)
    status: list = field(default_factory=list)
    errors: dict = field(default_factory=dict)
    bt: dict | None = None
    garch_params: dict = field(default_factory=dict)
    oc_ratio: float = 0.5                                      # 시가→종가 분산 / 종가→종가 분산
    oc_qz: dict = field(default_factory=dict)                  # 시가→종가 표준화 수익률 분위수
    oc_grid: np.ndarray | None = None
    funding: object | None = None                              # funding.Funding (참고 패널, 모형 미사용)
    dxy: object | None = None                                  # dxy.DxyOutlook (달러인덱스 범위 참고 패널, 모형 미사용)
    fundamentals: object | None = None                         # fundamentals.Fundamentals (국제수지·REER 참고 패널, 모형 미사용)

    @property
    def month_end_days(self) -> int:
        me = (self.asof + pd.offsets.BMonthEnd(0))
        n = len(pd.bdate_range(self.asof + pd.Timedelta(days=1), me))
        return n if n > 0 else len(pd.bdate_range(self.asof + pd.Timedelta(days=1), self.asof + pd.offsets.BMonthEnd(1)))

    def band(self, h: int, lo: float, hi: float) -> tuple[float, float]:
        row = self.table.loc[h]
        return float(row[f"q{lo}"]), float(row[f"q{hi}"])

    def fan_at(self, d: int) -> pd.Series:
        return self.fan.loc[min(d, self.fan.index[-1])]


def model_inputs(daily: pd.DataFrame):
    sf = Fe.stfv(daily)
    S = Fe.signals(daily, sf)
    r = np.log(daily["USDKRW"]).diff() * 100
    params = V.garch_params_by_year(r)
    osv = V.one_step_var(r, params)
    return sf, S, r, params, osv


def _qinterp(calibs: dict[int, Calib], d: int, q: float) -> float:
    hs = sorted(calibs)
    x = np.log(hs)
    y = [calibs[h].qz[q] for h in hs]
    return float(np.interp(np.log(max(d, 1)), x, y))


def forecast(ds, asof: str | pd.Timestamp | None = None, bt: dict | None = None) -> Forecast:
    daily = ds.daily
    if asof is not None:
        daily = daily.loc[:pd.Timestamp(asof)]
    sf, S, r, params, osv = model_inputs(daily)
    p = np.log(daily["USDKRW"]) * 100
    t = daily["USDKRW"].dropna().index[-1]
    spot = float(daily.loc[t, "USDKRW"])
    scores, calibs, hvar, rows = {}, {}, {}, []
    for h in HORIZONS:
        sc = Fe.composite(S, weights_for(h))
        scores[h] = sc
        hv = V.horizon_var(osv, h)
        hvar[h] = hv
        sig = np.sqrt(hv)
        fwd = p.shift(-h) - p
        cal = calibrate(sc, fwd, sig, h)            # 미실현(마지막 h 행)은 fwd NaN 으로 이미 빠짐 — 백테스트와 같은 1회 절단
        calibs[h] = cal
        s_now = float(sc.loc[t]) if np.isfinite(sc.loc[t]) else 0.0
        sg = float(sig.loc[t])
        mu = cal.b * s_now * sg                       # 기대 로그변화 (%)
        row = {"h": h, "label": HORIZONS[h], "score": s_now, "prob_up": prob_up(cal, s_now), "mu_pct": mu,
               "sigma_pct": sg, "exp_level": spot * np.exp(mu / 100)}
        for q in QLEVELS:
            row[f"q{q}"] = spot * np.exp((mu + cal.qz[q] * sg) / 100)
        rows.append(row)
    table = pd.DataFrame(rows).set_index("h")

    # 팬차트: 1..FAN_DAYS 영업일. μ 는 시계 사이 선형 보간, 분위수는 log(h) 보간
    days = np.arange(1, FAN_DAYS + 1)
    sig_d = V.fan_sigma(osv.loc[t], days)
    hs = list(HORIZONS)
    mus = np.interp(days, [0] + hs, [0.0] + [table.loc[h, "mu_pct"] for h in hs])
    fan = {0: {q: spot for q in QLEVELS}}
    for d, sd, m in zip(days, sig_d, mus):
        fan[int(d)] = {q: spot * np.exp((m + _qinterp(calibs, int(d), q) * sd) / 100) for q in QLEVELS}
    fan = pd.DataFrame(fan).T
    fan_dates = pd.bdate_range(t, periods=FAN_DAYS + 1)
    oc_ratio, oc_qz, oc_grid = _open_close_stats(daily, hvar[1])
    return Forecast(asof=t, spot=spot, table=table, fan=fan, fan_dates=fan_dates, signals=S,
                    scores=pd.DataFrame(scores), sf=sf, ctx=Fe.context(daily), calibs=calibs, osv=osv, hvar=hvar,
                    daily=daily, raw=getattr(ds, "raw", {}), status=getattr(ds, "status", []),
                    errors=getattr(ds, "errors", {}), bt=bt, garch_params=params,
                    oc_ratio=oc_ratio, oc_qz=oc_qz, oc_grid=oc_grid)


# ── 장중 재앵커: 시가(또는 현재가) 기준 '오늘 종가' 밴드 ──────────────────────────────
# 검증(research/final_checks.py): 시가 기준 밴드는 전일 종가 기준보다 80% 폭 −32%(19.8→13.5원), MAE −28%,
#   80%·95% 적중 78.3%·94.7% (2023~ 홀드아웃).  방향(중심 이동)은 시가 이후 예측력이 없어 중심 = 기준가.
def _open_close_stats(daily: pd.DataFrame, hv1: pd.Series):
    lc = np.log(daily["USDKRW"]) * 100
    lo = np.log(daily["KRW_OPEN"]) * 100 if "KRW_OPEN" in daily else None
    if lo is None or lo.notna().sum() < 600:
        z = np.random.default_rng(0).standard_normal(5000)
        return 0.5, {q: float(np.quantile(z, q)) for q in QLEVELS}, np.quantile(z, GRID)
    oc, cc = lc - lo, lc.diff()
    ratio = float(oc.pow(2).tail(OC_WIN).mean() / cc.pow(2).tail(OC_WIN).mean())
    # 표준화: 그날 시가→종가 / (전일 종가 시점 1일 σ × √비중) — 비중은 '그 전날까지' 500일
    rr = (oc.pow(2).rolling(OC_WIN, min_periods=250).mean() / cc.pow(2).rolling(OC_WIN, min_periods=250).mean()).shift(1)
    z = (oc / (np.sqrt(hv1).shift(1) * np.sqrt(rr))).dropna().tail(OC_QWIN).clip(-8, 8)
    return ratio, {q: float(np.quantile(z, q)) for q in QLEVELS}, np.quantile(z, GRID)


def intraday_band(fc: Forecast, price: float, remaining: float = 1.0) -> dict[float, float]:
    """기준가(시가·현재가) → 오늘 종가 분위수.  remaining = 남은 장중 분산 비율(시가 = 1, 근사: 시간 비례)."""
    sd = float(fc.table.loc[1, "sigma_pct"]) * np.sqrt(fc.oc_ratio * max(remaining, 1e-6))
    return {q: price * np.exp(fc.oc_qz[q] * sd / 100) for q in QLEVELS}


def intraday_prob_above(fc: Forecast, price: float, level: float, remaining: float = 1.0) -> float:
    sd = float(fc.table.loc[1, "sigma_pct"]) * np.sqrt(fc.oc_ratio * max(remaining, 1e-6))
    z = np.log(level / price) * 100 / sd
    return float(1 - np.interp(z, fc.oc_grid, GRID, left=0.0, right=1.0))


def session_remaining(now: pd.Timestamp) -> float:
    """서울 정규장 09:00~15:30 중 남은 비율 (KST 기준 시각). 분산이 시간에 비례한다는 근사.
    장 전·장 후·주말 = 1 (다음 대상 종가는 그 날 시가부터). 공휴일은 구분하지 않는다."""
    if now.weekday() >= 5:
        return 1.0
    open_, close_ = now.normalize() + pd.Timedelta(hours=9), now.normalize() + pd.Timedelta(hours=15, minutes=30)
    if now <= open_ or now >= close_:
        return 1.0
    return float((close_ - now) / (close_ - open_))


def yahoo_anchor(fc: Forecast) -> tuple[float, pd.Timestamp] | None:
    """기준일(asof) 다음 영업일 날짜의 Yahoo KRW=X 시세 — 일봉 ≈ 그날 서울 시가 무렵 값(2015~).
    asof 이후 ~ 다음 영업일까지만 보므로 과거 재현에서 목표일 이후 값을 쓰지 않는다. 없으면 None."""
    off = fc.raw.get("KRW_OFF") if isinstance(fc.raw, dict) else None
    if off is None or not len(off):
        return None
    nxt = fc.asof + pd.offsets.BDay(1)
    o = off.loc[(off.index > fc.asof) & (off.index <= nxt)].dropna()
    return (float(o.iloc[-1]), o.index[-1]) if len(o) else None


def prob_above(fc: Forecast, h: int, level: float) -> float:
    """h 영업일 뒤 종가가 level 을 넘을 확률 (경험분위수 보간, 꼬리는 0.5%/99.5% 에서 자름)."""
    cal = fc.calibs[h]
    r = fc.table.loc[h]
    z = (np.log(level / fc.spot) * 100 - r.mu_pct) / r.sigma_pct
    grid = cal.grid if cal.grid is not None else np.array([cal.qz[q] for q in QLEVELS])
    levels = GRID if cal.grid is not None else np.array(QLEVELS)
    return float(1 - np.interp(z, grid, levels, left=0.0, right=1.0))


# ── 시나리오: 드라이버 가정 → 적정가 → 원/달러 ─────────────────────────────────────
def scenario(fc: Forecast, targets: dict[str, float], h: int = 20) -> dict:
    """targets: {'DXY': 103, 'CNY': 7.1, 'KOSPI': 5500, 'SPREAD': 1.0, 'VIX': 25} (빠진 키는 현재값 유지).
    결과 = 현재 계수 × 드라이버 변화 + 괴리의 AR(1) 감쇠(반감기) — 조건부 예측 (드라이버를 알면 이 정도)."""
    sf = fc.sf
    t = sf.X.dropna().index[-1]
    b = sf.betas.loc[t]
    x0 = sf.X.loc[t]
    dlog = 0.0
    contrib = {}
    for k in Fe.STFV_DRIVERS:
        if k not in targets or targets[k] is None:
            contrib[k] = 0.0
            continue
        x1 = np.log(targets[k]) if k in Fe.LOG_DRIVERS else targets[k]
        c = float(b[k] * (x1 - x0[k]))
        contrib[k] = c * 100
        dlog += c
    mis0 = float(sf.mis.loc[t])
    decay = 0.5 ** (h / sf.half_life) if np.isfinite(sf.half_life) and sf.half_life > 0 else 1.0
    fv1 = float(sf.fv.loc[t]) * np.exp(dlog)
    lvl = fv1 * np.exp(mis0 * decay)
    # 조건부 불확실성: 드라이버를 알 때 남는 괴리 변동 (괴리의 h일 변화 표준편차)
    resid_sd = float((sf.mis - sf.mis.shift(h)).loc[:t].tail(750).std() * 100)
    return {"level": lvl, "fv": fv1, "mis_now_pct": mis0 * 100, "mis_h_pct": mis0 * decay * 100,
            "contrib_pct": contrib, "resid_sd_pct": resid_sd,
            "band80": (lvl * np.exp(-1.2816 * resid_sd / 100), lvl * np.exp(1.2816 * resid_sd / 100))}
