"""펀더멘털 패널 — 국제수지 수급(공표 + bop_nowcast 나우캐스트)과 실질실효환율(REER, BIS).

방향 점수(확률)에는 쓰지 않는다 — research/T4 (2026-11-16): 경상수지 비율·편차(경상−주식 순유출)·주식 순유출·REER 10년/5년
괴리(월·일 연장·비선형) 8개 변형 모두 2010~2022 선택 구간에서 보정 확률(AUC·Brier)을 개선하지 못함(홀드아웃 미개봉).
그래서 '설명·맥락' 도구로 보여 준다: 원화가 실질 기준으로 싼가/비싼가, 경상흑자가 주식 자금 유출을 덮고 남는가.

정의
  REER 괴리(σ)      = (ln REER − 직전 10년 평균) / 직전 10년 표준편차      (월, BIS broad, 2020=100, ↑ = 원화 강세)
  REER 현재 추정     = 최근 월 REER × (최근 일별 NEER / 그 달 평균 NEER)   (BIS 일별 명목실효환율로 연장, 약 1주 지연)
  REER 평균 회귀 원/달러 = 기준일 원/달러 × exp(ln REER − 10년 평균)       (원화가 모든 통화에 고르게 움직인다는 단순 가정)
  주식 순유출        = 주식(자산) − 주식(부채)   (내국인 해외주식 순투자 − 외국인 국내주식 순투자)
  편차(수급)         = 경상수지 − 주식 순유출   (bop_nowcast·BoKECOS 의 '경상 vs 주식' 편차; + = 달러 순공급)
과거 시점 재현(asof): REER 월값은 m+2월부터, 일별 NEER 는 8일 지연, 국제수지는 그날까지 공표된 달 + bop 백테스트 기록의
  그날까지 나온 가장 늦은 시점 추정치(A 월초·B 21일·C 익월 1일·D 발표 전날)만 쓴다.

연간 달러 순공급 (2026-11-16 사용자 정의, 환헤지 관행 반영 — 가정값은 inputs/manual_inputs.json)
  순공급 = 경상수지 − 해외직접투자 + 외국인직접투자 − 해외주식 − 해외채권×(1−0.8) + 외국인 국내주식×(1−0.1) + 외국인 국내채권×(1−0.9)
  (직접투자는 장기·무헤지라 그대로, 괄호 안 = 1 − 헤지비율: 헤지된 몫은 선물환·스왑으로 되돌아가 현물 수급에서 빠진다)
  * 12개월이 다 공표된 해 = 실적. 진행 중인 해 = 추정: 경상수지는 전망치(입력, 없으면 연율화), 금융계정은 연초~최신 공표월 × 12/개월수,
    외국인 국내주식은 연율화 없이 연초~최신 공표월 실적(상반기 리밸런싱 매도 일회성 감안). 다음 해 = 전망: 경상수지 전망치(입력),
    금융계정은 올해 추정 페이스 유지, 외국인 국내주식은 직전 10년(완결 연도) 평균.
  * 원화가치 변화(%) = 전년 말 원/달러 ÷ 그해 말 원/달러 − 1 (+ = 원화 강세). 진행 중인 해는 최신 종가까지(YTD).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .keys import redact
from .settings import get_logger
from .sources import bis, bopfeed

log = get_logger(__name__)
REER_WIN = 120               # 10년 (월)
NEER_LAG_DAYS = 8            # 과거 재현 때 일별 NEER 지연
ITEMS = ("CA", "GOODS", "SERV", "PRIM", "SEC", "GX", "GM", "EQA", "EQL", "DIA", "DIL", "DEBTA", "DEBTL")
SUPPLY = ("CA", "DIA", "DIL", "EQA", "DEBTA", "EQL", "DEBTL")
SUPPLY_SIGN = {"CA": 1, "DIA": -1, "DIL": 1, "EQA": -1, "DEBTA": -1, "EQL": 1, "DEBTL": 1}
SUPPLY_LABEL = {"CA": "경상수지", "DIA": "해외직접투자", "DIL": "외국인직접투자", "EQA": "해외주식", "DEBTA": "해외채권",
                "EQL": "외국인 국내주식", "DEBTL": "외국인 국내채권"}
SUPPLY_GROUPS = {"g_CA": ("CA",), "g_DI": ("DIA", "DIL"), "g_OUT": ("EQA", "DEBTA"), "g_IN": ("EQL", "DEBTL")}
GROUP_LABEL = {"g_CA": "경상수지", "g_DI": "직접투자(외국인−해외)", "g_OUT": "내국인 해외증권투자(헤지 반영)",
               "g_IN": "외국인 국내증권투자(헤지 반영)"}
LABEL = {"CA": "경상수지", "GOODS": "상품수지", "SERV": "서비스수지", "PRIM": "본원소득수지", "SEC": "이전소득수지",
         "GX": "상품수출", "GM": "상품수입", "EQA": "주식(자산) 내국인 해외주식", "EQL": "주식(부채) 외국인 국내주식",
         "EQ_NET": "주식 순유출(자산−부채)", "GAP": "편차(경상−주식 순유출)"}


@dataclass
class Fundamentals:
    reer: pd.DataFrame = field(default_factory=pd.DataFrame)       # 월: REER·NEER·mean10·lo1·hi1·gap·dev_pct·pct10
    reer_now: dict = field(default_factory=dict)
    bop: pd.DataFrame = field(default_factory=pd.DataFrame)        # 월: 항목(백만$)·EQ_NET·GAP·status·CA/GAP 80% 밴드
    bop_meta: dict = field(default_factory=dict)
    supply: pd.DataFrame = field(default_factory=pd.DataFrame)     # 연: 실적·추정·전망 달러 순공급(억$)·원화가치 변화
    supply_meta: dict = field(default_factory=dict)
    supply_m: pd.DataFrame = field(default_factory=pd.DataFrame)   # 월: 같은 공식의 달러 순공급(억$, 공표월)·월간 원화가치 변화
    errors: dict = field(default_factory=dict)
    status: list = field(default_factory=list)

    @property
    def ok_reer(self) -> bool:
        return bool(self.reer_now) and not self.reer.empty

    @property
    def ok_bop(self) -> bool:
        return not self.bop.empty and "CA" in self.bop

    @property
    def ok_supply(self) -> bool:
        return not self.supply.empty and "total" in self.supply

    @property
    def nowcast_months(self) -> list[pd.Timestamp]:
        return list(self.bop.index[self.bop["status"] == "나우캐스트"]) if self.ok_bop else []

    def window(self, k: int = 3) -> dict:
        """최근 k 개월(나우캐스트 포함) 합계(억$)와 같은 길이 합계의 과거(2005~) 백분위."""
        b = self.bop.dropna(subset=["CA", "EQ_NET"])
        if len(b) < k:
            return {}
        roll = b[["CA", "EQ_NET", "GAP", "GX", "GM"]].rolling(k).sum().dropna()
        last = roll.iloc[-1]
        hist = roll.loc["2005":]
        ratio = (hist["GAP"] / (hist["GX"] + hist["GM"]))
        return {"k": k, "months": list(b.index[-k:]), "CA": last["CA"] / 100, "EQ_NET": last["EQ_NET"] / 100,
                "GAP": last["GAP"] / 100, "gap_ratio": float(ratio.iloc[-1]) * 100,
                "gap_ratio_pct": float((ratio < ratio.iloc[-1]).mean()),
                "ca_ratio_pct": float(((hist["CA"] / (hist["GX"] + hist["GM"]))
                                       < last["CA"] / (last["GX"] + last["GM"])).mean())}


# ── REER ─────────────────────────────────────────────────────────────────────
def reer_table(reer_m: pd.Series, neer_m: pd.Series | None = None, win: int = REER_WIN) -> pd.DataFrame:
    lr = np.log(reer_m.dropna())
    mu = lr.rolling(win, min_periods=win).mean()
    sd = lr.rolling(win, min_periods=win).std()
    df = pd.DataFrame({"REER": np.exp(lr), "mean10": np.exp(mu), "lo1": np.exp(mu - sd), "hi1": np.exp(mu + sd),
                       "gap": (lr - mu) / sd, "dev_pct": (np.exp(lr - mu) - 1) * 100})
    df["pct10"] = lr.rolling(win, min_periods=win).apply(lambda x: float((x[:-1] < x[-1]).mean()), raw=True)
    if neer_m is not None:
        df["NEER"] = neer_m.reindex(df.index)
    return df


def reer_now(tab: pd.DataFrame, neer_d: pd.Series | None, usdkrw: pd.Series, win: int = REER_WIN) -> dict:
    """최근 월 REER 을 일별 NEER 로 연장한 현재 추정 + 10년 기준 괴리 + 평균 회귀 시 원/달러."""
    t = tab.dropna(subset=["REER"])
    if len(t) < win:
        return {}
    m = t.index[-1]
    lr_m = float(np.log(t.loc[m, "REER"]))
    hist = np.log(t["REER"].iloc[-win:])
    mu, sd = float(hist.mean()), float(hist.std())
    ext, d = lr_m, None
    if neer_d is not None and "NEER" in t and np.isfinite(t.loc[m, "NEER"]):
        nd = neer_d.dropna()
        nd = nd[nd.index >= m]
        if len(nd):
            d = nd.index[-1]
            ext = lr_m + float(np.log(nd.iloc[-1]) - np.log(t.loc[m, "NEER"]))
    px = usdkrw.dropna()
    ref_day = px.index[px.index.searchsorted(d, side="right") - 1] if d is not None and d >= px.index[0] else px.index[-1]
    ref = float(px.loc[ref_day])
    return {"month": m, "level_m": float(np.exp(lr_m)), "level": float(np.exp(ext)), "neer_date": d,
            "gap": (ext - mu) / sd, "dev_pct": (np.exp(ext - mu) - 1) * 100, "pct10": float((hist < ext).mean()),
            "mean10": float(np.exp(mu)), "usdkrw_ref": ref, "usdkrw_ref_date": ref_day,
            "neutral": ref * float(np.exp(ext - mu)), "extended": d is not None}


# ── 국제수지 ─────────────────────────────────────────────────────────────────
def _derive(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if {"EQA", "EQL"} <= set(df):
        df["EQ_NET"] = df["EQA"] - df["EQL"]
        df["GAP"] = df["CA"] - df["EQ_NET"]
    return df


def bop_live(act: pd.DataFrame, live: dict | None) -> pd.DataFrame:
    """공표치 + (공표 다음 달부터) 나우캐스트."""
    out = act[[c for c in ITEMS if c in act]].copy()
    out["status"] = "공표"
    rows = []
    last = out.index.max()
    for rec in (live or {}).get("months", []):
        m = pd.Timestamp(rec["month"])
        if m <= last:
            continue
        v = rec.get("values", {})
        r = {k: float(v[k]) for k in ITEMS if k in v}
        r["status"] = "나우캐스트"
        b = rec.get("band80") or {}
        for k, key in (("CA", "CA"), ("GAP", "GAP_CA")):
            if key in b and len(b[key]) == 2:
                r[f"{k}_lo"], r[f"{k}_hi"] = b[key]
        r["release"] = pd.Timestamp(rec["release"]) if rec.get("release") else pd.NaT
        r["known"] = bool(rec.get("known"))
        r["states"] = ", ".join(f"{a}={b}" for a, b in (rec.get("states") or {}).items())
        rows.append(pd.Series(r, name=m))
    if rows:
        out = pd.concat([out, pd.DataFrame(rows)])
    return _derive(out.sort_index())


def _release_dates(rec: pd.DataFrame | None, months: pd.DatetimeIndex) -> pd.Series:
    """대상월 → 공표일: bop 백테스트의 D 시점(발표 전날) + 1일, 없으면 보수적으로 m+2월 15일."""
    rel = pd.Series(months + pd.DateOffset(months=2) + pd.Timedelta(days=14), index=months)
    if rec is not None and len(rec):
        d = rec[rec["cp"] == "D"].groupby("month")["asof"].max() + pd.Timedelta(days=1)
        d = d.reindex(months).dropna()
        rel.loc[d.index] = d
    return rel


def bop_replay(act: pd.DataFrame, rec: pd.DataFrame | None, asof: pd.Timestamp) -> pd.DataFrame:
    """과거 기준일: 그날까지 공표된 달 + 백테스트 기록 중 그날까지 나온 가장 늦은 시점 추정치."""
    rel = _release_dates(rec, act.index)
    pub = act.loc[rel[rel <= asof].index, [c for c in ITEMS if c in act]].copy()
    pub["status"] = "공표"
    rows = []
    if rec is not None and len(rec):
        last = pub.index.max() if len(pub) else pd.Timestamp("1900-01-01")
        r = rec[(rec["asof"] <= asof) & (rec["month"] > last) & (rec["item"].isin(ITEMS))]
        if len(r):
            r = r.sort_values("asof").groupby(["month", "item"]).last().reset_index()
            for m, g in r.groupby("month"):
                vals = dict(zip(g["item"], g["pred"].astype(float)))
                vals["status"] = "나우캐스트"
                vals["states"] = "백테스트 시점 " + g.sort_values("asof")["cp"].iloc[-1]
                rows.append(pd.Series(vals, name=m))
    out = pd.concat([pub, pd.DataFrame(rows)]) if rows else pub
    return _derive(out.sort_index())


# ── 연간 달러 순공급 ──────────────────────────────────────────────────────────
def _ca_forecast(cfg: dict, year: int, asof: pd.Timestamp) -> tuple[float | None, str]:
    """입력된 경상수지 전망(억$) — 공표일이 기준일 이후면 쓰지 않는다(과거 재현 시 미래 정보 차단)."""
    rec = (cfg.get("ca_forecast") or {}).get(str(year)) or {}
    v = rec.get("value")
    if v is None or (rec.get("date") and pd.Timestamp(rec["date"]) > asof):
        return None, ""
    return float(v), str(rec.get("source", "입력값"))


OUTFLOW = ("DIA", "EQA", "DEBTA")             # 내국인 해외투자(자산) — 경상흑자 환류 몫


def _total(v: dict, hedge: dict) -> float:
    return float(sum(SUPPLY_SIGN[k] * v[k] * (1 - hedge[k]) for k in SUPPLY))


def annual_supply(act: pd.DataFrame, usdkrw: pd.Series, cfg: dict, asof=None, start: int = 2010,
                  nowcast: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict]:
    """연도별 달러 순공급(억$, 환헤지 반영)과 원화가치 변화. act = 월별 국제수지(백만$, 공표분만).
    nowcast = 공표 뒤 달의 경상수지 나우캐스트(백만$, 'CA' 열) — 올해 경상수지의 '실적·나우캐스트 기반' 대안 계산용."""
    asof = pd.Timestamp(asof).normalize() if asof is not None else pd.Timestamp.today().normalize()
    if any(k not in act for k in SUPPLY):
        return pd.DataFrame(), {}
    ref = [c for c in ("OIA", "OIL", "RES") if c in act]
    m = act[list(SUPPLY) + ref].dropna(subset=["CA"]) / 100            # 억$
    m = m.loc[:asof]
    if m.empty:
        return pd.DataFrame(), {}
    hedge = {k: float((cfg.get("hedge") or {}).get(k, 0.0)) for k in SUPPLY}
    cur_y = int(m.index.max().year)
    rows, notes = {}, {}
    for y in range(start, cur_y + 1):
        g = m[m.index.year == y]
        if len(g) == 12:
            rows[y] = g[list(SUPPLY) + ref].sum().to_dict() | {"kind": "실적", "months": 12}
            continue
        pin = str(cfg.get("ytd_through") or "")
        if pin[:4] == str(y):
            g = g[g.index <= pd.Timestamp(pin + "-01")]
        n = len(g)
        if n == 0:
            continue
        fac = 12 / n
        v = (g[list(SUPPLY) + ref].sum() * fac).to_dict()
        if not cfg.get("eql_annualize", False):
            v["EQL"] = float(g["EQL"].sum())
        ca, src = _ca_forecast(cfg, y, asof)
        v["CA"] = ca if ca is not None else float(g["CA"].sum() * fac)
        # 실적 + 나우캐스트 + 남은 달(최근 3개월 평균) — 전망 입력값의 점검용 대안
        nc = ((nowcast["CA"].astype(float) / 100) if nowcast is not None and "CA" in nowcast
              else pd.Series(dtype=float, index=pd.DatetimeIndex([])))
        nc.index = pd.DatetimeIndex(nc.index)
        nc = nc[(nc.index.year == y) & (nc.index > g.index.max())]
        path = pd.concat([g["CA"], nc])
        ca_data = float(path.sum() + (12 - len(path)) * path.iloc[-3:].mean())
        h2 = g.loc[g.index >= pd.Timestamp(y, 7, 1), "EQL"]
        notes[y] = {"months": n, "ca_src": src or f"1~{n}월 실적 연율화", "last_month": g.index.max(),
                    "ca_ytd": float(g["CA"].sum()), "ca_data": ca_data, "ca_data_months": (len(g), len(nc)),
                    "eql_h2_pace": float(h2.sum() * 12 / len(h2)) if len(h2) >= 2 else None}
        rows[y] = v | {"kind": "추정", "months": n}
    if cur_y not in rows:
        return pd.DataFrame(), {}
    # ── 다음 해 전망 ──
    ny = cur_y + 1
    base = dict(rows[cur_y])
    full = [y for y, r in rows.items() if r["kind"] == "실적"][-10:]
    eql_avg = float(np.mean([rows[y]["EQL"] for y in full])) if full else 0.0
    ca_f, src = _ca_forecast(cfg, ny, asof)
    ca_next = ca_f if ca_f is not None else base["CA"]
    ratio = ca_next / base["CA"] if base["CA"] > 0 else 1.0
    mode = str(cfg.get("next_outflow") or "scale")

    def proj(ca=ca_next, scale=(mode == "scale"), eql=eql_avg) -> dict:
        r = ca / base["CA"] if (scale and base["CA"] > 0) else 1.0
        v = {k: base[k] * (r if k in OUTFLOW else 1.0) for k in SUPPLY}
        v["CA"], v["EQL"] = ca, eql
        return v
    nxt = proj()
    rows[ny] = nxt | {k: base.get(k, np.nan) for k in ref} | {"kind": "전망", "months": 0}
    notes[ny] = {"ca_src": src or f"{cur_y}년 추정치 유지", "eql_years": (full[0], full[-1]) if full else None,
                 "mode": mode, "ratio": ratio}
    # 시나리오(한 가지씩 바꿔 본 값) — 범위 표시용
    nb = notes[cur_y]
    oi_pace = float(base.get("OIA", np.nan) - base.get("OIL", np.nan)) if {"OIA", "OIL"} <= set(base) else np.nan
    scen = [("기본", ("해외투자 경상흑자 비례 · " if mode == "scale" else "해외투자 금액 유지 · ")
             + f"외국인 주식 10년 평균({eql_avg:+,.0f})", _total(nxt, hedge))]
    alt_mode = "flat" if mode == "scale" else "scale"
    scen.append(("해외투자 " + ("금액 유지" if alt_mode == "flat" else "흑자 비례"),
                 f"{cur_y}E 해외투자 {'금액 그대로' if alt_mode == 'flat' else f'×{ratio:.2f}'}",
                 _total(proj(scale=(alt_mode == "scale")), hedge)))
    scen.append((f"경상 = {cur_y}E 유지", f"경상수지 {base['CA']:,.0f}억$(올해 추정치)", _total(proj(ca=base["CA"]), hedge)))
    scen.append(("경상 = 실적·나우캐스트 페이스", f"경상수지 {nb['ca_data']:,.0f}억$(올해 실적+나우캐스트 기준)",
                 _total(proj(ca=nb["ca_data"]), hedge)))
    if nb.get("eql_h2_pace") is not None:
        scen.append(("외국인 주식 하반기 페이스", f"외국인 국내주식 {nb['eql_h2_pace']:+,.0f}억$/년(7월 이후 실적 연율)",
                     _total(proj(eql=nb["eql_h2_pace"]), hedge)))
    if np.isfinite(oi_pace):
        scen.append(("기타투자 포함(수식 밖)", f"수출 신용·예금 등 기타투자 순유출 {oi_pace:+,.0f}억$/년 차감",
                     _total(nxt, hedge) - oi_pace))
    scen_df = pd.DataFrame(scen, columns=["시나리오", "가정", "순공급"])
    scen_df["기본 대비"] = scen_df["순공급"] - scen_df["순공급"].iloc[0]
    df = pd.DataFrame.from_dict(rows, orient="index")
    df.index.name = "연도"
    for k in SUPPLY:
        df[f"adj_{k}"] = SUPPLY_SIGN[k] * df[k] * (1 - hedge[k])
    for gk, items in SUPPLY_GROUPS.items():
        df[gk] = df[[f"adj_{k}" for k in items]].sum(axis=1)
    df["total"] = df[list(SUPPLY_GROUPS)].sum(axis=1)
    df["unhedged_total"] = sum(SUPPLY_SIGN[k] * df[k] for k in SUPPLY)          # 헤지 반영 전(참고)
    if {"OIA", "OIL"} <= set(df):
        df["OI_net"] = df["OIA"] - df["OIL"]                                     # 참고: 기타투자 순유출(+ = 유출)
    df["recycle"] = df[list(OUTFLOW)].sum(axis=1) / df["CA"]                      # 해외투자 / 경상수지
    # 원화가치 변화 (서울 종가)
    px = usdkrw.dropna().loc[:asof]
    ye = px.groupby(px.index.year).last()
    ye_date = pd.Series(px.index, index=px.index).groupby(px.index.year).last()
    df["usdkrw_end"] = ye.reindex(df.index)
    df["usdkrw_end_date"] = ye_date.reindex(df.index)
    prev = ye.shift(1).reindex(df.index)
    df["krw_chg"] = (prev / df["usdkrw_end"] - 1) * 100
    avg = px.groupby(px.index.year).mean()
    df["krw_chg_avg"] = (avg.shift(1).reindex(df.index) / avg.reindex(df.index) - 1) * 100
    fut = df["kind"] == "전망"
    df.loc[fut, ["usdkrw_end", "krw_chg", "krw_chg_avg"]] = np.nan
    df.loc[fut, "usdkrw_end_date"] = pd.NaT
    act_years = df[(df["kind"] == "실적") & df["krw_chg"].notna()]
    corr = float(act_years["total"].corr(act_years["krw_chg"])) if len(act_years) >= 6 else np.nan
    # 브리지: 올해 추정 → 다음 해 전망 변화의 원인
    d0, d1 = df.loc[cur_y], df.loc[ny]
    bridge = {"경상수지": d1["adj_CA"] - d0["adj_CA"],
              "외국인 국내주식": d1["adj_EQL"] - d0["adj_EQL"],
              "내국인 해외투자": sum(d1[f"adj_{k}"] - d0[f"adj_{k}"] for k in OUTFLOW),
              "기타": sum(d1[f"adj_{k}"] - d0[f"adj_{k}"] for k in ("DIL", "DEBTL"))}
    hist = act_years.loc[max(start, 2016):]
    meta = {"hedge": hedge, "cur_year": cur_y, "next_year": ny, "notes": notes, "corr": corr,
            "corr_years": (int(act_years.index.min()), int(act_years.index.max())) if len(act_years) else None,
            "eql_annualize": bool(cfg.get("eql_annualize", False)), "ytd_through": str(cfg.get("ytd_through") or ""),
            "asof": asof, "scenarios": scen_df, "range": (float(scen_df["순공급"].min()), float(scen_df["순공급"].max())),
            "bridge": bridge, "recycle_hist": (float(hist["recycle"].min()), float(hist["recycle"].median()),
                                               float(hist["recycle"].max())) if len(hist) else None,
            "cur_total_ca_data": _total(base | {"CA": nb["ca_data"]}, hedge)}
    return df, meta


def monthly_supply(act: pd.DataFrame, usdkrw: pd.Series, hedge: dict, asof=None) -> pd.DataFrame:
    """월별 달러 순공급(억$, 연간과 같은 공식·환헤지 가정) — 금융계정 세부가 공표된 달만. 원화가치 변화 = 전월 말 대비(%)."""
    if any(k not in act for k in SUPPLY):
        return pd.DataFrame()
    m = act[list(SUPPLY)].dropna() / 100
    if asof is not None:
        m = m.loc[:pd.Timestamp(asof)]
    h = {k: float(hedge.get(k, 0.0)) for k in SUPPLY}
    df = m.copy()
    for k in SUPPLY:
        df[f"adj_{k}"] = SUPPLY_SIGN[k] * df[k] * (1 - h[k])
    for gk, items in SUPPLY_GROUPS.items():
        df[gk] = df[[f"adj_{k}" for k in items]].sum(axis=1)
    df["total"] = df[list(SUPPLY_GROUPS)].sum(axis=1)
    df["total_3m"] = df["total"].rolling(3).mean()
    px = usdkrw.dropna()
    if asof is not None:
        px = px.loc[:pd.Timestamp(asof)]
    me = px.groupby(px.index.to_period("M")).last()
    me.index = me.index.to_timestamp()
    df["usdkrw_end"] = me.reindex(df.index)
    df["krw_chg"] = (me.shift(1) / me - 1).reindex(df.index) * 100
    return df


# ── 조립 ─────────────────────────────────────────────────────────────────────
def build(usdkrw: pd.Series, refresh: bool = False, asof=None) -> Fundamentals:
    errors, status, meta = {}, [], {}
    t = pd.Timestamp(asof).normalize() if asof is not None else None
    reer, rnow = pd.DataFrame(), {}
    try:
        rm, nm = bis.get("REER_M", refresh), bis.get("NEER_M", refresh)
        nd = None
        try:
            nd = bis.get("NEER_D", refresh)
        except Exception as e:  # noqa: BLE001
            errors["NEER_D"] = redact(e)
        if t is not None:                                     # 재현: 그날 알려져 있던 값만
            rm = rm[rm.index + pd.DateOffset(months=2) <= t]
            nm = nm[nm.index + pd.DateOffset(months=2) <= t]
            nd = nd[nd.index <= t - pd.Timedelta(days=NEER_LAG_DAYS)] if nd is not None else None
        reer = reer_table(rm, nm)
        rnow = reer_now(reer, nd, usdkrw.loc[:t] if t is not None else usdkrw)
        status.append({"계열": "실질실효환율 REER (BIS broad, 월)", "출처": "BIS WS_EER M.R.B.KR",
                       "최근": f"{rm.index[-1]:%Y-%m}", "최근값": f"{rm.iloc[-1]:,.2f}", "상태": "✔ 정상"})
        if nd is not None and len(nd):
            status.append({"계열": "명목실효환율 NEER (BIS broad, 일)", "출처": "BIS WS_EER D.N.B.KR",
                           "최근": f"{nd.index[-1]:%Y-%m-%d}", "최근값": f"{nd.iloc[-1]:,.2f}", "상태": "✔ 정상"})
    except Exception as e:  # noqa: BLE001
        errors["REER"] = redact(e)
        status.append({"계열": "실질실효환율 REER (BIS)", "출처": "BIS WS_EER", "최근": "-", "최근값": "",
                       "상태": "✖ " + errors["REER"][:120]})
    bop = pd.DataFrame()
    act_pub = None
    try:
        act = bopfeed.actuals(refresh)
        status.append({"계열": "국제수지 공표치 (ECOS 301Y013)", "출처": "ECOS 301Y013", "최근": f"{act['CA'].dropna().index[-1]:%Y-%m}",
                       "최근값": f"{act['CA'].dropna().iloc[-1] / 100:+,.1f}억$", "상태": "✔ 정상"})
        if t is None:
            live, src, note = bopfeed.live(refresh)
            bop = bop_live(act, live)
            meta = {"src": src, "note": note, "asof": (live or {}).get("asof", ""), "errors": (live or {}).get("errors", {})}
            act_pub = act
        else:
            rec = bopfeed.records()
            bop = bop_replay(act, rec, t)
            rel = _release_dates(rec, act.index)
            act_pub = act.loc[rel[rel <= t].index]
            src = "records" if rec is not None else ""
            meta = {"src": src, "note": "과거 재현 — bop_nowcast 의사-실시간 백테스트 기록" if rec is not None
                    else "과거 재현 — bop 백테스트 기록 없음(공표치만)", "asof": f"{t:%Y-%m-%d}"}
        ok = meta["src"] in ("live", "cache", "records")
        status.append({"계열": "국제수지 나우캐스트 (bop_nowcast)", "출처": "../bop_nowcast", "최근": meta.get("asof", "-"),
                       "최근값": ", ".join(f"{m:%Y-%m}" for m in bop.index[bop["status"] == "나우캐스트"]) or "-",
                       "상태": ("✔ " if ok and not meta["note"].startswith(("⚠", "✖")) else "") + meta["note"]})
    except Exception as e:  # noqa: BLE001
        errors["BOP"] = redact(e)
        status.append({"계열": "국제수지 (ECOS·bop_nowcast)", "출처": "ECOS 301Y013", "최근": "-", "최근값": "",
                       "상태": "✖ " + errors["BOP"][:120]})
    supply, smeta = pd.DataFrame(), {}
    if act_pub is not None:
        try:
            from . import inputs
            cfg = inputs.usd_supply()
            ncast = bop[bop["status"] == "나우캐스트"][["CA"]] if (t is None and not bop.empty and "status" in bop) else None
            supply, smeta = annual_supply(act_pub, usdkrw, cfg, asof=t, nowcast=ncast)
            if t is None and smeta:
                smeta["warnings"] = inputs.forecast_warnings(cfg, years={smeta["cur_year"], smeta["next_year"]})
                cy = smeta["cur_year"]
                ca_in, ca_data = supply.loc[cy, "CA"], smeta["notes"][cy]["ca_data"]
                if supply.loc[cy, "kind"] == "추정" and abs(ca_data / ca_in - 1) > 0.05:
                    smeta["warnings"].append(
                        f"{cy}년 경상수지 입력값 {ca_in:,.0f}억$가 실적·나우캐스트 페이스 {ca_data:,.0f}억$와 {ca_data / ca_in - 1:+.0%} 차이 — "
                        f"페이스 기준이면 {cy}E 순공급 {smeta['cur_total_ca_data']:+,.0f}억$ (전망 갱신 검토)")
                for w in smeta["warnings"]:
                    status.append({"계열": "연간 달러 순공급 가정값", "출처": "inputs/manual_inputs.json", "최근": "-", "최근값": "",
                                   "상태": "⚠ " + w})
        except Exception as e:  # noqa: BLE001
            errors["SUPPLY"] = redact(e)
            log.warning("연간 달러 순공급 계산 실패: %s", e)
    supply_m = pd.DataFrame()
    if act_pub is not None and smeta:
        try:
            supply_m = monthly_supply(act_pub, usdkrw, smeta["hedge"], asof=t)
        except Exception as e:  # noqa: BLE001
            errors["SUPPLY_M"] = redact(e)
    return Fundamentals(reer=reer, reer_now=rnow, bop=bop, bop_meta=meta, supply=supply, supply_meta=smeta,
                        supply_m=supply_m, errors=errors, status=status)
