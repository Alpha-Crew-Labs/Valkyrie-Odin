"""한글 해설 — 숫자를 보고용 문장으로. '**굵게**' 표기는 리포트에서 <b> 로 바뀐다."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import catalog as K
from . import engine as E
from . import features as Fe


def direction_word(p: float, k: float) -> str:
    if k <= 0:
        return "판단 보류"
    if p >= 0.60:
        return "상승 우위 (원화 약세)"
    if p >= 0.54:
        return "상승 약간 우세"
    if p <= 0.40:
        return "하락 우위 (원화 강세)"
    if p <= 0.46:
        return "하락 약간 우세"
    return "중립"


def arrow(p: float, k: float) -> str:
    if k <= 0 or 0.46 < p < 0.54:
        return "→"
    return "↑" if p > 0.5 else "↓"


def top_drivers(fc: E.Forecast, h: int = 20, n: int = 2) -> list[tuple[str, float]]:
    w = Fe.WEIGHTS[E.weights_for(h)]
    s = fc.signals.iloc[-1]
    c = {k: v * s[k] for k, v in w.items() if np.isfinite(s.get(k, np.nan))}
    return sorted(c.items(), key=lambda kv: -abs(kv[1]))[:n]


def _f(x: float, d: int = 1) -> str:
    return f"{x:,.{d}f}"


def key_points(fc: E.Forecast) -> list[str]:
    t = fc.table
    px = fc.daily["USDKRW"].dropna()
    chg = px.iloc[-1] - px.iloc[-2]
    out = []
    ya = E.yahoo_anchor(fc)
    off_txt = f", Yahoo 참고 시세 {_f(ya[0])} ({ya[1]:%m-%d})" if ya else ""
    out.append(f"기준 {fc.asof:%Y-%m-%d} 서울 종가 **{_f(fc.spot)}원** (전일 대비 {chg:+.1f}원){off_txt}.")
    for h in (5, 20):
        r, c = t.loc[h], fc.calibs[h]
        out.append(f"**{E.HORIZONS[h]}**: {direction_word(r.prob_up, c.k)} — 상승확률 **{r.prob_up:.0%}**, "
                   f"50% 범위 **{_f(r['q0.25'], 0)} ~ {_f(r['q0.75'], 0)}원**, 80% {_f(r['q0.1'], 0)} ~ {_f(r['q0.9'], 0)}원 "
                   f"(중앙 {_f(r['q0.5'], 0)}, 95% {_f(r['q0.025'], 0)} ~ {_f(r['q0.975'], 0)}).")
    r = t.loc[60]
    up, dn = r["q0.975"] - r["q0.5"], r["q0.5"] - r["q0.025"]
    tail = ("위쪽 꼬리가 더 길다(원화 급락 쪽 비대칭)" if up > 1.1 * dn else
            "아래쪽 꼬리가 더 길다(원화 급강세 쪽 비대칭)" if dn > 1.1 * up else "위아래 꼬리 비슷")
    out.append(f"**3개월**(참고): 상승확률 {r.prob_up:.0%}, 80% 밴드 {_f(r['q0.1'], 0)} ~ {_f(r['q0.9'], 0)}원 "
               f"— 95% 기준 중앙 대비 +{up:,.0f}/−{dn:,.0f}원, {tail}.")
    me = fc.month_end_days
    fa = fc.fan_at(me)
    out.append(f"이번 달 말(약 {me}영업일 후) 80% 범위 {_f(fa[0.10], 0)} ~ {_f(fa[0.90], 0)}원.")
    drv = top_drivers(fc, 20)
    if drv:
        txt = ", ".join(f"{Fe.SIGNALS[k].split(' (')[0]} {'↑' if v > 0 else '↓'}" for k, v in drv)
        out.append(f"1개월 방향 점수 {t.loc[20, 'score']:+.2f}의 주된 동인: {txt}.")
    sf = fc.sf
    mis = float(sf.mis.iloc[-1] * 100)
    z = float(sf.mis_z.iloc[-1])
    state = "고평가(원화 저평가)" if z > 1 else "저평가(원화 고평가)" if z < -1 else "적정 범위"
    out.append(f"단기 적정가 **{_f(float(sf.fv.iloc[-1]))}원**, 실제는 {mis:+.1f}% ({z:+.1f}σ) → {state}. "
               f"괴리 되돌림은 5~20일에는 예측력이 없고 60일에만 약하게 작동.")
    a = Fe.attribution(sf, fc.asof - pd.tseries.offsets.BDay(20), fc.asof).drop("괴리 변화")
    a = a.reindex(a.abs().sort_values(ascending=False).index)[:2]
    out.append("최근 20영업일 적정가 변화 주도: " + ", ".join(f"{K.LABEL.get(k, k)} {v:+.1f}%" for k, v in a.items()) + ".")
    cx = fc.ctx
    flow = f"외국인 주식 20일 누적 {cx['fnb20']:+,.0f}억$" if np.isfinite(cx["fnb20"]) else ""
    vol = f"변동성 1개월 {cx['vol20']:.1f}% (1년 평균 {cx['vol250']:.1f}%)"
    pos = f"52주 범위 {_f(cx['lo52'], 0)}~{_f(cx['hi52'], 0)}원 중 {cx['pos52']:.0%} 위치"
    out.append(" · ".join(x for x in (flow, vol, pos) if x) + ".")
    ye = year_end(fc)
    if ye:
        out.append(f"연말 마지막 거래일({ye[0]:%m-%d}, {ye[1]}영업일 후) 80% 범위 {_f(ye[2][0.10], 0)} ~ {_f(ye[2][0.90], 0)}원.")
    out += [x for x in fundamentals_points(fc.fundamentals) if not x.startswith("※")]
    sp = supply_points(fc)
    if sp:
        out.append(sp[0])
    if abs(cx["speed5"]) >= 2:
        out.append(f"⚠ 5일 변화가 {cx['speed5']:+.1f}σ — 급변동 구간, 외환당국 미세조정(스무딩) 경계.")
    return out


def signal_table(fc: E.Forecast) -> pd.DataFrame:
    s = fc.signals.iloc[-1]
    rows = []
    for k, lab in Fe.SIGNALS.items():
        r = {"신호": lab, "z": round(float(s[k]), 2) if np.isfinite(s[k]) else np.nan,
             "방향": "원화 약세 ↑" if s[k] > 0.25 else "원화 강세 ↓" if s[k] < -0.25 else "중립"}
        for h in (5, 20, 60):
            w = Fe.WEIGHTS[h].get(k, 0)
            r[f"가중 {E.HORIZONS[h]}"] = f"{w:.0%}" if w else "-"
        rows.append(r)
    return pd.DataFrame(rows)


def horizon_table(fc: E.Forecast) -> pd.DataFrame:
    rows = []
    for h, r in fc.table.iterrows():
        c = fc.calibs[h]
        rows.append({"시계": r["label"], "방향": f"{arrow(r.prob_up, c.k)} {direction_word(r.prob_up, c.k)}",
                     "상승확률": f"{r.prob_up:.0%}", "기대": _f(r.exp_level), "변동성(σ)": f"{r.sigma_pct:.2f}%",
                     "50% 범위": f"{_f(r['q0.25'], 0)} ~ {_f(r['q0.75'], 0)}",
                     "80% 범위": f"{_f(r['q0.1'], 0)} ~ {_f(r['q0.9'], 0)}",
                     "95% 범위": f"{_f(r['q0.025'], 0)} ~ {_f(r['q0.975'], 0)}"})
    return pd.DataFrame(rows)


# ── 보고서용 요약·표 (2026-11 고도화) ──────────────────────────────────────────
def _band_txt(r) -> str:
    return f"{_f(r['q0.1'], 0)}~{_f(r['q0.9'], 0)}원"


def _band50_txt(r) -> str:
    """대표 범위(50%, 사분위) — 실제가 이 안에 들 확률이 반반. 백테스트 적중 47~52%(2010~)."""
    return f"{_f(r['q0.25'], 0)}~{_f(r['q0.75'], 0)}원"


def year_end(fc: E.Forecast) -> tuple[pd.Timestamp, int, pd.Series] | None:
    """올해 마지막 영업일까지 남은 영업일과 그날 팬 분위수 (팬 범위 안일 때만)."""
    ye = pd.Timestamp(year=fc.asof.year, month=12, day=30)            # 서울 외환시장은 12/31 휴장 → 마지막 거래일
    ye = ye if ye.weekday() < 5 else ye - pd.offsets.BDay(1)
    n = len(pd.bdate_range(fc.asof + pd.Timedelta(days=1), ye))
    if n <= 0 or n > E.FAN_DAYS:
        return None
    return ye, n, fc.fan_at(n)


def fundamentals_points(fd) -> list[str]:
    """REER·국제수지 해설 (방향 점수에는 미반영이라는 점을 함께)."""
    out = []
    if fd is None:
        return out
    if fd.ok_reer:
        n = fd.reer_now
        side = "저평가" if n["gap"] < 0 else "고평가"
        when = f"{n['neer_date']:%m-%d} 추정" if n.get("extended") else f"{n['month']:%Y-%m}"
        out.append(f"실질실효환율(REER, BIS) **{n['level']:.1f}**({when}) — 10년 평균 {n['mean10']:.1f} 대비 "
                   f"**{n['dev_pct']:+.1f}%**({n['gap']:+.1f}σ, 10년 중 하위 {n['pct10']:.0%}) → 원화 실질 {side}. "
                   f"REER 이 10년 평균으로 돌아간다면 원/달러 약 **{_f(n['neutral'], 0)}원**(다른 통화 대비 원화가 고르게 움직인다는 단순 가정).")
    if fd.ok_bop:
        b = fd.bop
        nc = fd.nowcast_months
        # 대표 월: 월간 통관이 들어온(customs=full) 가장 최근 추정월, 없으면 마지막 달
        full = [m for m in nc if any(k in str(b.loc[m].get("states", "")) for k in ("customs=full", "시점 C", "시점 D"))]
        m0 = full[-1] if full else b.index[-1]
        last = b.loc[m0]
        lab = ("추정" + (", 월간 통관 반영" if full else "")) if last["status"] == "나우캐스트" else "공표"
        band = (f" (80% {last['CA_lo'] / 100:+,.0f}~{last['CA_hi'] / 100:+,.0f})"
                if "CA_lo" in b and np.isfinite(last.get("CA_lo", np.nan)) else "")
        rest = [m for m in nc if m > m0]
        tail = "".join(f" · {m:%m}월(진행 중 추정) 경상 {b.loc[m, 'CA'] / 100:+,.0f}억$, 편차 {b.loc[m, 'GAP'] / 100:+,.0f}억$" for m in rest)
        out.append(f"국제수지 {m0:%Y-%m}({lab}): 경상수지 **{last['CA'] / 100:+,.0f}억$**{band}, "
                   f"주식 순유출 {last['EQ_NET'] / 100:+,.0f}억$(내국인 해외주식 {last['EQA'] / 100:+,.0f} · 외국인 국내주식 {last['EQL'] / 100:+,.0f}) "
                   f"→ 편차 **{last['GAP'] / 100:+,.0f}억$**{tail}" + (" — bop_nowcast 나우캐스트" if nc else "") + ".")
        w = fd.window(3)
        if w:
            out.append(f"최근 3개월 합계: 경상 {w['CA']:+,.0f} · 주식 순유출 {w['EQ_NET']:+,.0f} · 편차 {w['GAP']:+,.0f}억$ "
                       f"(교역액 대비 2005년 이후 상위 {1 - w['gap_ratio_pct']:.0%}) — {flow_tone(w)}.")
    if fd.ok_reer or fd.ok_bop:
        out.append("※ 두 지표는 방향 확률에 넣지 않았다: 2010~2022 검증(연구 T4, 8개 변형)에서 보정 확률을 개선하지 못함 — "
                   "REER 괴리·경상수지는 3개월 뒤 방향과 같은 부호(IC +0.10~0.14)지만 기존 신호(금리차) 이상의 정보가 없었다.")
    return out


def flow_tone(w: dict) -> str:
    """3개월 편차(교역액 대비)를 2005년 이후 분포와 견줘 해석 — 편차 부호와 모순되는 표현을 쓰지 않는다."""
    p, gap = w["gap_ratio_pct"], w["GAP"]
    if gap <= 0:
        return "역사적으로 큰 달러 순수요(원화 약세 쪽 수급)" if p <= 0.2 else "달러 순수요(원화 약세 쪽 수급)"
    if p >= 0.8:
        return "역사적으로 큰 달러 순공급(원화 강세 쪽 수급)"
    if p >= 0.6:
        return "평소보다 많은 달러 순공급(원화 강세 쪽 수급)"
    if p > 0.4:
        return "평소 수준의 달러 순공급"
    return "평소보다 적은 달러 순공급(원화 지지력 약함)"


def headline(fc: E.Forecast) -> str:
    r, c = fc.table.loc[20], fc.calibs[20]
    return (f"1개월 뒤 50% 범위 {_band50_txt(r)} (80% {_band_txt(r)} · 중앙 {_f(r['q0.5'], 0)}) · 방향 {direction_word(r.prob_up, c.k)}"
            f"{'' if c.k <= 0 else f' (상승확률 {r.prob_up:.0%})'}")


def summary_points(fc: E.Forecast) -> list[str]:
    """보고서 맨 위 4~6줄 — 전망 · 동인 · 밸류에이션 · 수급 · 연말."""
    t = fc.table
    out = []
    r5, r20, r60 = t.loc[5], t.loc[20], t.loc[60]
    c20 = fc.calibs[20]
    out.append(f"**1개월** 80% 범위 **{_band_txt(r20)}**(중앙 {_f(r20['q0.5'], 0)}) — {direction_word(r20.prob_up, c20.k)}"
               f"{'' if c20.k <= 0 else f', 상승확률 {r20.prob_up:.0%}'}. 1주 {_band_txt(r5)}, 3개월 {_band_txt(r60)}.")
    drv = top_drivers(fc, 20)
    if drv:
        txt = ", ".join(f"{Fe.SIGNALS[k].split(' (')[0]} {'↑' if v > 0 else '↓'}" for k, v in drv)
        out.append(f"1개월 방향 점수 {t.loc[20, 'score']:+.2f}의 주된 동인: {txt} (↑ = 원/달러 상승 쪽).")
    sf = fc.sf
    z = float(sf.mis_z.iloc[-1])
    state = "적정가보다 높음(원화 저평가)" if z > 1 else "적정가보다 낮음(원화 고평가)" if z < -1 else "적정 범위"
    val = f"단기 적정가 {_f(float(sf.fv.iloc[-1]), 0)}원 — 실제 {float(sf.mis.iloc[-1]) * 100:+.1f}%({z:+.1f}σ), {state}"
    fd = fc.fundamentals
    if fd is not None and fd.ok_reer:
        n = fd.reer_now
        val += f"; 실질실효환율은 10년 평균 대비 {n['dev_pct']:+.1f}%({'원화 실질 저평가' if n['gap'] < 0 else '원화 실질 고평가'})"
    out.append(val + ".")
    if fd is not None and fd.ok_bop:
        w = fd.window(3)
        if w:
            out.append(f"수급(국제수지, 나우캐스트 포함 최근 3개월): 경상 {w['CA']:+,.0f}억$ vs 주식 순유출 {w['EQ_NET']:+,.0f}억$ "
                       f"→ 편차 {w['GAP']:+,.0f}억$, {flow_tone(w)} (2005년 이후 상위 {1 - w['gap_ratio_pct']:.0%}) — 참고 지표(확률 미반영).")
    if fd is not None and fd.ok_supply:
        sp = fd.supply
        cy, ny = fd.supply_meta["cur_year"], fd.supply_meta["next_year"]
        if cy in sp.index and (cy - 1) in sp.index:
            out.append(f"연간 달러 순공급(환헤지 반영): {cy - 1}년 {sp.loc[cy - 1, 'total']:+,.0f}억$ → {_ylab(sp, cy)} "
                       f"**{sp.loc[cy, 'total']:+,.0f}억$**" + (f" → {_ylab(sp, ny)} {sp.loc[ny, 'total']:+,.0f}억$" if ny in sp.index else "")
                       + (f" · 원화가치 {cy}년 YTD {sp.loc[cy, 'krw_chg']:+.1f}%" if pd.notna(sp.loc[cy, 'krw_chg']) else "") + ".")
    ye = year_end(fc)
    if ye:
        d, n, fa = ye
        out.append(f"연말({d:%m-%d}, {n}영업일 후) 80% 범위 {_f(fa[0.10], 0)}~{_f(fa[0.90], 0)}원 · "
                   f"이번 달 말 {_f(fc.fan_at(fc.month_end_days)[0.10], 0)}~{_f(fc.fan_at(fc.month_end_days)[0.90], 0)}원.")
    if abs(fc.ctx["speed5"]) >= 2:
        out.append(f"⚠ 5일 변화가 {fc.ctx['speed5']:+.1f}σ — 급변동 구간, 외환당국 미세조정(스무딩) 경계.")
    return out


SCENARIOS = [
    ("기준", "드라이버 불변 (괴리만 축소)", {}),
    ("달러 강세", "DXY +2%", {"DXY": ("mul", 1.02)}),
    ("달러 약세", "DXY −2%", {"DXY": ("mul", 0.98)}),
    ("위안 약세", "달러/위안 +1%", {"CNY": ("mul", 1.01)}),
    ("위안 강세", "달러/위안 −1%", {"CNY": ("mul", 0.99)}),
    ("위험회피", "VIX +8pt", {"VIX": ("add", 8.0)}),
    ("복합 스트레스", "DXY +2%·위안 +1%·VIX +8", {"DXY": ("mul", 1.02), "CNY": ("mul", 1.01), "VIX": ("add", 8.0)}),
]
# KOSPI·한미 금리차는 롤링 2년 계수 부호가 해마다 바뀌어(다중공선성) 표준 시나리오에서 뺀다 — 대시보드에서 직접 입력 가능.


def scenario_table(fc: E.Forecast, h: int = 20) -> pd.DataFrame:
    """표준 시나리오 → 조건부 원/달러 (STFV 계수 × 드라이버 변화 + 괴리 감쇠). 드라이버 가정이 맞을 때의 값.
    '드라이버 효과' = 시나리오 − 기준(드라이버 그대로) — 괴리 감쇠분을 뺀 순수 드라이버 몫."""
    x = fc.sf.X.dropna().iloc[-1]
    cur = {k: (float(np.exp(x[k])) if k in Fe.LOG_DRIVERS else float(x[k])) for k in Fe.STFV_DRIVERS}
    rows, base = [], None
    for name, desc, spec in SCENARIOS:
        tg = {}
        for k, (op, v) in spec.items():
            tg[k] = cur[k] * v if op == "mul" else cur[k] + v
        sc = E.scenario(fc, tg, h)
        base = sc["level"] if base is None else base
        rows.append({"시나리오": name, "가정": desc, "조건부 원/달러": sc["level"], "현재 대비": sc["level"] - fc.spot,
                     "드라이버 효과": sc["level"] - base, "80% 하단": sc["band80"][0], "80% 상단": sc["band80"][1]})
    return pd.DataFrame(rows)


def level_table(fc: E.Forecast, step: float = 20.0, n: int = 4, hs=(5, 20, 60)) -> pd.DataFrame:
    """레벨 상회 확률 P(종가 > 레벨) — 현재가 근처 ±n 단계."""
    base = round(fc.spot / step) * step
    levels = [base + step * i for i in range(n, -n - 1, -1)]
    return pd.DataFrame({"레벨": levels} | {E.HORIZONS[h]: [E.prob_above(fc, h, lv) for lv in levels] for h in hs})


def track_table(fc: E.Forecast, recent_years: int = 3) -> pd.DataFrame:
    """백테스트 요약 — 전체(2010~)와 최근 N년: 방향 적중(판단일)·AUC·80%/95% 밴드 적중·80% 폭·MAE vs 랜덤워크."""
    if not fc.bt:
        return pd.DataFrame()
    s = fc.bt["summary"]
    g = fc.bt["records"].dropna(subset=["fwd"])
    g = g[g.date >= g.date.max() - pd.DateOffset(years=recent_years)]
    rows = []
    for h, r in s.iterrows():
        x = g[g.h == h]
        call = x[(x.prob - 0.5).abs() > 1e-6]
        zz = (x.fwd - x.mu) / x.sigma
        rows.append({"시계": E.HORIZONS[h], "방향 적중(판단일)": r["적중률(판단일)"], "판단 비중": r["판단 비중"],
                     "AUC": r["AUC"], "50% 적중": r["50% 적중"], "80% 적중": r["80% 적중"], "95% 적중": r["95% 적중"],
                     "80% 폭(원)": r["80% 폭(원)"],
                     "MAE(원)": r["MAE(원)"], "MAE 랜덤워크": r["MAE 랜덤워크(원)"],
                     f"최근 {recent_years}년 방향 적중": float(((call.prob > 0.5) == (call.fwd > 0)).mean()) if len(call) else np.nan,
                     f"최근 {recent_years}년 80% 적중": float(((zz >= x["z0.1"]) & (zz <= x["z0.9"])).mean()) if len(x) else np.nan})
    return pd.DataFrame(rows)


# ── 연간 달러 순공급 (2026-11-16) ───────────────────────────────────────────────
def _ylab(d: pd.DataFrame, y: int) -> str:
    k = d.loc[y, "kind"]
    return f"{y}" + ("E" if k == "추정" else "F" if k == "전망" else "")


def supply_assumptions(fd) -> str:
    """차트 아래 주석 — 진행 중인 해(E)와 다음 해(F)의 가정."""
    if fd is None or not fd.ok_supply:
        return ""
    d, meta = fd.supply, fd.supply_meta
    cy, ny = meta["cur_year"], meta["next_year"]
    parts = []
    n = meta["notes"].get(cy)
    if n:
        eql = ("" if meta["eql_annualize"] else
               f", 외국인 국내주식은 연율화 없이 1~{n['months']}월 실적({d.loc[cy, 'EQL']:+,.0f}억$, 상반기 리밸런싱 매도 일회성 감안)")
        parts.append(f"{cy}E = 경상수지 {d.loc[cy, 'CA']:,.0f}억$({n['ca_src']}) + 금융계정 1~{n['months']}월 실적 ×12/{n['months']}{eql}")
    nn = meta["notes"].get(ny, {})
    if ny in d.index:
        yrs = nn.get("eql_years")
        eq = f"외국인 국내주식 {yrs[0]}~{yrs[1]}년 평균({d.loc[ny, 'EQL']:+,.0f}억$)" if yrs else "외국인 국내주식 0"
        out_txt = (f"내국인 해외투자는 경상흑자에 비례(×{nn.get('ratio', 1):.2f}, {cy}E 환류율 {d.loc[cy, 'recycle']:.0%} 유지)"
                   if nn.get("mode") == "scale" else f"내국인 해외투자 {cy}E 금액 유지")
        rng = meta.get("range")
        parts.append(f"{ny}F = 경상수지 {d.loc[ny, 'CA']:,.0f}억$({nn.get('ca_src', '')}) + {out_txt}, 외국인직접·채권 {cy}E 페이스, {eq}"
                     + (f" — 시나리오 범위 {rng[0]:+,.0f}~{rng[1]:+,.0f}억$" if rng else ""))
    h = meta["hedge"]
    parts.append("환헤지 가정: " + ", ".join(f"{lab} {h[k]:.0%}" for k, lab in
                                          (("DEBTA", "해외채권"), ("EQL", "외국인 국내주식"), ("DEBTL", "외국인 국내채권"),
                                           ("EQA", "해외주식"), ("DIA", "직접투자"))))
    return " · ".join(parts) + " · 가정값은 inputs/manual_inputs.json(대시보드 🌐 탭에서 수정)."


def supply_points(fc: E.Forecast, start: int = 2022) -> list[str]:
    fd = fc.fundamentals
    if fd is None or not fd.ok_supply:
        return []
    from . import charts as C                                  # 지연 import
    d, meta = fd.supply, fd.supply_meta
    yrs = [y for y in d.index if y >= start]
    out = ["연간 달러 순공급(환헤지 반영): " + " → ".join(f"{_ylab(d, y)} **{d.loc[y, 'total']:+,.0f}억$**" for y in yrs) + "."]
    cy = meta["cur_year"]
    if cy in d.index and d.loc[cy, "kind"] == "추정":
        r = d.loc[cy]
        out.append(f"{cy}E 구성: 경상 {r['g_CA']:+,.0f} · 직접투자 {r['g_DI']:+,.0f} · 내국인 해외증권 {r['g_OUT']:+,.0f} · "
                   f"외국인 국내증권 {r['g_IN']:+,.0f}억$ — 경상흑자가 해외투자 유출과 외국인 주식 순매도를 크게 웃돈다.")
    krw = " · ".join(f"{_ylab(d, y)} {d.loc[y, 'krw_chg']:+.1f}%" + (" (YTD)" if d.loc[y, "kind"] == "추정" else "")
                     for y in yrs if pd.notna(d.loc[y, "krw_chg"]))
    ye = C.supply_year_end(fd, fc)
    out.append(f"원화가치(전년 말 대비, + = 강세): {krw}"
               + (f"; {cy}년 말 모형 중앙 {ye['mid']:+.1f}%(원/달러 {_f(ye['level_mid'], 0)}, 80% {ye['lo']:+.1f}~{ye['hi']:+.1f}%)" if ye else "")
               + ".")
    corr = meta.get("corr", np.nan)
    if np.isfinite(corr) and meta.get("corr_years"):
        a, b = meta["corr_years"]
        hist = d[(d["kind"] == "실적") & d["krw_chg"].notna()].loc[max(a, 2015):]
        mis = hist[np.sign(hist["total"]) != np.sign(hist["krw_chg"])]
        ex = ""
        if len(mis):
            y = int(mis["krw_chg"].abs().idxmax())
            ex = f" — 예: {y}년 순공급 {d.loc[y, 'total']:+,.0f}억$에도 원화 {d.loc[y, 'krw_chg']:+.1f}%"
        out.append(f"※ {a}~{b}년 연간 순공급과 원화가치 변화의 상관은 {corr:+.2f}로 약하다{ex}. 수급 규모는 방향의 한 요인일 뿐 "
                   "위험회피·달러 강세가 더 크게 작용한 해가 많아, 확률에는 넣지 않고 맥락으로 본다.")
    return out


# ── 보고서용 압축 문구 (2026-11-16 다듬기) ────────────────────────────────────────
def _drv_txt(fc: E.Forecast, h: int = 20) -> str:
    drv = top_drivers(fc, h)
    if not drv:
        return ""
    side = lambda v: "원화 약세 쪽" if v > 0 else "원화 강세 쪽"        # noqa: E731
    k0, v0 = drv[0]
    txt = f"{Fe.SIGNALS[k0].split(' (')[0]}({side(v0)})이 주도"
    if len(drv) > 1:
        k1, v1 = drv[1]
        txt += f", {Fe.SIGNALS[k1].split(' (')[0]}" + ("은 반대" if np.sign(v1) != np.sign(v0) else "도 같은 쪽") + f"({side(v1)})"
    return txt


def context_line(fc: E.Forecast) -> str:
    """판단 줄 아래 한 줄 맥락 — 밸류에이션·수급·변동성 (확률 밖 정보)."""
    parts = []
    fd = fc.fundamentals
    if fd is not None and fd.ok_reer:
        n = fd.reer_now
        parts.append(f"원화 실질 {abs(n['dev_pct']):.1f}% {'저평가' if n['gap'] < 0 else '고평가'}(REER, 10년 평균 대비)")
    if fd is not None and fd.ok_supply:
        sp, cy = fd.supply, fd.supply_meta["cur_year"]
        if cy in sp.index:
            act = sp[(sp["kind"] == "실적")]
            rank = f"({int(act.index.min())}년 이후 최대)" if len(act) and sp.loc[cy, "total"] > act["total"].max() else ""
            parts.append(f"{_ylab(sp, cy)} 달러 순공급 {sp.loc[cy, 'total']:+,.0f}억${rank}")
    cx = fc.ctx
    lvl = "낮은 편" if cx["vol20"] < 0.85 * cx["vol250"] else "높은 편" if cx["vol20"] > 1.15 * cx["vol250"] else "평균 수준"
    parts.append(f"변동성 {lvl}(실현 1개월 {cx['vol20']:.1f}% vs 1년 평균 {cx['vol250']:.1f}%)")
    return " · ".join(parts)


def report_summary(fc: E.Forecast) -> list[str]:
    """보고서 '핵심 요약' — 굵은 머리말 + 한 줄씩, 5줄 안팎."""
    t = fc.table
    r5, r20, r60 = t.loc[5], t.loc[20], t.loc[60]
    c20 = fc.calibs[20]
    out = [f"**전망** 1개월 50% {_band50_txt(r20)}(80% {_band_txt(r20)}, 중앙 {_f(r20['q0.5'], 0)}) — "
           f"{direction_word(r20.prob_up, c20.k)}" + ("" if c20.k <= 0 else f"(상승 {r20.prob_up:.0%})")
           + f". 50% 기준 1주 {_band50_txt(r5)} · 3개월 {_band50_txt(r60)}."]
    drv = _drv_txt(fc)
    if drv:
        out.append(f"**동인** 1개월 방향 점수 {t.loc[20, 'score']:+.2f} — {drv}.")
    sf = fc.sf
    z = float(sf.mis_z.iloc[-1])
    v = (f"**밸류에이션** 단기 적정가 {_f(float(sf.fv.iloc[-1]), 0)}원(실제 {float(sf.mis.iloc[-1]) * 100:+.1f}%, "
         + ("적정가보다 높음" if z > 1 else "적정가보다 낮음" if z < -1 else "적정 범위") + ")")
    fd = fc.fundamentals
    if fd is not None and fd.ok_reer:
        n = fd.reer_now
        v += f" · REER 10년 평균 대비 {n['dev_pct']:+.1f}%(원화 실질 {'저평가' if n['gap'] < 0 else '고평가'})"
    out.append(v + ".")
    if fd is not None and (fd.ok_supply or fd.ok_bop):
        parts = []
        if fd.ok_supply:
            sp, cy = fd.supply, fd.supply_meta["cur_year"]
            if cy in sp.index and (cy - 1) in sp.index:
                parts.append(f"달러 순공급 {_ylab(sp, cy)} **{sp.loc[cy, 'total']:+,.0f}억$**({cy - 1}년 {sp.loc[cy - 1, 'total']:+,.0f})")
        w = fd.window(3) if fd.ok_bop else {}
        if w:
            parts.append(f"최근 3개월 편차 {w['GAP']:+,.0f}억$(2005년 이후 상위 {1 - w['gap_ratio_pct']:.0%})")
        out.append("**수급** " + " · ".join(parts) + " — 참고 지표(확률 미반영).")
    ye = year_end(fc)
    if ye:
        d, nd, fa = ye
        me = fc.fan_at(fc.month_end_days)
        out.append(f"**연말**({d.month}/{d.day}) 50% {_f(fa[0.25], 0)}~{_f(fa[0.75], 0)}원(80% {_f(fa[0.10], 0)}~{_f(fa[0.90], 0)}, "
                   f"중앙 {_f(fa[0.5], 0)}) · 이번 달 말 50% {_f(me[0.25], 0)}~{_f(me[0.75], 0)}원.")
    if abs(fc.ctx["speed5"]) >= 2:
        out.append(f"⚠ 5일 변화 {fc.ctx['speed5']:+.1f}σ — 급변동 구간, 외환당국 미세조정(스무딩) 경계.")
    return out


def skew_note(fc: E.Forecast) -> str:
    """밴드 중앙과 방향 확률이 엇갈려 보일 때 한 줄 설명: 밴드 분포(최근 8년 표준화 수익률)의 평균 쏠림·꼬리 비대칭."""
    notes = []
    for h, r in fc.table.iterrows():
        if h < 20:
            continue
        gap = r["q0.5"] - fc.spot
        if abs(gap) < max(5.0, 0.25 * (r["q0.9"] - r["q0.1"]) / 2.56):
            continue
        cal = fc.calibs[h]
        grid = np.asarray(cal.grid if cal.grid is not None else list(cal.qz.values()), dtype=float)
        zmean, zmed = float(np.mean(grid)), float(cal.qz[0.5])
        why = []
        if abs(zmean) > 0.05:
            why.append(f"원/달러 {'상승' if zmean > 0 else '하락'} 쪽으로 치우치고(평균 {zmean * r.sigma_pct:+.1f}%)")
        if abs(zmed - zmean) > 0.05:
            why.append(f"{'아래' if zmed > zmean else '위'} 꼬리가 길어 중앙값이 평균보다 {'위' if zmed > zmean else '아래'}에 놓인")
        if not why:
            continue
        notes.append(f"{r['label']} 밴드 중앙({_f(r['q0.5'], 0)})이 현재가보다 {gap:+.0f}원인 것은 방향 신호(상승확률 {r.prob_up:.0%}, "
                     f"추세 가정 없음) 때문이 아니라, 밴드에 쓰는 최근 8년 {r['label']} 수익률 분포가 " + " ".join(why) + " 결과다"
                     + (" — 이 추세를 빼면 2010~22 검증에서 밴드 정확도가 떨어져 그대로 둔다(연구 T5)." if abs(zmean) > 0.05 else "."))
    return " ".join(notes)


def valuation_points(fc: E.Forecast) -> list[str]:
    sf = fc.sf
    z = float(sf.mis_z.iloc[-1])
    out = [f"**단기 적정가** {_f(float(sf.fv.iloc[-1]), 0)}원 — 실제는 {float(sf.mis.iloc[-1]) * 100:+.1f}%({z:+.1f}σ), "
           + ("적정가보다 높다(원화 저평가)" if z > 1 else "적정가보다 낮다(원화 고평가)" if z < -1 else "적정 범위")
           + f". 괴리 반감기 약 {sf.half_life:.0f}영업일 — 5~20일 되돌림 예측력은 없고 60일에 약하게 작동."]
    fd = fc.fundamentals
    if fd is not None and fd.ok_reer:
        n = fd.reer_now
        when = f"{n['neer_date']:%m-%d} 추정" if n.get("extended") else f"{n['month']:%Y-%m}"
        out.append(f"**실질실효환율** {n['level']:.1f}({when}) — 10년 평균 {n['mean10']:.1f} 대비 {n['dev_pct']:+.1f}%"
                   f"({n['gap']:+.1f}σ, 하위 {n['pct10']:.0%}). 평균으로 돌아가면 원/달러 약 **{_f(n['neutral'], 0)}원**(단순 가정).")
    return out


def flow_points(fc: E.Forecast) -> list[str]:
    fd = fc.fundamentals
    if fd is None:
        return []
    out = []
    if fd.ok_supply:
        d, meta = fd.supply, fd.supply_meta
        yrs = [y for y in d.index if y >= 2022]
        out.append("**연간 순공급(환헤지 반영)** " + " → ".join(f"{_ylab(d, y)} {d.loc[y, 'total']:+,.0f}" for y in yrs) + "억$.")
        krw = " · ".join(f"{_ylab(d, y)} {d.loc[y, 'krw_chg']:+.1f}%" for y in yrs if pd.notna(d.loc[y, "krw_chg"]))
        out.append(f"**원화가치**(전년 말 대비) {krw}" + (" (YTD)" if d.loc[meta['cur_year'], 'kind'] == "추정" else "") + ".")
    if fd.ok_supply and fd.supply_meta.get("bridge"):
        d, meta = fd.supply, fd.supply_meta
        cy, ny = meta["cur_year"], meta["next_year"]
        br = meta["bridge"]
        rng = meta.get("range")
        parts = " · ".join(f"{k} {v:+,.0f}" for k, v in br.items() if abs(v) >= 0.5)
        hist = meta.get("recycle_hist")
        out.append(f"**{ny}F {d.loc[ny, 'total']:+,.0f}억$**" + (f"(시나리오 {rng[0]:,.0f}~{rng[1]:,.0f})" if rng else "")
                   + f" — {cy}E 대비 {d.loc[ny, 'total'] - d.loc[cy, 'total']:+,.0f} = {parts}. "
                   + (f"해외투자가 흑자의 {d.loc[cy, 'recycle']:.0%}만 흡수({hist[0]:.0%}~{hist[2]:.0%}였던 {meta['corr_years'][1] - 9}~"
                      f"{meta['corr_years'][1]}년보다 크게 낮음)하는 흐름이 이어진다는 가정이라 높게 나온다." if hist and meta.get("corr_years") else ""))
    if fd.ok_bop:
        b = fd.bop
        nc = fd.nowcast_months
        full = [m for m in nc if any(k in str(b.loc[m].get("states", "")) for k in ("customs=full", "시점 C", "시점 D"))]
        m0 = full[-1] if full else b.index[-1]
        r = b.loc[m0]
        w = fd.window(3)
        out.append(f"**월간** {m0:%Y-%m}{'(추정)' if r['status'] == '나우캐스트' else ''} 경상 {r['CA'] / 100:+,.0f} · 주식 순유출 "
                   f"{r['EQ_NET'] / 100:+,.0f} → 편차 {r['GAP'] / 100:+,.0f}억$"
                   + (f"; 최근 3개월 편차 {w['GAP']:+,.0f}억$ — {flow_tone(w)}" if w else "") + ".")
    return out


def fundamentals_note(fc: E.Forecast) -> str:
    fd = fc.fundamentals
    if fd is None:
        return ""
    corr = ""
    if fd.ok_supply and np.isfinite(fd.supply_meta.get("corr", np.nan)) and fd.supply_meta.get("corr_years"):
        a, b = fd.supply_meta["corr_years"]
        corr = f" 연간 순공급과 원화가치 변화의 상관도 {a}~{b}년 {fd.supply_meta['corr']:+.2f}로 약하다."
    return ("REER·국제수지·연간 수급은 방향 확률에 넣지 않는 맥락 지표다 — 2010~2022 검증(연구 T4, 8개 변형)에서 확률을 개선하지 못했고,"
            + corr)


def recent_track(fc: E.Forecast, h: int = 20, n: int = 7) -> pd.DataFrame:
    """최근 n개월, 매월 첫 영업일에 냈을 h일 전망(현재 모형 표본외 재현)과 실제. 기준일 이후 실현분은 '진행 중'."""
    if not fc.bt:
        return pd.DataFrame()
    g = fc.bt["records"]
    g = g[(g.h == h) & (g.date <= fc.asof)].set_index("date").sort_index()
    if g.empty:
        return pd.DataFrame()
    firsts = g.groupby(g.index.to_period("M")).head(1).iloc[-n:]
    days = fc.daily["USDKRW"].dropna().index
    rows = []
    for d, r in firsts.iterrows():
        lv = lambda q: r["spot"] * np.exp((r["mu"] + r[f"z{q}"] * r["sigma"]) / 100)      # noqa: E731
        lo, mid, hi = lv(0.1), lv(0.5), lv(0.9)
        pos = days.searchsorted(d)
        done = pos + h < len(days)
        real = float(fc.daily["USDKRW"].loc[days[pos + h]]) if done else float(fc.spot)
        call = abs(r["prob"] - 0.5) > 1e-6
        res = ("구간 안" if lo <= real <= hi else "위로 이탈" if real > hi else "아래로 이탈")
        rows.append({"작성일": d, "당시 종가": r["spot"], "상승확률": r["prob"] if call else np.nan,
                     "중앙": mid, "80% 하단": lo, "80% 상단": hi,
                     "실제": real, "실현일": days[pos + h] if done else fc.asof,
                     "결과": res if done else f"진행 중({res})",
                     "방향": ("보류" if not call else ("적중" if (r["prob"] > 0.5) == (real > r["spot"]) else "빗나감"))
                     if done else "-",
                     "완료": done})
    return pd.DataFrame(rows)


# ── 전망 근거 (2026-11-17) ─────────────────────────────────────────────────────
def _chg(d: pd.DataFrame, col: str, n: int) -> float:
    x = d[col].dropna()
    return float((x.iloc[-1] / x.iloc[-1 - n] - 1) * 100) if len(x) > n else np.nan


def _signal_facts(fc: E.Forecast) -> dict[str, str]:
    """신호마다 '지금 실제로 무슨 일이 있었나'를 원 단위·% 로."""
    d = fc.daily
    vix = d["VIX"].dropna()
    f = {
        "riskprem": (f"S&P500 {_chg(d, 'SPX', 20):+.1f}% · SOX {_chg(d, 'SOX', 20):+.1f}% · KOSPI {_chg(d, 'KOSPI', 20):+.1f}% (20일), "
                     f"VIX {vix.iloc[-1]:.1f}"),
        "dollar_mom": f"달러인덱스 20일 {_chg(d, 'DXY', 20):+.1f}%",
        "spot_mom": f"원/달러 20일 {_chg(d, 'USDKRW', 20):+.1f}%",
        "carry": f"미 2년 − 국고 3년 {d['SPREAD'].dropna().iloc[-1]:+.2f}%p",
        "valuation": f"단기 적정가 대비 {float(fc.sf.mis.iloc[-1]) * 100:+.1f}%",
        "lt_rev": f"원/달러 1년 {_chg(d, 'USDKRW', 250):+.1f}%",
    }
    return f


LOGIC = {
    "riskprem": "주가 상승·VIX 하락 뒤엔 원화 약세, 위험회피(주가 하락·VIX 상승) 뒤엔 원화 회복 — 역발상",
    "dollar_mom": "달러가 오르는 흐름이면 원/달러도 이어서 오르는 경향",
    "spot_mom": "원/달러 단기 추세가 이어지는 경향",
    "carry": "미국 금리가 한국보다 높을수록 원화 약세 쪽",
    "valuation": "적정가보다 높으면(원화 약세 과다) 3개월에 걸쳐 되돌림",
    "lt_rev": "1년간 크게 움직인 반대 방향으로 3개월에 걸쳐 되돌림",
}


def basis_table(fc: E.Forecast) -> pd.DataFrame:
    """방향 신호별: 지금 상태(실제 수치) · 해석 논리 · 1개월/3개월 기여 · 과거 근거(IC·일관성) · 근거 강도."""
    s = fc.signals.iloc[-1]
    facts = _signal_facts(fc)
    ic = fc.bt["signal_ic"].set_index("신호") if fc.bt else None
    rows = []
    for k, lab in Fe.SIGNALS.items():
        z = float(s.get(k, np.nan))
        w20, w60 = Fe.WEIGHTS[20].get(k, 0), Fe.WEIGHTS[60].get(k, 0)
        icm = icc = np.nan
        if ic is not None and lab in ic.index:
            icm, icc = float(ic.loc[lab, "IC 1개월"]), float(ic.loc[lab, "일관성 1개월"])
            if w20 == 0:
                icm, icc = float(ic.loc[lab, "IC 3개월"]), float(ic.loc[lab, "일관성 3개월"])
        strength = ("강함" if icm >= 0.08 and icc >= 0.8 else "보통" if icm >= 0.03 and icc >= 0.55 else "약함") if np.isfinite(icm) else "-"
        rows.append({"신호": lab.split(" (")[0], "지금 상태": facts[k], "신호 z": z,
                     "방향": "원화 약세 쪽" if z > 0.25 else "원화 강세 쪽" if z < -0.25 else "중립",
                     "1개월 기여": w20 * z if w20 else np.nan, "3개월 기여": w60 * z if w60 else np.nan,
                     "논리": LOGIC[k], "과거 근거": (f"IC {icm:+.2f} · 연도 {icc:.0%}에서 같은 부호" + ("" if w20 else " (3개월)"))
                     if np.isfinite(icm) else "-", "근거 강도": strength})
    return pd.DataFrame(rows)


def basis_points(fc: E.Forecast) -> list[str]:
    """전망 근거 요약 — 범위(변동성) · 방향(신호) · 중심(분포) · 확률 밖 맥락 · 바뀌는 조건."""
    t = fc.table
    r20, c20 = t.loc[20], fc.calibs[20]
    out = []
    # 1) 범위 폭의 근거: 변동성
    vol_now = float(np.sqrt(fc.hvar[20].iloc[-1] / 20 * 250))
    vol5 = np.sqrt(fc.hvar[20] / 20 * 250).loc[fc.asof - pd.DateOffset(years=5):].median()
    out.append(f"**범위 폭 = 변동성**: 1개월 예측 변동성 {vol_now:.1f}%(연율) — 최근 5년 중앙값 {vol5:.1f}%"
               + ("보다 낮아 범위가 평소보다 좁다" if vol_now < 0.9 * vol5 else "보다 높아 범위가 평소보다 넓다" if vol_now > 1.1 * vol5
                  else "와 비슷한 평소 수준")
               + f". 1개월 50% 범위 폭 {r20['q0.75'] - r20['q0.25']:.0f}원, 80% {r20['q0.9'] - r20['q0.1']:.0f}원.")
    # 2) 방향의 근거: 신호 기여
    b = basis_table(fc).dropna(subset=["1개월 기여"])
    b = b.reindex(b["1개월 기여"].abs().sort_values(ascending=False).index)
    lead = b.iloc[0]
    parts = " · ".join(f"{r['신호']} {r['1개월 기여']:+.2f}({r['방향']})" for _, r in b.iterrows())
    word = direction_word(r20.prob_up, c20.k)
    out.append(f"**방향 = 신호 합계** {r20['score']:+.2f} → {word}" + ("" if c20.k <= 0 else f"(상승확률 {r20.prob_up:.0%})")
               + f". 주도 신호 **{lead['신호']}**({lead['지금 상태']}) — 과거 근거 **{lead['근거 강도']}**. 신호별 기여는 아래 표.")
    # 3) 확률 크기의 근거: 보정
    out.append("**확률 크기 = 과거 실적 보정**: 같은 점수일 때 최근 8년 동안 실제로 오른 비율 — 1개월 방향 적중은 과거 약 60%.")
    # 4) 중심의 근거
    out.append("**중앙값 = 현재가 + 작은 기대변화 + 분포 모양**: 1개월 기대변화 "
               f"{r20.mu_pct:+.2f}%(약 {fc.spot * r20.mu_pct / 100:+.0f}원) — 방향 신호가 약해 중앙값은 현재가 근처에 머문다.")
    # 5) 확률 밖 맥락
    fd = fc.fundamentals
    ctx = []
    if fd is not None and fd.ok_reer:
        n = fd.reer_now
        ctx.append(f"원화 실질가치 {abs(n['dev_pct']):.1f}% {'저평가' if n['gap'] < 0 else '고평가'}")
    if fd is not None and fd.ok_supply:
        sp, cy = fd.supply, fd.supply_meta["cur_year"]
        ctx.append(f"{_ylab(sp, cy)} 달러 순공급 {sp.loc[cy, 'total']:+,.0f}억$")
    if getattr(fc, "dxy", None) is not None:
        o = fc.dxy.table.loc[20]
        ctx.append(f"DXY 1개월 80% {o['q0.1']:.1f}~{o['q0.9']:.1f}(원/달러 영향 {o['krw_lo'] - o['krw_base']:+.0f}~{o['krw_hi'] - o['krw_base']:+.0f}원)")
    if ctx:
        out.append("**확률에 넣지 않은 맥락**: " + " · ".join(ctx) + " — 중장기 방향성 참고용(검증에서 1~3개월 확률 개선 없음).")
    # 6) 전망이 바뀌는 조건
    trig = {"riskprem": "주가가 다시 오르고 VIX가 내려가면 이 근거가 약해진다(원화 강세 쪽 → 중립·약세 쪽)" if lead["1개월 기여"] < 0
            else "주가가 꺾이고 VIX가 오르면 이 근거가 약해진다",
            "dollar_mom": "달러인덱스 흐름이 반대로 돌면 근거가 바뀐다",
            "spot_mom": "원/달러 20일 추세가 반대로 돌면 근거가 바뀐다",
            "carry": "한미 금리차가 크게 움직이면 근거가 바뀐다"}
    key = next(k for k, v in Fe.SIGNALS.items() if v.split(" (")[0] == lead["신호"])
    out.append(f"**전망이 바뀌는 조건**: {trig.get(key, '주도 신호가 반대로 돌면 방향 판단이 바뀐다')}. "
               "방향 근거는 매일 갱신된다 — 범위(50%·80%)는 변동성이 크게 변하지 않는 한 안정적이다.")
    return out


# ── 결론 먼저 (2026-11-17) ─────────────────────────────────────────────────────
PLAIN = {   # 보고서 독자용 쉬운 이름
    "riskprem": "위험심리 역발상(주가·VIX)", "dollar_mom": "글로벌 달러 흐름", "spot_mom": "원/달러 단기 추세",
    "carry": "한미 금리차", "valuation": "적정가 되돌림", "lt_rev": "1년 추세 되돌림",
}
WHY = {     # 신호가 (+/−) 쪽일 때 한 줄 이유
    "riskprem": ("주가 강세·VIX 하락 뒤라 원화가 쉬어갈 차례", "주가 급락·VIX 상승 뒤라 원화 반등 패턴"),
    "dollar_mom": ("글로벌 달러가 강해지는 흐름", "글로벌 달러가 약해지는 흐름"),
    "spot_mom": ("원/달러 상승 추세가 이어지는 중", "원/달러 하락 추세가 이어지는 중"),
    "carry": ("미국 금리가 한국보다 높아 원화에 불리", "한미 금리차가 원화에 유리"),
    "valuation": ("원/달러가 적정가보다 낮아 반등 여지", "원/달러가 적정가보다 높아 되돌림 여지"),
    "lt_rev": ("1년간 많이 내린 뒤 되돌림 여지", "1년간 많이 오른 뒤 되돌림 여지"),
}


def _move_word(p: float, k: float) -> tuple[str, str]:
    """(화살표 문구, 원화 관점)"""
    if k <= 0 or 0.46 < p < 0.54:
        return "→ 보합 (방향 중립)", "뚜렷한 방향 없음"
    strong = p >= 0.60 or p <= 0.40
    if p > 0.5:
        return ("↑ 상승 우세" if strong else "↗ 소폭 상승 우세"), "원화 약세 쪽"
    return ("↓ 하락 우세" if strong else "↘ 소폭 하락 우세"), "원화 강세 쪽"


def hero(fc: E.Forecast, h: int = 20) -> dict:
    r, c = fc.table.loc[h], fc.calibs[h]
    arrow, side = _move_word(r.prob_up, c.k)
    drv = top_drivers(fc, h, 1)
    key, val = drv[0] if drv else (None, 0.0)
    bt = basis_table(fc) if fc.bt else None
    strength = ""
    if bt is not None and key:
        row = bt[bt["신호"] == Fe.SIGNALS[key].split(" (")[0]]
        strength = str(row["근거 강도"].iloc[0]) if len(row) else ""
    why = WHY.get(key, ("", ""))[0 if val > 0 else 1] if key else ""
    return {"h": E.HORIZONS[h], "lo50": r["q0.25"], "hi50": r["q0.75"], "lo80": r["q0.1"], "hi80": r["q0.9"],
            "mid": r["q0.5"], "arrow": arrow, "side": side, "prob": r.prob_up, "k": c.k,
            "driver": PLAIN.get(key, ""), "why": why, "strength": strength}


def takeaways(fc: E.Forecast) -> dict[str, str]:
    """섹션마다 맨 위 한 줄 결론."""
    t = fc.table
    out = {}
    hz = hero(fc)
    vol_now = float(np.sqrt(fc.hvar[20].iloc[-1] / 20 * 250))
    vol5 = float(np.sqrt(fc.hvar[20] / 20 * 250).loc[fc.asof - pd.DateOffset(years=5):].median())
    vtxt = "평소보다 좁은" if vol_now < 0.9 * vol5 else "평소보다 넓은" if vol_now > 1.1 * vol5 else "평소 수준의"
    out["basis"] = (f"{vtxt} 범위에, 방향은 '{hz['driver']}'이 이끄는 {hz['arrow'].split(' ', 1)[1]}"
                    + (f" — 근거 강도 {hz['strength']}" if hz["strength"] else ""))
    out["outlook"] = (f"50% 범위 1주 {_f(t.loc[5, 'q0.25'], 0)}~{_f(t.loc[5, 'q0.75'], 0)} · 1개월 {_f(t.loc[20, 'q0.25'], 0)}~"
                      f"{_f(t.loc[20, 'q0.75'], 0)} · 3개월 {_f(t.loc[60, 'q0.25'], 0)}~{_f(t.loc[60, 'q0.75'], 0)}원")
    drv = top_drivers(fc, 20, 2)
    out["drivers"] = " · ".join(f"{PLAIN[k]}: {WHY[k][0 if v > 0 else 1]}" for k, v in drv) if drv else ""
    sf = fc.sf
    z = float(sf.mis_z.iloc[-1])
    v = f"단기 적정가 {_f(float(sf.fv.iloc[-1]), 0)}원 " + ("부근" if abs(z) < 1 else "보다 높음" if z > 0 else "보다 낮음")
    fd = fc.fundamentals
    if fd is not None and fd.ok_reer:
        n = fd.reer_now
        v += f" · 원화 실질가치 {abs(n['dev_pct']):.1f}% {'저평가' if n['gap'] < 0 else '고평가'}"
    out["value"] = v
    if fd is not None and fd.ok_supply:
        sp, cy = fd.supply, fd.supply_meta["cur_year"]
        act = sp[sp["kind"] == "실적"]
        rec = " — 2010년 이후 최대" if len(act) and sp.loc[cy, "total"] > act["total"].max() else ""
        out["flow"] = f"{_ylab(sp, cy)} 달러 순공급 {sp.loc[cy, 'total']:+,.0f}억${rec} (원화 강세 쪽 수급, 확률엔 미반영)"
    st = scenario_table(fc)
    up = st.loc[st["드라이버 효과"].idxmax()]
    dn = st.loc[st["드라이버 효과"].idxmin()]
    out["risk"] = (f"가장 큰 상승 위험: {up['시나리오']}({up['가정']}) {up['드라이버 효과']:+,.0f}원 · "
                   f"가장 큰 하락 요인: {dn['시나리오']}({dn['가정']}) {dn['드라이버 효과']:+,.0f}원")
    if fc.bt:
        s = fc.bt["summary"]
        rt = recent_track(fc, 20)
        done = rt[rt["완료"]] if len(rt) else rt
        tail = f" · 최근 {len(done)}건 중 {int((done['결과'] == '구간 안').sum())}건 구간 안" if len(done) else ""
        out["track"] = (f"1개월 방향 적중 {s.loc[20, '적중률(판단일)']:.0%} · 80% 범위 적중 {s.loc[20, '80% 적중']:.0%}{tail}")
    return out
