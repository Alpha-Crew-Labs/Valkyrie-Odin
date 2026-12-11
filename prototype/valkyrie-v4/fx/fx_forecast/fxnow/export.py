"""내보내기 — 엑셀(예측·신호·펀더멘털·백테스트) + 보고용 HTML 리포트.

리포트(2026-11 개편): 한 줄 판단 → KPI 8칸 → 핵심 요약 → 전망(팬차트·레벨 확률) → 동인 → 밸류에이션·수급(REER·국제수지·적정가)
→ 시나리오·리스크 → 모형 성적 → 부록(접기: 방법론·연구·외화자금·데이터 상태).
차트는 라이트 토큰으로 만든 Plotly JSON 하나를 페이지가 테마(라이트/다크, OS 설정 또는 버튼)에 맞춰 색만 바꿔 그린다.
"""
from __future__ import annotations

import html
import io
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from . import charts as C
from . import engine as E
from . import features as Fe
from . import funding as Fu
from . import howto as HT
from . import narrative as N
from .settings import OUTPUT_DIR


# ── 엑셀 ─────────────────────────────────────────────────────────────────────
def _frames(fc: E.Forecast) -> dict[str, pd.DataFrame]:
    t = fc.table.reset_index()
    fan = fc.fan.copy()
    fan.insert(0, "날짜", fc.fan_dates[:len(fan)].strftime("%Y-%m-%d"))
    fan.index.name = "영업일"
    hist = pd.concat([fc.daily["USDKRW"], fc.sf.fv.rename("적정가"), (fc.sf.mis * 100).rename("괴리%"),
                      fc.sf.mis_z.rename("괴리z")] + [fc.scores[h].rename(f"점수 {E.HORIZONS[h]}") for h in E.HORIZONS]
                     + [fc.signals], axis=1).loc["2010":]
    hist.index = hist.index.strftime("%Y-%m-%d")
    out = {"forecast": t, "fan": fan.reset_index(), "signals_now": N.signal_table(fc), "history": hist.reset_index(),
           "scenarios": N.scenario_table(fc), "level_probs": N.level_table(fc),
           "stfv_betas": fc.sf.betas.dropna().iloc[-500:].reset_index()}
    fd = fc.fundamentals
    if fd is not None and fd.ok_bop:
        b = fd.bop.copy()
        num = [c for c in b.columns if c not in ("status", "release", "known", "states")]
        b[num] = b[num].astype(float) / 100
        b.index = pd.Index(b.index.strftime("%Y-%m"), name="월")
        out["bop_억달러"] = b.reset_index()
    if fd is not None and fd.ok_supply:
        out["usd_supply_억달러"] = supply_frame(fd).reset_index()
    if fd is not None and fd.ok_reer:
        r = fd.reer.copy()
        r.index = pd.Index(r.index.strftime("%Y-%m"), name="월")
        out["reer"] = r.reset_index()
    fu = fc.funding
    if fu is not None and fu.ok:
        f = fu.df.loc[fu.df.index[-1] - pd.DateOffset(years=10):].rename(columns=Fu.LABEL)   # 기준일 기준 최근 10년
        f.index = pd.Index(f.index.strftime("%Y-%m-%d"), name="날짜")
        out["funding"] = f.reset_index()
    if fc.bt:
        out["backtest"] = fc.bt["summary"].reset_index()
        out["backtest_by_year"] = fc.bt["by_year"].reset_index()
        out["signal_ic"] = fc.bt["signal_ic"]
    return out


def supply_frame(fd) -> pd.DataFrame:
    """연간 달러 순공급 표 (억$): 원 항목(헤지 전) · 헤지 반영 합계 · 원화가치 변화."""
    from .fundamentals import SUPPLY, SUPPLY_LABEL
    d = fd.supply
    t = pd.DataFrame(index=pd.Index([N._ylab(d, y) for y in d.index], name="연도"))
    t["구분"] = d["kind"].to_numpy()
    for k in SUPPLY:
        t[SUPPLY_LABEL[k]] = d[k].to_numpy()
    t["달러 순공급(헤지 반영)"] = d["total"].to_numpy()
    t["헤지 미반영 합계"] = d["unhedged_total"].to_numpy()
    t["연말 원/달러"] = d["usdkrw_end"].to_numpy()
    t["원화가치 변화(전년 말 대비 %)"] = d["krw_chg"].to_numpy()
    t["원화가치 변화(연평균 %)"] = d["krw_chg_avg"].to_numpy()
    return t


def to_excel_bytes(fc: E.Forecast) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for name, df in _frames(fc).items():
            out = df.copy()
            for c in out.columns:                                   # 소수 둘째 자리까지 (object 열의 실수 포함)
                if out[c].dtype == object:
                    out[c] = out[c].map(lambda v: round(v, 2) if isinstance(v, float) else v)
                elif out[c].dtype.kind == "f":
                    out[c] = out[c].round(2)
            out.to_excel(w, sheet_name=name[:31], index=False)
    return buf.getvalue()


def save_excel(fc: E.Forecast, path: Path | None = None) -> Path:
    path = Path(path or OUTPUT_DIR / f"usdkrw_forecast_{fc.asof:%Y%m%d}.xlsx")
    path.write_bytes(to_excel_bytes(fc))
    return path


# ── 문구 ─────────────────────────────────────────────────────────────────────
METHOD = (
    "무엇을 예측하나 — 서울 외환시장 원/달러 종가(15:30)의 1일·1주·1개월·3개월 뒤 분포(밴드)와 방향 확률.\n"
    "• 밴드: 일별 변동성 = GARCH(1,1) 50% + EWMA(λ 0.94·0.99) 50%, h일 누적 표준편차 × 최근 8년 '표준화 수익률의 경험분위수'"
    "(정규분포가 아니라 실제 꼬리 모양 — 위·아래 비대칭 반영). GARCH 계수는 해마다 전년 말까지 자료로 재추정.\n"
    "• 방향: 경제적 사전 부호를 고정한 6개 신호(위험프리미엄·달러 모멘텀·원/달러 추세·한미 금리차·적정가 괴리·장기 되돌림)의 "
    "가중 점수 → 최근 8년 표본으로 확률 보정(절편 0 = 추세 가정 없음, 기울기 음수면 '판단 보류'). 핵심은 위험프리미엄 "
    "(주가 상승·VIX 하락 뒤 원화 약세, 위험회피 뒤 원화 회복): 2008~ 1개월 IC +0.11, 19년 중 18년 같은 부호.\n"
    "• 단기 적정가(STFV): 롤링 2년 회귀 log(원/달러) ~ DXY·위안·KOSPI·한미 금리차·VIX. 괴리는 5~20일 되돌림 예측력이 없고 60일에 약함 → "
    "설명·시나리오용(3개월 점수에만 25%).\n"
    "• 펀더멘털(참고): BIS 실질실효환율(REER, 10년 평균 대비 괴리)과 국제수지(ECOS 공표치 + bop_nowcast 나우캐스트: 경상수지·"
    "주식 자금, 편차 = 경상 − 주식 순유출). 검증에서 방향 확률을 개선하지 못해 확률에는 넣지 않고 맥락으로 보여 준다.\n"
    "• 시점 규칙: 서울 15:30 에 알려진 값만 — 뉴욕 마감 계열(DXY·S&P·SOX·VIX·미 국채)은 전일 값, Yahoo 통화는 전일 아침 값, "
    "REER 은 BIS 공표분(약 6주 지연)을 일별 NEER(약 1주 지연)로 연장.\n\n"
    "한계: ① 방향 예측력은 작다(1개월 판단일 적중 약 60%) — 포지션 크기보다 기울기 참고용. ② 신호가 작동하지 않는 국면에서는 "
    "판단 보류가 길다. ③ 외환당국 개입·국민연금 환헤지·지정학 이벤트는 모형 밖. ④ 신호 선택은 2008~2026 자료를 본 뒤 정했다."
)

RESEARCH = (
    "고도화 연구 — 선택 구간(2010~2022.9)에서만 탐색, 2023~ 홀드아웃은 최종 후보만 한 번 검증.\n"
    "• 1라운드(2026-10-22, 73개): 정보 시점·아침 모드, 신규 신호 34개(아시아 통화, 금리 곡선, 신용·원자재, 외국인 수급, 계절성), "
    "결합 방법 25개(국면 필터, 적응 가중, 로지스틱·부스팅) → 홀드아웃 통과 0. 반영: 1주 가중치 버그 수정, 09:00 시가 기준 '오늘 종가' "
    "밴드(80% 폭 −32%), Yahoo KRW=X 참고 시세 표기, 보정 기울기 감시.\n"
    "• 2라운드(36개): 스왑포인트·CRS/IRS 베이시스·CNH·관세청 무역수지·외환보유액·VXEEM·EVZ·뉴스심리 → 무역수지 비율(3개월)이 "
    "선택 구간 3개월 AUC .484→.545 였지만 홀드아웃에서 소멸 → 기각.\n"
    "• 3라운드 T4(2026-11-16, 8개): bop_nowcast 의사-실시간 나우캐스트로 만든 경상수지 비율·편차(경상−주식 순유출)·주식 순유출, "
    "BIS REER 10년/5년 괴리(월·일 연장·비선형 2종). 경상수지(3개월 IC +.11)·REER(+.10~.14, 13년 중 9~11년 같은 부호)는 예상 부호였지만 "
    "보정 확률(AUC) 개선이 유의하지 않음, 편차는 정보 없음, 주식 순유출은 반대 부호 → 선택 단계에서 모두 탈락(홀드아웃 미개봉). "
    "누적 117개 변형 중 운영 신호를 이긴 것 0개 — 고정 부호 단순 합성이 가장 견고.\n"
    "• 재검정: 2027-12 자료가 쌓인 뒤 각 research/*/candidates.py · research/T4/run.py 공식 그대로(재조정 금지)."
)


# ── HTML 조각 ────────────────────────────────────────────────────────────────
def _rich(line: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(line))


def _e(x) -> str:
    return html.escape(str(x))


def _pts(lines: list[str], cls: str = "pts") -> str:
    return f'<ul class="{cls}">' + "".join(f"<li>{_rich(x)}</li>" for x in lines) + "</ul>"


class _Figs:
    """그림 JSON 을 모아 페이지 끝 <script type=application/json> 으로 싣는다."""

    def __init__(self):
        self.items: list[tuple[str, str]] = []

    def card(self, fig, note: str = "", extra: str = "", cls: str = "") -> str:
        fid = f"fig{len(self.items) + 1}"
        title, sub = C.split_title(fig)
        h = int(fig.layout.height or 400) - 50
        self.items.append((fid, C.fig_json(fig).replace("</", "<\\/")))
        return (f'<figure class="card {cls}"><figcaption><h3>{_e(title)}</h3>'
                + (f'<p class="sub">{_e(sub)}</p>' if sub else "")
                + f'</figcaption><div class="chart" id="{fid}" style="min-height:{max(h, 220)}px"></div>'
                + (f'<p class="note">{note}</p>' if note else "") + extra + _how(HT.for_title(title)) + "</figure>")

    def scripts(self) -> str:
        return "".join(f'<script type="application/json" data-fig="{fid}">{js}</script>' for fid, js in self.items)


def _cbar(v: float, scale: float = 0.6) -> str:
    """표 안 기여 막대: 가운데 0, 오른쪽 주황(원화 약세 쪽) · 왼쪽 파랑(원화 강세 쪽) + 숫자."""
    w = min(abs(v) / scale, 1.0) * 40
    col = "var(--up)" if v > 0 else "var(--dn)"
    x = 40 if v > 0 else 40 - w
    return (f"<span class='cb'><svg viewBox='0 0 80 10' aria-hidden='true'><rect x='39.5' y='0' width='1' height='10' style='fill:var(--axis)'/>"
            f"<rect x='{x:.1f}' y='2' width='{w:.1f}' height='6' rx='2' style='fill:{col}'/></svg>{v:+.2f}</span>")


def _basis_html(fc: E.Forecast) -> str:
    if not fc.bt:
        return ""
    t = N.basis_table(fc)
    rows = []
    for _, r in t.iterrows():
        cls = "up" if r["방향"] == "원화 약세 쪽" else "dn" if r["방향"] == "원화 강세 쪽" else ""
        c1 = "-" if pd.isna(r["1개월 기여"]) else _cbar(r["1개월 기여"])
        c3 = "-" if pd.isna(r["3개월 기여"]) else _cbar(r["3개월 기여"])
        rows.append(f"<tr><td class='wrap' style='min-width:220px'><b>{_e(r['신호'])}</b><br><small>{_e(r['논리'])}</small></td>"
                    f"<td class='l wrap' style='min-width:170px'>{_e(r['지금 상태'])}</td><td class='{cls}'>{_e(r['방향'])}</td>"
                    f"<td>{c1}</td><td>{c3}</td><td class='l wrap'>{_e(r['과거 근거'])}</td>"
                    f"<td><b>{_e(r['근거 강도'])}</b></td></tr>")
    return ("<figure class='card'><figcaption><h3>방향 근거 — 신호별 현재 상태와 과거 검증</h3><p class='sub'>기여 = 가중치 × 신호 세기(z), "
            "+ = 원/달러 상승(원화 약세) 쪽 · 과거 근거 = 2008~ 신호와 이후 수익률의 순위상관(IC)과 해마다 같은 부호였던 비율</p></figcaption>"
            "<div class='tw'><table class='tbl'><thead><tr><th>신호 · 논리</th><th class='l'>지금 상태</th><th>방향</th><th>1개월 기여</th>"
            "<th>3개월 기여</th><th class='l'>과거 근거</th><th>근거 강도</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table></div>" + _how("basis") + "</figure>")


def _how(lines_or_key) -> str:
    """'해석 방법' 접는 칸 (기본 닫힘)."""
    lines = HT.TEXT.get(lines_or_key, []) if isinstance(lines_or_key, str) else (lines_or_key or [])
    if not lines:
        return ""
    return ("<details class='tv how'><summary>해석 방법</summary><ul class='pts'>"
            + "".join(f"<li>{_e(x)}</li>" for x in lines) + "</ul></details>")


def _dir_chip(p: float, k: float) -> str:
    word = N.direction_word(p, k)
    cls = "flat" if k <= 0 or 0.46 < p < 0.54 else ("up" if p > 0.5 else "dn")
    return f'<span class="chip {cls}"><i></i>{N.arrow(p, k)} {_e(word)}</span>'


def _range_svg(r, lo_dom: float, hi_dom: float, spot: float) -> str:
    """KPI 카드용 미니 범위 막대: 80%(옅게)·50%(진하게)·중앙 눈금·현재가 점선. 세 카드가 같은 축 → 폭 비교 가능."""
    W = 200.0
    x = lambda v: max(0.0, min(W, (v - lo_dom) / (hi_dom - lo_dom) * W))      # noqa: E731
    return (f"<svg class='rb' viewBox='0 0 {W:.0f} 22' preserveAspectRatio='none' aria-hidden='true'>"
            f"<rect x='{x(r['q0.1']):.1f}' y='7' width='{x(r['q0.9']) - x(r['q0.1']):.1f}' height='8' rx='4' style='fill:var(--accent);opacity:.25'/>"
            f"<rect x='{x(r['q0.25']):.1f}' y='5' width='{x(r['q0.75']) - x(r['q0.25']):.1f}' height='12' rx='4' style='fill:var(--accent);opacity:.8'/>"
            f"<rect x='{x(r['q0.5']) - 1:.1f}' y='2' width='2.5' height='18' style='fill:var(--ink)'/>"
            f"<line x1='{x(spot):.1f}' x2='{x(spot):.1f}' y1='0' y2='22' style='stroke:var(--up);stroke-width:2'/></svg>")


def _prob_svg(p: float, k: float) -> str:
    """상승확률 미터: 0~100%, 왼쪽(파랑) = 하락 쪽, 오른쪽(주황) = 상승 쪽, 검은 점 = 현재 확률."""
    if k <= 0:
        p = 0.5
    W = 200.0
    return (f"<svg class='pm' viewBox='0 0 {W:.0f} 14' preserveAspectRatio='none' aria-hidden='true'>"
            "<rect x='0' y='5' width='100' height='4' rx='2' style='fill:var(--dn);opacity:.35'/>"
            "<rect x='100' y='5' width='100' height='4' rx='2' style='fill:var(--up);opacity:.35'/>"
            "<rect x='99.5' y='2' width='1' height='10' style='fill:var(--muted)'/>"
            f"<circle cx='{p * W:.1f}' cy='7' r='5' style='fill:var(--ink);stroke:var(--surface);stroke-width:2'/></svg>")


def _hero_html(fc: E.Forecast) -> str:
    """맨 위 결론 카드 3칸: 예상 범위 · 방향 · 핵심 이유 (큰 글씨)."""
    hz = N.hero(fc)
    side_cls = "up" if "약세" in hz["side"] else "dn" if "강세" in hz["side"] else "flat"
    prob = "판단 보류" if hz["k"] <= 0 else f"상승확률 {hz['prob']:.0%}"
    return (f"<section class='hero'>"
            f"<div class='hc'><div class='ht'>{_e(hz['h'])} 뒤 예상 범위 <small>(확률 50%)</small></div>"
            f"<div class='hv'>{hz['lo50']:,.0f}<span class='til'>~</span>{hz['hi50']:,.0f}<span class='u'>원</span></div>"
            f"<div class='hs'>중앙 {hz['mid']:,.0f} · 넓게 보면(80%) {hz['lo80']:,.0f}~{hz['hi80']:,.0f}</div></div>"
            f"<div class='hc {side_cls}'><div class='ht'>방향</div><div class='hv'>{_e(hz['arrow'])}</div>"
            f"<div class='hs'>{_e(hz['side'])} · {prob}</div>{_prob_svg(hz['prob'], hz['k'])}</div>"
            f"<div class='hc'><div class='ht'>핵심 이유</div><div class='hv sm'>{_e(hz['why'] or '-')}</div>"
            f"<div class='hs'>{_e(hz['driver'])}" + (f" · 과거 근거 <b>{_e(hz['strength'])}</b>" if hz['strength'] else "")
            + "</div></div></section>")


def _take(fc_take: dict, key: str) -> str:
    v = fc_take.get(key)
    return f"<p class='take'>{_e(v)}</p>" if v else ""


def _kpis(fc: E.Forecast) -> str:
    px = fc.daily["USDKRW"].dropna()
    t3 = fc.table.loc[60]
    lo_dom, hi_dom = min(t3["q0.1"], fc.spot) - 5, max(t3["q0.9"], fc.spot) + 5
    tiles = [("원/달러 종가", f"{fc.spot:,.1f}",
              f"{fc.asof:%m-%d} · 전일 {px.iloc[-1] - px.iloc[-2]:+.1f}원 · 52주 범위 중 {fc.ctx['pos52']:.0%}")]
    for h in (5, 20, 60):
        r, c = fc.table.loc[h], fc.calibs[h]
        tiles.append((f"{E.HORIZONS[h]} 뒤 · 50% 범위", f"{r['q0.25']:,.0f}~{r['q0.75']:,.0f}",
                      _range_svg(r, lo_dom, hi_dom, fc.spot)
                      + f"80% {r['q0.1']:,.0f}~{r['q0.9']:,.0f} · 중앙 {r['q0.5']:,.0f}<br>"
                      + _prob_svg(r.prob_up, c.k)
                      + ("판단 보류" if c.k <= 0 else f"상승확률 {r.prob_up:.0%}") + f" {_dir_chip(r.prob_up, c.k)}"))
    sf = fc.sf
    tiles.append(("단기 적정가 (STFV)", f"{sf.fv.iloc[-1]:,.0f}",
                  f"실제 {sf.mis.iloc[-1] * 100:+.1f}% ({sf.mis_z.iloc[-1]:+.1f}σ) · R² {sf.r2.dropna().iloc[-1]:.2f}"))
    fd = fc.fundamentals
    if fd is not None and fd.ok_reer:
        n = fd.reer_now
        tiles.append(("실질실효환율 (REER)", f"{n['level']:.1f}",
                      f"10년 평균 대비 {n['dev_pct']:+.1f}% · 하위 {n['pct10']:.0%}<br>평균 회귀 시 약 {n['neutral']:,.0f}원"))
    else:
        tiles.append(("실질실효환율 (REER)", "-", "BIS 데이터 없음"))
    w = fd.window(3) if fd is not None and fd.ok_bop else {}
    if fd is not None and fd.ok_supply and fd.supply_meta.get("cur_year") in fd.supply.index:
        sp, cy, ny = fd.supply, fd.supply_meta["cur_year"], fd.supply_meta["next_year"]
        prev = f"{cy - 1}년 {sp.loc[cy - 1, 'total']:+,.0f}" if (cy - 1) in sp.index else ""
        nxt = f" · {N._ylab(sp, ny)} {sp.loc[ny, 'total']:+,.0f}" if ny in sp.index else ""
        tiles.append((f"달러 순공급 {N._ylab(sp, cy)} (환헤지 반영)", f"{sp.loc[cy, 'total']:+,.0f}억$",
                      f"{prev}{nxt}" + (f"<br>최근 3개월 편차 {w['GAP']:+,.0f}억$ (상위 {1 - w['gap_ratio_pct']:.0%})" if w else "")))
    elif w:
        tiles.append(("국제수지 수급 (3개월)", f"{w['GAP']:+,.0f}억$",
                      f"경상 {w['CA']:+,.0f} − 주식 순유출 {w['EQ_NET']:,.0f}<br>2005년 이후 상위 {1 - w['gap_ratio_pct']:.0%}"
                      + (" · 나우캐스트 포함" if fd.nowcast_months else "")))
    else:
        tiles.append(("국제수지 수급", "-", "데이터 없음"))
    tiles.append(("변동성 (1개월 예측, 연율)", f"{np.sqrt(fc.hvar[20].iloc[-1] / 20 * 250):.1f}%",
                  f"실현 1개월 {fc.ctx['vol20']:.1f}% · 1년 {fc.ctx['vol250']:.1f}%"))
    return '<section class="kpis">' + "".join(
        f'<div class="kpi"><div class="t">{_e(t)}</div><div class="v">{v}</div><div class="s">{s}</div></div>'
        for t, v, s in tiles) + "</section>" + _how("kpi")


def _cov_txt(fc: E.Forecast, col: str) -> str:
    """백테스트 밴드 적중률 범위(1주~3개월) 문구."""
    if not fc.bt or col not in fc.bt["summary"]:
        return "-"
    v = fc.bt["summary"].loc[[h for h in (5, 20, 60) if h in fc.bt["summary"].index], col]
    return f"{v.min():.0%}~{v.max():.0%}"


def _horizon_html(fc: E.Forecast) -> str:
    rows = []
    for h, r in fc.table.iterrows():
        c = fc.calibs[h]
        rows.append(f"<tr><td>{_e(r['label'])}</td><td class='l'>{_dir_chip(r.prob_up, c.k)}</td>"
                    f"<td>{'–' if c.k <= 0 else f'{r.prob_up:.0%}'}</td><td><b>{r['q0.5']:,.1f}</b></td>"
                    f"<td><b>{r['q0.25']:,.0f} ~ {r['q0.75']:,.0f}</b></td><td>{r['q0.1']:,.0f} ~ {r['q0.9']:,.0f}</td>"
                    f"<td>{r['q0.025']:,.0f} ~ {r['q0.975']:,.0f}</td><td>{r.sigma_pct:.2f}%</td></tr>")
    return ("<div class='tw'><table class='tbl'><thead><tr><th>시계</th><th class='l'>방향</th><th>상승확률</th><th>중앙</th>"
            "<th>50% 범위</th><th>80% 범위</th><th>95% 범위</th><th>변동성 σ</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table></div>" + _how("horizon"))


def _level_html(fc: E.Forecast) -> str:
    t = N.level_table(fc)
    hs = [c for c in t.columns if c != "레벨"]
    body = []
    for _, r in t.iterrows():
        near = abs(r["레벨"] - fc.spot) <= 10
        cells = "".join(f'<td class="heat" style="--p:{r[h]:.3f}">{r[h]:.0%}</td>' for h in hs)
        body.append(f"<tr{' class=now' if near else ''}><td>{r['레벨']:,.0f}</td>{cells}</tr>")
    return ("<figure class='card'><figcaption><h3>레벨 상회 확률</h3><p class='sub'>P(그 시계 뒤 종가 &gt; 레벨) · "
            f"현재 {fc.spot:,.1f}원 · 장중 터치 확률은 이보다 높다</p></figcaption>"
            "<div class='tw'><table class='tbl'><thead><tr><th>레벨(원)</th>" + "".join(f"<th>{_e(h)}</th>" for h in hs)
            + "</tr></thead><tbody>" + "".join(body) + "</tbody></table></div>" + _how("level") + "</figure>")


def _dxy_html(fc: E.Forecast) -> str:
    o = fc.dxy
    if o is None:
        return ""
    rows = []
    for h, r in o.table.iterrows():
        lo, hi = r["krw_lo"] - r["krw_base"], r["krw_hi"] - r["krw_base"]
        rows.append(f"<tr><td>{_e(r['label'])}</td><td><b>{r['q0.25']:.1f} ~ {r['q0.75']:.1f}</b></td>"
                    f"<td>{r['q0.1']:.1f} ~ {r['q0.9']:.1f}</td>"
                    f"<td class='dn'>{lo:+,.0f}</td><td class='up'>{hi:+,.0f}</td>"
                    f"<td>{o.coverage.loc[h, '50%']:.0%} / {o.coverage.loc[h, '80%']:.0%}</td></tr>")
    return ("<figure class='card'><figcaption><h3>DXY 범위 → 원/달러 영향</h3><p class='sub'>DXY 가 80% 범위 하단·상단에 가면 원/달러가 "
            f"얼마나 움직이나 (현재 STFV 계수 {o.beta:+.2f}, 다른 드라이버 불변, 기준 대비 원) · 마지막 열 = 2010~ 표본외 50%/80% 적중</p>"
            "</figcaption><div class='tw'><table class='tbl'><thead><tr><th>시계</th><th>DXY 50%</th><th>DXY 80%</th>"
            "<th>원/달러<br><small>DXY 하단</small></th><th>원/달러<br><small>DXY 상단</small></th><th>적중</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table></div>"
            "<p class='note'>참고 패널 — 원/달러 방향 확률에는 넣지 않는다(달러 모멘텀 신호가 이미 들어 있고, 통화지수 방향 예측은 "
            "랜덤워크를 넘기 어렵다).</p>" + _how("dxy_table") + "</figure>")


def _funding_table(fu) -> str:
    rows = Fu.summary_rows(fu)
    has_note = any(r["비고"] for r in rows)
    head = ("<tr><th>지표</th><th>최근</th><th>1주 변화</th><th>1개월 변화</th><th>3년 중 위치</th><th class='l'>현재 판단</th>"
            "<th class='l'>읽는 법</th>" + ("<th class='l'>비고</th>" if has_note else "") + "</tr>")
    body = "".join(
        f"<tr><td>{_e(r['지표'])}</td><td><b>{_e(r['최근'])}</b><br><small>{_e(r['기준일'][5:])}</small></td>"
        f"<td>{_e(r['1주 변화'])}</td><td>{_e(r['1개월 변화'])}</td><td>{_e(r['최근 3년 중 위치'])}</td>"
        f"<td class='l'><b>{_e(r['현재 판단'])}</b></td><td class='l muted'>{_e(r['읽는 법'])}</td>"
        + (f"<td class='l muted'>{_e(r['비고'])}</td>" if has_note else "") + "</tr>" for r in rows)
    return "<table class='tbl'><thead>" + head + "</thead><tbody>" + body + "</tbody></table>"


def _scenario_html(fc: E.Forecast) -> str:
    t = N.scenario_table(fc)
    rows = []
    for i, r in t.iterrows():
        eff = r["드라이버 효과"]
        eff_td = ("<td class='muted'>기준</td>" if i == 0 else
                  f"<td class='{'up' if eff > 0.5 else 'dn' if eff < -0.5 else ''}'>{eff:+,.0f}</td>")
        rows.append(f"<tr><td>{_e(r['시나리오'])}</td><td class='l muted'>{_e(r['가정'])}</td>"
                    f"<td><b>{r['조건부 원/달러']:,.0f}</b></td>{eff_td}<td>{r['80% 하단']:,.0f} ~ {r['80% 상단']:,.0f}</td></tr>")
    b = fc.sf.betas.dropna().iloc[-1]
    return ("<figure class='card'><figcaption><h3>시나리오별 1개월 조건부 원/달러</h3><p class='sub'>드라이버 가정이 맞을 때의 값 = "
            "현재 STFV 계수 × 드라이버 변화 + 적정가 괴리의 반감기 감쇠 · 드라이버 효과 = 시나리오 − 기준 · 80% = 드라이버를 알아도 "
            f"남는 괴리 변동 · 현재 {fc.spot:,.1f}원</p></figcaption>"
            "<div class='tw'><table class='tbl'><thead><tr><th>시나리오</th><th class='l'>가정</th><th>원/달러</th><th>드라이버 효과</th>"
            "<th>80% 범위</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
            f"<p class='note'>현재 탄력성: DXY {b['DXY']:+.2f} · 위안 {b['CNY']:+.2f} · VIX {b['VIX']:+.2f} (롤링 2년, 로그) — "
            "KOSPI·한미 금리차는 계수 부호가 해마다 바뀌어 표준 시나리오에서 제외(대시보드에서 직접 입력).</p>" + _how("scenario") + "</figure>")


def _track_html(fc: E.Forecast) -> str:
    t = N.track_table(fc)
    if t.empty:
        return "<p class='sub'>백테스트 없음</p>"
    rec_cols = [c for c in t.columns if c.startswith("최근")]
    head = ("<tr><th>시계</th><th>방향 적중<br><small>판단일</small></th><th>판단 비중</th><th>AUC</th><th>50% 밴드<br><small>적중</small></th>"
            "<th>80% 밴드<br><small>적중</small></th>"
            "<th>95% 밴드<br><small>적중</small></th><th>80% 폭</th><th>MAE<br><small>모형 / 현재값 유지</small></th>"
            + "".join(f"<th>{_e(' '.join(c.split()[:2]))}<br><small>{_e(' '.join(c.split()[2:]))}</small></th>" for c in rec_cols)
            + "</tr>")
    rows = "".join(
        f"<tr><td>{_e(r['시계'])}</td><td><b>{r['방향 적중(판단일)']:.1%}</b></td><td>{r['판단 비중']:.0%}</td><td>{r['AUC']:.2f}</td>"
        f"<td>{r['50% 적중']:.1%}</td><td>{r['80% 적중']:.1%}</td><td>{r['95% 적중']:.1%}</td><td>{r['80% 폭(원)']:,.0f}원</td>"
        f"<td>{r['MAE(원)']:,.1f} / {r['MAE 랜덤워크']:,.1f}</td>"
        + "".join(f"<td>{r[c]:.1%}</td>" for c in rec_cols) + "</tr>" for _, r in t.iterrows())
    return ("<div class='tw'><table class='tbl'><thead>" + head + "</thead><tbody>" + rows + "</tbody></table></div>"
            "<p class='note'>2010~ 표본외: 매월 그 시점까지 실현된 자료(최근 8년)로만 보정 · 방향 적중은 판단 보류(50%) 날 제외 · "
            "밴드 적중이 50%·80%·95% 근처면 잘 보정된 것 · MAE 현재값 유지 = 랜덤워크</p>" + _how("track"))


def _recent_html(fc: E.Forecast, h: int = 20) -> str:
    t = N.recent_track(fc, h)
    if t.empty:
        return ""
    done = t[t["완료"]]
    hit = int((done["결과"] == "구간 안").sum())
    dirs = done[done["방향"].isin(["적중", "빗나감"])]
    lead = (f"완료 {len(done)}건 중 80% 구간 안 {hit}건" + (f" · 방향 {int((dirs['방향'] == '적중').sum())}/{len(dirs)} 적중" if len(dirs) else ""))
    rows = []
    for _, r in t.iterrows():
        res = r["결과"]
        cls = "" if res == "구간 안" else ("up" if "위로" in res else "dn" if "아래로" in res else "")
        prob = "보류" if pd.isna(r["상승확률"]) else f"{r['상승확률']:.0%}"
        rows.append(f"<tr><td>{r['작성일']:%Y-%m-%d}</td><td>{r['당시 종가']:,.1f}</td>"
                    f"<td>{prob}</td><td><b>{r['중앙']:,.0f}</b></td>"
                    f"<td>{r['80% 하단']:,.0f} ~ {r['80% 상단']:,.0f}</td>"
                    f"<td>{r['실제']:,.1f} <small>{r['실현일']:%m-%d}{'' if r['완료'] else ' 현재'}</small></td>"
                    f"<td class='{cls}'>{_e(res)}</td><td>{_e(r['방향'])}</td></tr>")
    return (f"<figure class='card'><figcaption><h3>최근 {E.HORIZONS[h]} 전망 성적표</h3><p class='sub'>매월 첫 영업일에 냈을 "
            f"{E.HORIZONS[h]} 전망(현재 모형, 그때까지의 자료로만 보정한 표본외 재현) vs {h}영업일 뒤 실제 · {lead}</p></figcaption>"
            "<div class='tw'><table class='tbl'><thead><tr><th>작성일</th><th>당시 종가</th><th>상승확률</th><th>중앙</th>"
            "<th>80% 범위</th><th>실제</th><th>결과</th><th>방향</th></tr></thead><tbody>" + "".join(rows)
            + "</tbody></table></div>" + _how("recent") + "</figure>")


def _bop_table(fd) -> str:
    b = fd.bop.dropna(subset=["CA"]).iloc[-12:]
    cols = [("CA", "경상"), ("GOODS", "상품"), ("SERV", "서비스"), ("PRIM", "본원소득"), ("EQA", "주식(자산)"),
            ("EQL", "주식(부채)"), ("EQ_NET", "주식 순유출"), ("GAP", "편차")]
    cols = [(k, v) for k, v in cols if k in b]
    head = "<tr><th>월</th><th class='l'>상태</th>" + "".join(f"<th>{_e(v)}</th>" for _, v in cols) + "</tr>"
    rows = "".join(f"<tr><td>{m:%Y-%m}</td><td class='l muted'>{_e(r['status'])}</td>"
                   + "".join(f"<td>{r[k] / 100:+,.1f}</td>" if np.isfinite(r[k]) else "<td>-</td>" for k, _ in cols) + "</tr>"
                   for m, r in b.iterrows())
    return ("<details class='tv'><summary>표로 보기 (최근 12개월, 억$)</summary><div class='tw'><table class='tbl'><thead>"
            + head + "</thead><tbody>" + rows + "</tbody></table></div></details>")


def _scenario_supply_html(fd) -> str:
    sc = (fd.supply_meta or {}).get("scenarios")
    if sc is None or len(sc) == 0:
        return ""
    ny = fd.supply_meta["next_year"]
    rows = []
    for i, r in sc.iterrows():
        diff = "기준" if i == 0 else f"{r['기본 대비']:+,.0f}"
        rows.append(f"<tr><td>{_e(r['시나리오'])}</td><td class='l muted'>{_e(r['가정'])}</td>"
                    f"<td><b>{r['순공급']:+,.0f}</b></td><td>{diff}</td></tr>")
    rows = "".join(rows)
    return ("<details class='tv' open><summary>" + f"{ny}F 시나리오 (억$, 한 가지 가정씩 바꿔 본 값)" + "</summary><div class='tw'><table class='tbl'>"
            "<thead><tr><th>시나리오</th><th class='l'>가정</th><th>순공급</th><th>기본 대비</th></tr></thead><tbody>"
            + rows + "</tbody></table></div></details>")


def _supply_table(fd, start: int = 2022) -> str:
    t = supply_frame(fd)
    t = t[[int(i[:4]) >= start for i in t.index]]
    cols = [c for c in t.columns if c not in ("구분", "원화가치 변화(연평균 %)")]
    head = ("<tr><th>연도</th><th class='l'>구분</th>" + "".join(f"<th>{_e(c)}</th>" for c in cols[:-2])
            + "<th>연말 원/달러</th><th>원화가치</th></tr>")
    rows = []
    for y, r in t.iterrows():
        cells = "".join(f"<td>{r[c]:+,.0f}</td>" if c != "달러 순공급(헤지 반영)" else f"<td><b>{r[c]:+,.0f}</b></td>"
                        for c in cols[:-2])
        ye = "-" if pd.isna(r["연말 원/달러"]) else f"{r['연말 원/달러']:,.1f}"
        kc = "-" if pd.isna(r["원화가치 변화(전년 말 대비 %)"]) else f"{r['원화가치 변화(전년 말 대비 %)']:+.1f}%"
        rows.append(f"<tr><td>{_e(y)}</td><td class='l'>{_e(r['구분'])}</td>{cells}<td>{ye}</td><td>{kc}</td></tr>")
    return ("<details class='tv'><summary>표로 보기 (억$, 금융계정은 헤지 반영 전 원 항목 · 합계는 헤지 반영)</summary>"
            "<div class='tw'><table class='tbl'><thead>" + head + "</thead><tbody>" + "".join(rows) + "</tbody></table></div></details>")


def _status_html(fc: E.Forecast) -> str:
    rows = list(fc.status) + (list(fc.funding.status) if fc.funding is not None else []) \
        + (list(fc.fundamentals.status) if fc.fundamentals is not None else [])
    if not rows:
        return "<p class='sub'>상태 정보 없음</p>"
    df = pd.DataFrame(rows)
    bad = df[df["상태"].astype(str).str.startswith(("⚠", "✖"))]
    lead = (f"<p class='warn'>⚠ 경고·실패 {len(bad)}건 — 아래 표 참조</p>" if len(bad) else "<p class='sub'>모든 소스 정상 갱신</p>")
    return lead + "<div class='tw'>" + df.to_html(index=False, border=0, classes="tbl txt", escape=True) + "</div>"


_CSS = """
:root{color-scheme:light;--page:#f9f9f7;--surface:#fcfcfb;--surface2:#f2f1ed;--ink:#0b0b0b;--ink2:#52514e;--muted:#898781;
--grid:#e1e0d9;--axis:#c3c2b7;--border:rgba(11,11,11,.10);--accent:#2a78d6;--up:#eb6834;--dn:#2a78d6;--warn:#9a6700;
--shadow:0 1px 2px rgba(0,0,0,.04)}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){color-scheme:dark;--page:#0d0d0d;--surface:#1a1a19;--surface2:#222220;
--ink:#f0efec;--ink2:#c3c2b7;--muted:#898781;--grid:#2c2c2a;--axis:#383835;--border:rgba(255,255,255,.10);--accent:#3987e5;
--up:#d95926;--dn:#3987e5;--warn:#fab219;--shadow:none}}
:root[data-theme="dark"]{color-scheme:dark;--page:#0d0d0d;--surface:#1a1a19;--surface2:#222220;--ink:#f0efec;--ink2:#c3c2b7;
--muted:#898781;--grid:#2c2c2a;--axis:#383835;--border:rgba(255,255,255,.10);--accent:#3987e5;--up:#d95926;--dn:#3987e5;
--warn:#fab219;--shadow:none}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:14.5px/1.6 Pretendard,'Noto Sans KR','Malgun Gothic','Apple SD Gothic Neo',
system-ui,-apple-system,'Segoe UI',sans-serif;-webkit-font-smoothing:antialiased}
.wrap{max-width:1180px;margin:0 auto;padding:28px 24px 48px}
header.top{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}
.eyebrow{font-size:.74rem;letter-spacing:.08em;color:var(--muted);font-weight:700}
h1{font-size:1.75rem;line-height:1.25;margin:2px 0 4px;font-weight:800;letter-spacing:-.01em}
.meta{color:var(--ink2);font-size:.86rem}
.tbtn{border:1px solid var(--border);background:var(--surface);color:var(--ink2);border-radius:999px;padding:6px 12px;
font:inherit;font-size:.82rem;cursor:pointer;white-space:nowrap}
.tbtn:hover{color:var(--ink)}
.verdict{margin:14px 0 14px;padding:14px 18px;border-radius:12px;background:var(--surface);border:1px solid var(--border);
border-left:4px solid var(--accent);box-shadow:var(--shadow)}
.verdict .vh{font-size:1.08rem;font-weight:700}.verdict .vc{font-size:.86rem;color:var(--ink2);margin-top:3px}
.hero{display:grid;grid-template-columns:1.25fr 1fr 1.15fr;gap:10px;margin:14px 0 6px}
.hc{background:var(--surface);border:1px solid var(--border);border-radius:14px;padding:14px 16px;box-shadow:var(--shadow);
border-top:4px solid var(--accent)}
.hc.up{border-top-color:var(--up)}.hc.dn{border-top-color:var(--dn)}.hc.flat{border-top-color:var(--muted)}
.hc .ht{font-size:.8rem;color:var(--muted);font-weight:700}.hc .ht small{font-weight:500}
.hc .hv{font-size:2.1rem;font-weight:800;letter-spacing:-.02em;line-height:1.2;margin:4px 0 2px}
.hc .hv.sm{font-size:1.15rem;line-height:1.45;padding-top:6px}.hc .hv .til{font-weight:500;color:var(--muted);margin:0 4px}
.hc .hv .u{font-size:1rem;font-weight:600;margin-left:4px;color:var(--ink2)}
.hc.up .hv{color:var(--up)}.hc.dn .hv{color:var(--dn)}
.hc .hs{font-size:.84rem;color:var(--ink2)}.hc svg.pm{display:block;width:100%;height:14px;margin-top:8px}
.ctx{color:var(--ink2);font-size:.86rem;margin:4px 2px 10px}
p.take{margin:4px 0 10px;padding:9px 14px;border-radius:10px;background:color-mix(in srgb,var(--accent) 9%,transparent);
font-weight:700;font-size:.98rem;color:var(--ink)}p.take::before{content:'▶ ';color:var(--accent)}
@media (max-width:960px){.hero{grid-template-columns:1fr}}
.toc{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 0}
.toc a{font-size:.8rem;color:var(--ink2);text-decoration:none;border:1px solid var(--border);border-radius:999px;padding:3px 11px;
background:var(--surface)}.toc a:hover{color:var(--ink);border-color:var(--axis)}
h2{scroll-margin-top:12px}
h2{font-size:1.12rem;margin:34px 0 4px;font-weight:800;letter-spacing:-.005em}
.lede{color:var(--ink2);margin:0 0 12px;font-size:.92rem}
h3{font-size:.98rem;margin:0;font-weight:700}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:6px 0}
.kpi{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:12px 14px;box-shadow:var(--shadow)}
.kpi .t{font-size:.76rem;color:var(--muted);font-weight:700}
.kpi .v{font-size:1.6rem;font-weight:800;margin:2px 0 3px;letter-spacing:-.01em}
.kpi .s{font-size:.78rem;color:var(--ink2);line-height:1.5}
.kpi svg.rb{display:block;width:100%;height:22px;margin:4px 0 6px}.kpi svg.pm{display:block;width:100%;height:14px;margin:6px 0 2px}
.cb{display:inline-flex;align-items:center;gap:6px}.cb svg{width:80px;height:10px}
h2{display:flex;align-items:center;gap:8px}h2::before{content:'';width:4px;height:1.05em;border-radius:2px;background:var(--accent)}
.chip{display:inline-flex;align-items:center;gap:6px;font-size:.78rem;font-weight:700;color:var(--ink);padding:1px 8px 1px 6px;
border-radius:999px;background:var(--surface2);margin-top:4px;white-space:nowrap}
.chip i{width:8px;height:8px;border-radius:50%;background:var(--muted);display:inline-block}
.chip.up i{background:var(--up)}.chip.dn i{background:var(--dn)}
ul.pts{margin:6px 0 4px;padding-left:20px}ul.pts li{margin:3px 0}ul.pts b{font-weight:700}
.grid{display:grid;gap:12px;margin:10px 0}.grid>.card{margin:0}.g2{grid-template-columns:1fr 1fr}.g21{grid-template-columns:2fr 1fr}
.card{margin:12px 0 0;background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:14px 14px 10px;
box-shadow:var(--shadow);min-width:0}
.card figcaption{margin:0 0 4px}.sub{color:var(--muted);font-size:.8rem;margin:2px 0 0;line-height:1.45}
.note{color:var(--muted);font-size:.78rem;margin:6px 2px 0}
.chart{width:100%}
.tw{overflow-x:auto}
table.tbl{border-collapse:collapse;width:100%;font-size:.84rem;font-variant-numeric:tabular-nums}
.tbl th{font-weight:700;color:var(--ink2);text-align:right;padding:7px 10px;border-bottom:1px solid var(--axis);white-space:nowrap;
font-size:.78rem}
.tbl td{text-align:right;padding:6px 10px;border-bottom:1px solid var(--grid);white-space:nowrap}
.tbl th:first-child,.tbl td:first-child,.tbl .l{text-align:left}
.tbl small{font-weight:500;color:var(--muted)}
.tbl.txt td,.tbl.txt th{text-align:left;white-space:normal}
.tbl td.muted{color:var(--muted);white-space:normal}
.tbl td.wrap{white-space:normal}.tbl td small{color:var(--muted);font-weight:500}
.tbl td.up{color:var(--up);font-weight:700}.tbl td.dn{color:var(--dn);font-weight:700}
.tbl tr.now td{font-weight:700}.tbl tr.now td:first-child::after{content:' ◀ 현재';color:var(--muted);font-weight:500;font-size:.72rem}
.tbl td.heat{background:color-mix(in srgb,var(--accent) calc(var(--p) * 38%),transparent)}
details{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:10px 14px;margin:8px 0}
details>summary{cursor:pointer;font-weight:700}
details.tv{background:transparent;border:0;padding:6px 2px 0;margin:0}
details.how>summary{color:var(--accent);font-size:.8rem}details.how ul.pts{font-size:.84rem;color:var(--ink2);margin-top:4px}details.tv>summary{font-weight:600;color:var(--ink2);font-size:.82rem}
.box{white-space:pre-wrap;color:var(--ink2);font-size:.86rem;line-height:1.65;margin:8px 0 2px}
.warn{color:var(--warn);font-weight:600}
footer{color:var(--muted);font-size:.76rem;margin-top:30px;line-height:1.6;border-top:1px solid var(--grid);padding-top:12px}
@media (max-width:960px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.g2,.g21{grid-template-columns:1fr}}
@media (max-width:520px){.wrap{padding:18px 16px 36px}h1{font-size:1.4rem}.kpi .v{font-size:1.3rem}}
@media print{*{-webkit-print-color-adjust:exact;print-color-adjust:exact}.tbtn,.toc{display:none}
.card,.kpi{break-inside:avoid;box-shadow:none}.wrap{max-width:none;padding:0}h2{break-after:avoid}
details{border:0;padding:0}details>summary{list-style:none}details>summary::-webkit-details-marker{display:none}}
"""

_JS = """
(function(){
var MAP=__MAP__;var KEYS=Object.keys(MAP).sort(function(a,b){return b.length-a.length});
var RE=new RegExp(KEYS.map(function(k){return k.replace(/[.*+?^${}()|[\\]\\\\]/g,'\\\\$&')}).join('|'),'gi');
var CFG={displaylogo:false,responsive:true,displayModeBar:false};
var forced=null;
function dark(){if(forced!==null)return forced;var t=document.documentElement.getAttribute('data-theme');
 if(t)return t==='dark';return !!(window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches);}
function draw(){if(!window.Plotly)return;var d=dark();
 document.querySelectorAll('script[data-fig]').forEach(function(s){var txt=s.textContent;
  if(d)txt=txt.replace(RE,function(m){return MAP[m.toLowerCase()]||m});
  var f=JSON.parse(txt),el=document.getElementById(s.getAttribute('data-fig'));
  if(el){f.layout.autosize=true;delete f.layout.width;Plotly.react(el,f.data,f.layout,CFG);}});}
var b=document.getElementById('theme');
function label(){if(b)b.textContent=dark()?'☀ 라이트':'☾ 다크';}
if(b)b.addEventListener('click',function(){var n=dark()?'light':'dark';document.documentElement.setAttribute('data-theme',n);
 try{localStorage.setItem('fxr-theme',n)}catch(e){}label();draw();});
if(window.matchMedia){var mq=matchMedia('(prefers-color-scheme: dark)');var cb=function(){label();draw();};
 if(mq.addEventListener)mq.addEventListener('change',cb);else if(mq.addListener)mq.addListener(cb);}
var shut=[];
window.addEventListener('beforeprint',function(){forced=false;shut=[];
 document.querySelectorAll('details:not([open])').forEach(function(d){shut.push(d);d.open=true;});draw();});
window.addEventListener('afterprint',function(){forced=null;shut.forEach(function(d){d.open=false;});draw();});
document.querySelectorAll('details').forEach(function(dt){dt.addEventListener('toggle',function(){
 if(dt.open&&window.Plotly)dt.querySelectorAll('.chart').forEach(function(c){Plotly.Plots.resize(c)});});});
label();draw();
})();
"""


def to_html(fc: E.Forecast, inline_js: bool = False) -> str:
    from plotly.offline import get_plotlyjs, get_plotlyjs_version
    js = (f"<script>{get_plotlyjs()}</script>" if inline_js
          else f'<script src="https://cdn.plot.ly/plotly-{get_plotlyjs_version()}.min.js"></script>')
    F = _Figs()
    fd = fc.fundamentals
    t = fc.table
    gen = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M")
    wd = "월화수목금토일"[fc.asof.weekday()]

    TK = N.takeaways(fc)
    # 전망
    skew = N.skew_note(fc)
    outlook = ("<h2 id='s-outlook'>전망</h2>" + _take(TK, "outlook") + "<p class='lede'>밴드 = 변동성(GARCH+EWMA) × 최근 8년 수익률의 실제 꼬리 모양. "
               "방향 신호가 약해 중심 이동은 작고, 밴드 폭이 핵심 정보다.</p>"
               + F.card(C.range_ladder(fc))
               + _horizon_html(fc)
               + (f"<p class='note'>{_e(skew)}</p>" if skew else "")
               + "<div class='grid g21'>" + F.card(C.fan_chart(fc)) + _level_html(fc) + "</div>")

    # 동인
    drivers = ("<h2 id='s-drivers'>무엇이 움직이나</h2>" + _take(TK, "drivers") +
               f"<p class='lede'>왼쪽 = 1개월 방향 점수의 신호별 기여({_e(N._drv_txt(fc))}). 오른쪽 = 최근 20영업일 실제 변화를 적정가 드라이버로 나눈 것.</p>"
               "<div class='grid g2'>" + F.card(C.contrib_chart(fc, 20)) + F.card(C.attribution_chart(fc, 20)) + "</div>")

    # 밸류에이션
    val = ("<h2 id='s-value'>밸류에이션</h2>" + _take(TK, "value") + "<p class='lede'>단기 적정가는 시장 드라이버(달러·위안·주가·금리차·VIX)로 본 수준, "
           "실질실효환율은 교역상대국 대비 중장기 가치다.</p>"
           + _pts(N.valuation_points(fc))
           + "<div class='grid g2'>" + F.card(C.stfv_chart(fc, height=470)) + F.card(C.reer_chart(fd, height=470)) + "</div>")

    # 달러 수급
    flow = ""
    if fd is not None and (fd.ok_supply or fd.ok_bop):
        flow = ("<h2 id='s-flow'>달러 수급</h2>" + _take(TK, "flow") + "<p class='lede'>국제수지로 본 달러 공급: 경상수지에서 내국인의 해외투자를 빼고 외국인의 "
                "국내투자를 더한다(증권투자는 환헤지 몫 제외). 연간(추정·전망 포함) → 같은 공식의 월별 → 경상 vs 주식 월간(나우캐스트 포함).</p>"
                + _pts(N.flow_points(fc))
                + "".join(f"<p class='warn'>⚠ {_e(w)}</p>" for w in (fd.supply_meta or {}).get("warnings", []))
                + (F.card(C.usd_supply_chart(fd, fc), note=_e(N.supply_assumptions(fd)),
                          extra=_scenario_supply_html(fd) + _supply_table(fd))
                   if fd.ok_supply else "")
                + (F.card(C.usd_supply_monthly_chart(fd)) if not fd.supply_m.empty else "")
                + (F.card(C.bop_flow_chart(fd), extra=_bop_table(fd)) if fd.ok_bop else "")
                + f"<p class='note'>{_e(N.fundamentals_note(fc))}</p>")

    # 시나리오·리스크
    cx = fc.ctx
    risk = ("<h2 id='s-risk'>시나리오·리스크</h2>" + _take(TK, "risk") +
            f"<p class='lede'>변동성 1개월 실현 {cx['vol20']:.1f}%(1년 평균 {cx['vol250']:.1f}%), 5일 변화 {cx['speed5']:+.1f}σ, "
            f"52주 범위 {cx['lo52']:,.0f}~{cx['hi52']:,.0f}원.</p>"
            + ("<p class='warn'>⚠ 5일 변화가 2σ를 넘는 급변동 구간 — 외환당국 미세조정(스무딩) 경계.</p>" if abs(cx["speed5"]) >= 2 else "")
            + (F.card(C.dxy_chart(fc.dxy)) + _dxy_html(fc) if fc.dxy is not None else "")
            + "<div class='grid g2'>" + _scenario_html(fc) + F.card(C.vol_chart(fc)) + "</div>")

    # 모형 성적
    track = ("<h2 id='s-track'>모형 성적</h2>" + _take(TK, "track") + "<p class='lede'>방향은 약한 기울기 정보(1개월 판단일 적중 약 60%), 밴드는 목표 적중률에 맞게 보정돼 있다.</p>"
             + _track_html(fc) + _recent_html(fc, 20) + F.card(C.bt_band_chart(fc, 20)))

    # 부록
    fu = fc.funding
    fund = ""
    if fu is not None and fu.ok:
        fund = ("<details><summary>외화자금·스왑 — 달러를 빌리기 쉬운가 (참고, 환율 예측에는 미사용)</summary>"
                + f"<p><b>{_e(Fu.status_line(fu))}</b></p><div class='tw'>"
                + _funding_table(fu) + _how("funding_table")
                + "</div>" + """<ul class='pts'>
<li><b>스왑포인트</b> = 선물환 − 현물환(원). 달러를 미리 사두는 값이 현물보다 얼마나 싼지(음수)·비싼지.</li>
<li><b>스왑레이트</b> = 스왑포인트 ÷ 현물환을 연율로 환산(%) — 외환스왑으로 달러를 빌릴 때의 실질 비용. 더 음수일수록 달러가 귀하다.</li>
<li><b>내외금리차</b> = 원화 단기금리(CD91) − 미 달러 3개월 금리.</li>
<li><b>차익거래 유인</b> = 내외금리차 − 스왑레이트. 높을수록 외국인이 달러를 스왑으로 빌려주고 원화채를 사면 이득 → 달러 부족 신호
(2008·2020-03 경색 때 급등).</li>
<li><b>CRS−IRS 베이시스</b> = 통화스왑금리 − 금리스왑금리(bp). 더 음수일수록 장기로 달러를 빌리기 어렵다.</li>
<li><b>최근 3년 중 위치</b> = 지금 값이 최근 3년 범위에서 어디쯤인지(100% = 3년 최고). <b>현재 판단</b>은 이를 달러 조달 여건(여유·보통·빠듯)으로 바꾼 것.</li>
</ul>"""
                + f"<p class='note'>출처: 서울외국환중개 장 마감 호가, CD91(한국은행 ECOS), 미 달러 3개월 = {_e(fu.usd_label)}. "
                  "환율 방향을 예측하는 힘은 검증에서 확인되지 않아(연구 2라운드) 여건 점검용으로만 본다. "
                  "'급변' 표시는 마지막 날 호가가 평소의 8배 넘게 움직인 경우 — 호가 오류일 수 있어 다음 날 확인.</p>"
                + "<div class='grid g2'>" + F.card(C.funding_rates(fu)) + F.card(C.funding_basis(fu)) + "</div></details>")
    appendix = ("<h2 id='s-appendix'>부록</h2>"
                f"<details><summary>방법론 · 한계</summary><div class='box'>{_e(METHOD)}</div></details>"
                f"<details><summary>고도화 연구 기록</summary><div class='box'>{_e(RESEARCH)}</div></details>"
                + fund
                + "<details><summary>방향 신호 전체 (6개 · 시계별 가중치)</summary><div class='tw'>"
                + N.signal_table(fc).to_html(index=False, border=0, classes="tbl") + "</div></details>"
                + f"<details><summary>데이터 상태</summary>{_status_html(fc)}</details>")

    secs = [("s-summary", "요약"), ("s-basis", "근거"), ("s-outlook", "전망"), ("s-drivers", "동인"), ("s-value", "밸류에이션")] \
        + ([("s-flow", "달러 수급")] if flow else []) + [("s-risk", "시나리오"), ("s-track", "성적"), ("s-appendix", "부록")]
    nav = "".join(f'<a href="#{i}">{_e(t)}</a>' for i, t in secs)
    src = ("한국은행 ECOS(서울 외환시장 종가·고저가, 국고채, KOSPI·외국인 순매수, 국제수지), BIS(실질·명목 실효환율), "
           "국제수지 나우캐스트(bop_nowcast: 관세청·예탁원·거래소 자료), 미 재무부 수익률곡선, Yahoo Finance(DXY·위안·엔·대만달러·S&P500·"
           "SOX·VIX·브렌트), " + ("서울외국환중개(스왑·CRS·IRS), " if fund else "") + "FRED(폴백)")
    body = f"""<main class="wrap">
<header class="top"><div><div class="eyebrow">KOREA FX FORECAST · USD/KRW</div><h1>달러/원 환율 전망</h1>
<div class="meta">기준 {fc.asof:%Y-%m-%d}({wd}) 서울 15:30 종가 <b>{fc.spot:,.1f}원</b> · 1일·1주·1개월·3개월 · 생성 {gen}</div></div>
<button id="theme" class="tbtn" type="button">☾ 다크</button></header>
<nav class="toc">{nav}</nav>
{_hero_html(fc)}
<p class="ctx">{_e(N.context_line(fc))}</p>
{_kpis(fc)}
<p class="note">범위 읽는 법 — <b>50% 범위</b>: 실제가 이 안에 들 확률 반반(2010~ 백테스트 적중 {_cov_txt(fc, '50% 적중')}) · <b>80% 범위</b>: 10번 중 8번
(적중 {_cov_txt(fc, '80% 적중')}). 중앙값과 50% 범위가 '가장 그럴듯한 구간', 80% 범위는 대비해야 할 변동 폭이다.</p>
<h2 id="s-summary">핵심 요약</h2>{_pts(N.report_summary(fc))}
<h2 id="s-basis">전망 근거</h2>{_take(TK, "basis")}<p class="lede">전망은 세 부분으로 나뉜다 — 범위 폭(변동성), 방향(신호 합계와 과거 검증), 중앙값(작은 기대변화와 분포 모양).
여기에 확률에 넣지 않은 맥락과 전망이 바뀌는 조건을 함께 적는다.</p>
{_pts(N.basis_points(fc))}
{_basis_html(fc)}
{outlook}
{drivers}
{val}
{flow}
{risk}
{track}
{appendix}
<footer>출처: {_e(src)}. 투자 판단의 참고 자료이며 수익을 보장하지 않는다. · KOREA FX FORECAST (fx_forecast)</footer>
</main>"""
    js_run = _JS.replace("__MAP__", json.dumps(C.DARK_MAP))
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>달러/원 환율 전망 {fc.asof:%Y-%m-%d}</title>
<script>try{{var t=localStorage.getItem('fxr-theme');if(t)document.documentElement.setAttribute('data-theme',t)}}catch(e){{}}</script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css">
{js}<style>{_CSS}</style></head><body>
{body}
{F.scripts()}
<script>{js_run}</script>
</body></html>"""


def save_html_report(fc: E.Forecast, path: Path | None = None, inline_js: bool = False) -> Path:
    path = Path(path or OUTPUT_DIR / f"usdkrw_forecast_report_{fc.asof:%Y%m%d}.html")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_html(fc, inline_js=inline_js), encoding="utf-8")
    return path
