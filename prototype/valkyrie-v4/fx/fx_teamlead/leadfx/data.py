"""원자료 수집 → 일별 패널 (팀장님 '방법론 v11' 의 변수 정의·시차 규칙을 공개 자료로 다시 만든다).

행 = 서울 외환시장 영업일(ECOS 731Y003 15:30 종가가 있는 날), 2007-01-02 ~.
그날 15:30 서울에서 알 수 없던 값은 쓰지 않는다:
  · 미국 자료(DGS2 · DXY · S&P500)는 t 이전 뉴욕 종가 (날짜 < t)
  · 국제수지(부채성증권 · 직접/증권투자 자산 · 경상수지)는 그달 말 + 40일부터
  · 관세청 순수출은 월간 = 다음 달 1일, 10일 속보 = 그달 11일 · 21일 (FLASH_FROM 이후)
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .settings import get_logger
from .sources import cache, ecos, fred, freesis, net, seibro, tradedata, yahoo

log = get_logger(__name__)

START = pd.Timestamp("2007-01-02")         # 회귀 첫 행
FETCH_START = "19991001"                   # 앞 구간: 28일 합 · 63일 증가율 · 12주 수익률 계산, 모멘텀 표본
BOP_LAG = pd.Timedelta(days=40)            # 국제수지: 그달 말 + 40일
FLASH_FROM = pd.Timestamp("2026-10-01")    # 관세청 10일 속보 반영 시작 (팀장님 원본과 같게 — 그 전은 월간만)
GROWTH_CAP = 1000.0                        # 3개월 증가율 ±1,000% 로 자름
SPREAD_AVG = 20                            # 코스피/S&P 스프레드 최근 20영업일 평균

COLS = ["x1", "x2", "x3", "x4", "x5", "x6", "dnx", "g3", "g4", "g5", "cum"]       # v11 회귀 11개
NAMES = {"x1": "한-미 2년 금리차", "x2": "달러인덱스", "x3": "외국인 채권 순투자", "x4": "개인 미국주식 순매수",
         "x5": "외국인 국내주식 순매수", "x6": "코스피/S&P500 스프레드", "dnx": "순수출 직전 발표 대비 증가분",
         "g3": "외국인 채권 3개월 증가율", "g4": "개인 미국주식 3개월 증가율", "g5": "외국인 주식 3개월 증가율",
         "cum": "누적 해외투자 − 누적 경상수지", "nx12": "관세청 순수출 12개월 합"}
SHORT = {"x1": "금리차", "x2": "달러인덱스", "x3": "외국인채권", "x4": "개인 미국주식", "x5": "외국인주식",
         "x6": "코스피/S&P", "dnx": "순수출 증가분", "g3": "채권 증가율", "g4": "미국주식 증가율",
         "g5": "국내주식 증가율", "cum": "누적 해외투자−경상수지", "nx12": "순수출"}
MOM_COLS = ["x1", "x2", "x3", "x4", "x5", "nx12"]                     # 모멘텀 6개 (증가분 · 코스피/S&P 제외)
# 기존 모형 3(상품수지 · 3년 창)은 2026-11-23 사용자 요청으로 화면 · 계산에서 뺐다.


@dataclass
class Panel:
    df: pd.DataFrame                       # index = 영업일, 열 = s + 변수들
    weekly: dict = field(default_factory=dict)    # 점수판용 주간 수급 (일별 원자료)
    nx_events: pd.DataFrame | None = None  # 관세청 순수출 발표 이력
    stale: dict = field(default_factory=dict)
    asof: pd.Timestamp | None = None
    full: pd.DataFrame | None = None       # 모멘텀용 긴 패널 (FETCH_START ~)


# ── 보조 ────────────────────────────────────────────────────────────────────
def _asof(s: pd.Series, dates: pd.DatetimeIndex, lag_days: int = 0) -> pd.Series:
    """dates 각 날짜에 '날짜 ≤ t − lag_days' 인 마지막 값 (lag_days=1 → t 이전 뉴욕 종가)."""
    s = s.dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")]
    if lag_days:
        s.index = s.index + pd.Timedelta(days=lag_days)
    out = s.reindex(s.index.union(dates)).ffill().reindex(dates)
    return out


def _known_from(s: pd.Series, avail: pd.DatetimeIndex, dates: pd.DatetimeIndex) -> pd.Series:
    """월간 값 s 가 avail 날짜부터 알려질 때, dates 각 날짜에 알던 마지막 값."""
    k = pd.Series(s.to_numpy(), index=avail).sort_index()
    return _asof(k, dates)


def _calendar_sum(daily: pd.Series, dates: pd.DatetimeIndex, days: int) -> pd.Series:
    """일별 흐름의 달력 days 일 합 (t−days+1 ~ t)."""
    d = daily.dropna()
    d = d.groupby(d.index).sum()
    full = d.reindex(pd.date_range(d.index.min(), max(d.index.max(), dates.max()), freq="D"), fill_value=0.0)
    roll = full.rolling(days, min_periods=1).sum()
    return roll.reindex(dates)


def _growth(x: pd.Series, n: int = 63) -> pd.Series:
    prev = x.shift(n)
    g = (x - prev) / prev.abs() * 100.0
    g[prev == 0] = np.sign(x - prev)[prev == 0] * GROWTH_CAP
    return g.clip(-GROWTH_CAP, GROWTH_CAP)


# ── 원자료 ──────────────────────────────────────────────────────────────────
def _ecos_d(stat: str, item: str, refresh: bool) -> pd.Series:
    return ecos.get_series(stat, item, "D", FETCH_START, refresh=refresh)


def _ecos_m(item: str, refresh: bool) -> pd.Series:
    return ecos.get_series("301Y013", item, "M", "199912", refresh=refresh, max_age_hours=12)


def kospi(refresh: bool = False) -> pd.Series:
    """코스피 종가 — Yahoo ^KS11 에서 빠진 날을 ECOS 802Y001(같은 KRX 종가)로 메운다. 한쪽이 실패하면 다른 쪽만 쓴다.

    Yahoo 는 가끔 하루가 통째로 빠진다 (2026-11-24 장중에 받으니 11-23 봉이 없어 11-20 값으로 계산됐다).
    2024~ 겹치는 703일은 두 출처 값이 같았다 (차이 0)."""
    parts = []
    for name, get in (("Yahoo", lambda: yahoo.get("^KS11", "1999-01-01", refresh=refresh)["close"]),
                      ("ECOS", lambda: _ecos_d("802Y001", "0001000", refresh))):
        try:
            parts.append(get().dropna())
        except Exception as e:  # noqa: BLE001
            log.warning("코스피 %s 실패 → 다른 출처만 사용: %s", name, e)
    if not parts:
        raise RuntimeError("코스피 종가를 받지 못함 (Yahoo · ECOS 모두 실패)")
    ks = parts[0]
    for p in parts[1:]:
        ks = ks.combine_first(p)
    return ks


def seibro_us(refresh: bool = False) -> pd.Series:
    """예탁원 외화주식 결제 — 미국 주식 일별 순매수(백만$, 결제일). 캐시 + 최근 45일만 다시 받아 잇는다."""
    key = "us_daily"
    if not refresh:
        df = cache.load("seibro", key, 6)
        if df is not None:
            return df["value"]
    have = cache.load("seibro", key, None)
    try:
        today = pd.Timestamp.today().normalize()
        if have is not None and len(have):
            fr = have.index.max() - pd.Timedelta(days=45)
            new = seibro.daily_net(fr.strftime("%Y%m%d"), today.strftime("%Y%m%d"), markets="US")
            s = pd.concat([have["value"][have.index < fr], new])
        else:
            s = seibro.daily_net("20050101", today.strftime("%Y%m%d"), markets="US")
        s = s[~s.index.duplicated(keep="last")].sort_index()
        cache.save_series("seibro", key, s, {"source": "SEIBro 외화주식 결제 (US)", "rows": int(len(s))})
        return s
    except Exception as e:  # noqa: BLE001
        if have is not None:
            log.warning("SEIBro 갱신 실패 → 캐시 사용: %s", e)
            net.note_stale("예탁원 외화주식 결제(SEIBro)", e, cache.read_meta("seibro", key).get("saved_at_utc"))
            return have["value"]
        raise


def freesis_daily(days: int = 420, refresh: bool = False, budget_s: float = 90.0) -> pd.Series:
    """금융투자협회 장외 채권 외국인 순매수(억원) 일별 — 점수판 '외국인 채권 순매수(주간)' 용.

    하루씩 조회해 캐시에 쌓는다(처음 한 번 1년여치, 이후엔 새 날만). 최근 4일은 매번 다시 받는다(잠정 → 확정).
    서버가 느린 날(요청당 10초 넘게)이 있어 한 번에 budget_s 초까지만 받고(최근 날부터), 나머지는 다음 실행 때 잇는다."""
    key = "fbond_daily"
    have = cache.load("freesis", key, None)
    today = pd.Timestamp.today().normalize()
    if not refresh:
        fresh = cache.load("freesis", key, 6)
        if fresh is not None:
            return fresh["value"].dropna()
    want = pd.bdate_range(today - pd.Timedelta(days=days), today)
    known = have["value"] if have is not None else pd.Series(dtype="float64")
    redo = set(pd.bdate_range(today - pd.Timedelta(days=4), today))
    # 빈 날(NaN)도 최근 14일 안이면 다시 묻는다 — 발표 전에 물어 비어 있던 날이 휴장일로 굳지 않게
    # (2026-11-19 수능일: 그날 오전에 물어 비었고, 4일이 지나 다시 묻지 않아 주간 합에서 빠졌다)
    redo |= {d for d, v in known.items() if pd.isna(v) and d >= today - pd.Timedelta(days=14)}
    todo = sorted((d for d in want if d not in known.index or d in redo), reverse=True)
    vals = dict(known.items())
    fails = 0
    t0 = time.monotonic()
    for i, d in enumerate(todo):
        if time.monotonic() - t0 > budget_s:
            log.warning("FreeSIS 응답이 느려 %d일 중 %d일만 받음 — 나머지는 다음 실행 때 이어 받는다", len(todo), i)
            break
        try:
            r = freesis.foreign_net(d, d)
            if r:
                vals[d] = float(r.get("합계"))
            elif d < today:
                vals[d] = np.nan                                     # 지난 날인데 비어 있음 = 휴장일
            else:
                vals.pop(d, None)                                    # 오늘 값은 아직 없음 → 적지 않고 다음에 다시 묻는다
        except Exception as e:  # noqa: BLE001
            fails += 1
            if fails >= 3:
                log.warning("FreeSIS 조회 실패 반복 → 중단: %s", e)
                net.note_stale("금융투자협회 FreeSIS", e, cache.read_meta("freesis", key).get("saved_at_utc"))
                break
    s = pd.Series(vals, dtype="float64").sort_index()
    s = s[s.index >= today - pd.Timedelta(days=days + 30)]
    cache.save_series("freesis", key, s, {"source": "FreeSIS 장외 외국인 순매수(합계, 억원)", "rows": int(len(s))})
    return s.dropna()


# ── 관세청 순수출: 발표 이력 → 12개월 합 · 직전 발표 대비 증가분 ───────────────
def nx_events(refresh: bool = False) -> pd.DataFrame:
    """발표마다 한 행: date(발표일), month, window(d10|d20|full), value(그 기간 순수출, 억$),
    level(그날 알던 12개월 합, 억$), delta(직전 발표 대비 12개월 합 변화 = Δnx).

    월간 m 은 다음 달 1일. FLASH_FROM 이후 달은 11일(1~10일) · 21일(1~20일) 속보도 발표로 친다:
      속보 때 12개월 합 = 직전 월간 12개월 합 − 작년 같은 달 × (경과일/그달 일수) + 올해 경과분."""
    mon = tradedata.get_monthly(refresh)
    tent = tradedata.get_tentative(refresh)
    nx = ((mon["CX"] - mon["CM"]) / 100.0).rename("nx")                      # 억$
    full = tent[tent["window"] == "full"].set_index("month")
    extra = ((full["exports"] - full["imports"]) / 100.0)
    nx = nx.combine_first(extra[~extra.index.isin(nx.index)]).sort_index()   # 아직 확정 전인 달은 1일 발표치
    flash = {(r.month, r.window): (r.exports - r.imports) / 100.0 for r in tent.itertuples() if r.window in ("d10", "d20")}
    rows = []
    months = nx.index[nx.index >= nx.index.min() + pd.DateOffset(months=12)]
    level = float(nx.loc[:months[0] - pd.DateOffset(months=1)].tail(12).sum()) if len(months) else 0.0
    last_month = nx.index.max()
    cur = last_month + pd.DateOffset(months=1)
    for m in list(months) + [cur]:
        lastyr = nx.get(m - pd.DateOffset(months=12), np.nan)
        dim = (m + pd.offsets.MonthEnd(0)).day
        base = level                                     # 직전 월간 확정 때의 12개월 합
        if m >= FLASH_FROM:
            for win, day in (("d10", 11), ("d20", 21)):
                v = flash.get((m, win))
                if v is None or np.isnan(lastyr):
                    continue
                new = base - lastyr * (int(win[1:]) / dim) + v
                rows.append({"date": m + pd.Timedelta(days=day - 1), "month": m, "window": win, "value": v,
                             "level": new, "delta": new - level})
                level = new
        if m in nx.index and not np.isnan(lastyr):
            new = base - lastyr + nx[m]
            rows.append({"date": m + pd.DateOffset(months=1), "month": m, "window": "full", "value": float(nx[m]),
                         "level": new, "delta": new - level})
            level = new
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True)


# ── 패널 ────────────────────────────────────────────────────────────────────
def build(refresh: bool = False) -> Panel:
    net.reset()
    s = _ecos_d("731Y003", "0000003", refresh).rename("s")
    fnb = (_ecos_d("802Y001", "0030000", refresh).fillna(0) + _ecos_d("802Y001", "0113000", refresh).fillna(0))
    end = min(s.index.max(), fnb.index.max())
    dates = s.index[(s.index >= pd.Timestamp(FETCH_START)) & (s.index <= end)]
    df = pd.DataFrame({"s": s.reindex(dates)})

    # x1 한-미 2년 금리차 (국고채 2년, 없는 기간 1·3년 평균) − DGS2(t 이전 뉴욕 종가)
    k2 = _ecos_d("817Y002", "010195000", refresh)
    k13 = (_ecos_d("817Y002", "010190000", refresh) + _ecos_d("817Y002", "010200000", refresh)) / 2
    kr2 = k2.combine_first(k13)
    us2 = fred.get("DGS2", "1999-01-01", refresh=refresh)
    df["kr2"] = _asof(kr2, dates)
    df["us2"] = _asof(us2, dates, lag_days=1)
    df["x1"] = df["kr2"] - df["us2"]
    # x2 달러인덱스 (t 이전 뉴욕 종가)
    dxy = yahoo.get("DX-Y.NYB", "1999-01-01", refresh=refresh)["close"]
    df["x2"] = _asof(dxy, dates, lag_days=1)

    # 국제수지 (백만$ → 억$), 그달 말 + 40일부터
    debtl = _ecos_m("BOPF22200000", refresh) / 100.0
    fdi_a = _ecos_m("BOPF11000000", refresh) / 100.0
    pf_a = _ecos_m("BOPF21000000", refresh) / 100.0
    ca = _ecos_m("000000", refresh) / 100.0
    avail = lambda x: x.index + pd.offsets.MonthEnd(0) + BOP_LAG          # noqa: E731
    x3m = debtl.rolling(12).sum().dropna()
    df["x3"] = _known_from(x3m, avail(x3m), dates)
    cm = pd.concat([fdi_a, pf_a, ca], axis=1).dropna()
    cm = cm[cm.index >= "2000-01-01"]
    cumm = (cm.iloc[:, 0] + cm.iloc[:, 1] - cm.iloc[:, 2]).cumsum()
    df["cum"] = _known_from(cumm, avail(cumm), dates)
    bop_last = cm.index.max()

    # x4 개인 미국주식 순매수 28일 합 (억$), x5 외국인 국내주식 순매수 28일 합 (조원)
    us = seibro_us(refresh)
    df["x4"] = _calendar_sum(us, dates, 28) / 100.0
    df["x5"] = _calendar_sum(fnb, dates, 28) / 10000.0

    # x6 코스피/S&P500 12주 수익률 스프레드의 20영업일 평균 (%p)
    ks = kospi(refresh)
    spx = yahoo.get("^GSPC", "1999-01-01", refresh=refresh)["close"]
    k_now, k_ago = _asof(ks, dates), _asof(ks, dates - pd.Timedelta(days=84))
    s_now, s_ago = _asof(spx, dates, 1), _asof(spx, dates - pd.Timedelta(days=84), 1)
    k_ago.index = s_ago.index = dates
    spread = ((k_now / k_ago - 1) - (s_now / s_ago - 1)) * 100.0
    df["x6"] = spread.rolling(SPREAD_AVG, min_periods=SPREAD_AVG).mean()

    # 관세청 순수출: 12개월 합(수준) · 직전 발표 대비 증가분
    ev = nx_events(refresh)
    evd = ev.groupby("date").last()
    df["nx12"] = _asof(evd["level"], dates)
    df["dnx"] = _asof(evd["delta"], dates)

    # 3개월(63영업일) 증가율
    df["g3"], df["g4"], df["g5"] = _growth(df["x3"]), _growth(df["x4"]), _growth(df["x5"])

    full = df.dropna(subset=["s"] + MOM_COLS)                          # 모멘텀용 (원본 trim=False 처럼 앞 구간도 쓴다)
    df = df[df.index >= START].dropna(subset=["s"] + COLS + ["nx12"])
    weekly = {"fnb": fnb / 10000.0, "us": us, "dxy": dxy, "kr2": kr2, "us2": us2}
    try:
        weekly["fbond"] = freesis_daily(refresh=refresh) / 10000.0          # 조원
    except Exception as e:  # noqa: BLE001
        log.warning("FreeSIS 실패 — 점수판 외국인 채권 칸 비움: %s", e)
        weekly["fbond"] = pd.Series(dtype="float64")
    p = Panel(df=df, weekly=weekly, nx_events=ev, stale=net.stale_messages(), asof=df.index.max(), full=full)
    p.weekly["bop_last"] = bop_last
    p.weekly["usdkrw"] = s                                              # 원/달러 15:30 종가 원자료 (뉴스 옛 기사 거르기)
    return p
