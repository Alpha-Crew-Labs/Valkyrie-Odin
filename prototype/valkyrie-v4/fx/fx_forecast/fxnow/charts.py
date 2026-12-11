"""달러/원 예측 차트 (Plotly) — 한 번 그리고 라이트·다크 두 테마로 쓴다.

색 규약 (dataviz 기준 팔레트, 라이트 단계로 그린 뒤 다크는 DARK_MAP 으로 1:1 치환):
  * 원/달러(실제) = 파랑(슬롯 1). 모형값(적정가·10년 평균)은 중립 회색 — '실제 vs 모형' 강조형.
  * 방향(극성) = 주황 ↑(원/달러 상승·원화 약세 쪽) / 파랑 ↓(원화 강세 쪽) — 모든 차트에서 같은 뜻.
  * 국제수지 구성 = 파랑 경상수지 · 청록 외국인 국내주식 · 주황 내국인 해외주식(−). 시계 구분 = 슬롯 1·2·3.
  * 이중축 없음(단위가 다르면 위아래 서브플롯), 선 2px, 마커 8px + 2px 표면 링, 실선 헤어라인 격자.
테마: themed(fig, 'dark') 가 색 토큰을 한 번에 치환(연쇄 치환 없음). HTML 리포트는 같은 표(DARK_MAP)를 JS 로 쓴다.
"""
from __future__ import annotations

import functools
import json
import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from plotly.subplots import make_subplots

from . import catalog as K
from . import engine as E
from . import features as Fe
from .settings import get_logger

log = get_logger(__name__)
FONT = "Pretendard, 'Noto Sans KR', 'Malgun Gothic', 'Apple SD Gothic Neo', system-ui, sans-serif"

# ── 토큰 (라이트) → 다크 ──────────────────────────────────────────────────────────
INK, INK2, MUTED = "#0b0b0b", "#52514e", "#898781"
GRID, AXIS, SURF = "#e1e0d9", "#c3c2b7", "#fcfcfb"
SLOT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
SLOT_DARK = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"]
BLUE, ORANGE, AQUA = SLOT[0], SLOT[1], SLOT[2]
KRW, UP, DN = BLUE, ORANGE, BLUE
HCOL = {5: SLOT[0], 20: SLOT[1], 60: SLOT[2]}


def _trip(h: str) -> str:
    h = h.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},"


DARK_MAP: dict[str, str] = {INK: "#f0efec", INK2: "#c3c2b7", GRID: "#2c2c2a", AXIS: "#383835", SURF: "#1a1a19"}
DARK_MAP.update({a: b for a, b in zip(SLOT, SLOT_DARK) if a != b})
DARK_MAP.update({_trip(a): _trip(b) for a, b in list(DARK_MAP.items())})
_DARK_RE = re.compile("|".join(re.escape(k) for k in sorted(DARK_MAP, key=len, reverse=True)), re.IGNORECASE)


def rgba(hex_color: str, a: float) -> str:
    return f"{_trip(hex_color)}{a:g})"


def themed(fig: go.Figure, theme: str = "light") -> go.Figure:
    """라이트 토큰으로 그린 그림 → 다크 토큰 (한 번에 치환; 원본은 그대로)."""
    if theme != "dark":
        return fig
    s = _DARK_RE.sub(lambda m: DARK_MAP[m.group(0).lower()], fig.to_json())
    return pio.from_json(s, skip_invalid=True)


def style_fig(fig, height=420, hovermode="x unified", **layout):
    layout.setdefault("margin", dict(l=8, r=12, t=74, b=56))
    layout.setdefault("legend", dict(orientation="h", yanchor="top", y=-0.10, xanchor="left", x=0.0,
                                     font=dict(size=12.5, color=INK2), bgcolor="rgba(0,0,0,0)"))
    layout.setdefault("title_x", 0.0)
    fig.update_layout(template="none", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      height=height, hovermode=hovermode, colorway=SLOT,
                      font=dict(family=FONT, size=13, color=INK2),
                      hoverlabel=dict(bgcolor=SURF, bordercolor=GRID, font=dict(family=FONT, size=12, color=INK)),
                      barcornerradius=4, **layout)
    axis = dict(gridcolor=GRID, gridwidth=1, zerolinecolor=AXIS, zerolinewidth=1, linecolor=AXIS, showline=False,
                tickfont=dict(color=MUTED, size=12), title_font=dict(color=MUTED, size=12), automargin=True)
    fig.update_xaxes(**axis, showspikes=hovermode == "x unified", spikemode="across", spikesnap="cursor",
                     spikecolor=MUTED, spikethickness=1, spikedash="solid")
    fig.update_yaxes(**axis)
    if fig.layout.title and fig.layout.title.text:
        fig.layout.title.font = dict(size=16, color=INK, family=FONT)
    return fig


def _title(text, sub=None):
    t = dict(text=f"<b>{text}</b>")
    if sub:
        t["subtitle"] = dict(text=sub, font=dict(size=11.5, color=MUTED))
    return t


def empty_fig(msg="데이터 없음", height=300):
    fig = go.Figure()
    fig.add_annotation(text=msg, x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
                       font=dict(size=13, color=MUTED))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return style_fig(fig, height=height, hovermode=False, margin=dict(l=10, r=10, t=40, b=10))


def _safe(fn):
    @functools.wraps(fn)
    def wrap(*a, **k):
        try:
            return fn(*a, **k)
        except Exception as e:  # noqa: BLE001
            log.warning("차트 %s 실패: %s", fn.__name__, e)
            return empty_fig(f"데이터 없음 — {type(e).__name__}: {e}")
    return wrap


def _band(fig, x, lo, hi, color, a, name, row=None, col=None, legend=True, group=None):
    kw = dict(row=row, col=col) if row else {}
    fig.add_trace(go.Scatter(x=x, y=hi, mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip",
                             legendgroup=group), **kw)
    fig.add_trace(go.Scatter(x=x, y=lo, mode="lines", line=dict(width=0), fill="tonexty", fillcolor=rgba(color, a),
                             name=name, showlegend=legend, hoverinfo="skip", legendgroup=group), **kw)


def _dot(color, size=9):
    return dict(size=size, color=color, line=dict(color=SURF, width=2))


def table_html(df: pd.DataFrame) -> str:
    """차트의 표 보기(접근성 쌍둥이)용 — 숫자는 이미 문자열로 포맷돼 있다고 가정."""
    return df.to_html(index=False, border=0, classes="tbl", escape=True)


# ── 1. 팬차트 ─────────────────────────────────────────────────────────────────
@_safe
def fan_chart(fc: E.Forecast, hist_days: int = 180):
    s = fc.daily["USDKRW"].dropna().iloc[-hist_days:]
    x = fc.fan_dates
    f = fc.fan
    fig = go.Figure()
    _band(fig, x, f[0.025], f[0.975], KRW, 0.10, "95% 구간")
    _band(fig, x, f[0.10], f[0.90], KRW, 0.18, "80% 구간")
    _band(fig, x, f[0.25], f[0.75], KRW, 0.28, "50% 구간")
    fig.add_trace(go.Scatter(x=s.index, y=s, name="원/달러 종가(15:30)", line=dict(color=KRW, width=2),
                             hovertemplate="%{y:,.1f}원<extra>종가</extra>"))
    fig.add_trace(go.Scatter(x=x, y=f[0.5], name="중앙값 경로", line=dict(color=INK2, width=1.5, dash="dot"),
                             hovertemplate="%{y:,.1f}원<extra>중앙값</extra>"))
    for h, lab in E.HORIZONS.items():
        if h == 1:
            continue
        r = fc.table.loc[h]
        d = x[min(h, len(x) - 1)]
        fig.add_trace(go.Scatter(x=[d], y=[r["q0.5"]], mode="markers", showlegend=False,
                                 marker=_dot(INK, 8),
                                 error_y=dict(type="data", symmetric=False, array=[r["q0.9"] - r["q0.5"]],
                                              arrayminus=[r["q0.5"] - r["q0.1"]], color=INK, thickness=1.5, width=5),
                                 hovertemplate=f"{lab}: 중앙 %{{y:,.1f}} · 80% {r['q0.1']:,.0f}~{r['q0.9']:,.0f}<extra></extra>"))
        if h >= 20:                                       # 1주는 현재가와 겹쳐 라벨 생략(표·호버에 있음)
            fig.add_annotation(x=d, y=r["q0.9"], text=f"{lab} {r['q0.5']:,.0f}", showarrow=False, yshift=12,
                               font=dict(size=11, color=INK2))
    fig.add_trace(go.Scatter(x=[s.index[-1]], y=[s.iloc[-1]], mode="markers", marker=_dot(KRW, 9), showlegend=False,
                             hoverinfo="skip"))
    fig.add_annotation(x=s.index[-1], y=s.iloc[-1], text=f"<b>{s.iloc[-1]:,.1f}</b>", showarrow=False, xanchor="right",
                       xshift=-10, yshift=-14, font=dict(size=11.5, color=INK))
    style_fig(fig, height=460, title=_title("원/달러 팬차트 — 향후 3개월 분위수 밴드",
                                             f"기준 {fc.asof:%Y-%m-%d} 종가 {fc.spot:,.1f}원 · 변동성(GARCH+EWMA) × 경험분위수(비대칭 꼬리) · 점과 수염 = 시계별 중앙값·80%"))
    fig.update_yaxes(tickformat=",.0f", title_text=None)
    return fig


@_safe
def range_ladder(fc: E.Forecast):
    """시계별 범위 한눈에: 가로 막대(95% 옅게 · 80% · 50% 진하게) + 중앙값 점 + 현재가 세로선."""
    t = fc.table
    labs = [f"{t.loc[h, 'label']} 뒤" for h in t.index][::-1]
    rows = list(t.index)[::-1]
    fig = go.Figure()
    for lo, hi, a, name in ((0.025, 0.975, 0.14, "95% 범위"), (0.10, 0.90, 0.32, "80% 범위"), (0.25, 0.75, 0.75, "50% 범위")):
        fig.add_trace(go.Bar(y=labs, x=[t.loc[h, f"q{hi}"] - t.loc[h, f"q{lo}"] for h in rows],
                             base=[t.loc[h, f"q{lo}"] for h in rows], orientation="h", name=name,
                             marker=dict(color=rgba(KRW, a), line=dict(width=0)), width=0.5 if a > 0.5 else 0.62,
                             customdata=[[t.loc[h, f"q{lo}"], t.loc[h, f"q{hi}"]] for h in rows],
                             hovertemplate="%{y} " + name + ": %{customdata[0]:,.0f} ~ %{customdata[1]:,.0f}원<extra></extra>"))
    fig.add_trace(go.Scatter(y=labs, x=[t.loc[h, "q0.5"] for h in rows], mode="markers+text", name="중앙값",
                             marker=dict(symbol="line-ns", size=22, line=dict(width=3, color=INK)),
                             text=[f"중앙 {t.loc[h, 'q0.5']:,.0f}" if h >= 20 else "" for h in rows], textposition="top center",
                             textfont=dict(size=12, color=INK), hovertemplate="%{y} 중앙 %{x:,.1f}원<extra></extra>"))
    for h, lab in zip(rows, labs):
        fig.add_annotation(y=lab, x=t.loc[h, "q0.25"], text=f"{t.loc[h, 'q0.25']:,.0f}", showarrow=False, xanchor="right",
                           xshift=-4, font=dict(size=11, color=INK2))
        fig.add_annotation(y=lab, x=t.loc[h, "q0.75"], text=f"{t.loc[h, 'q0.75']:,.0f}", showarrow=False, xanchor="left",
                           xshift=4, font=dict(size=11, color=INK2))
    fig.add_vline(x=fc.spot, line=dict(color=ORANGE, width=2))
    fig.add_annotation(x=fc.spot, y=1.0, yref="paper", text=f"현재 {fc.spot:,.1f}", showarrow=False, yanchor="bottom",
                       font=dict(size=12, color=INK))
    style_fig(fig, height=330, hovermode="closest", barmode="overlay",
              title=_title("한눈에 보는 전망 범위", "진한 막대 = 50% 범위(숫자), 중간 = 80%, 옅은 = 95% · 세로 눈금 = 중앙값 · 주황 선 = 현재가"))
    fig.update_xaxes(tickformat=",.0f")
    fig.update_layout(margin=dict(l=8, r=12, t=84, b=50))
    return fig


# ── 2. 적정가 (STFV) ──────────────────────────────────────────────────────────
@_safe
def stfv_chart(fc: E.Forecast, years: int = 3, height: int = 500):
    sf = fc.sf
    start = fc.asof - pd.DateOffset(years=years)
    fv = sf.fv.loc[start:]
    act = fc.daily["USDKRW"].loc[start:]
    sd = sf.mis.rolling(250, min_periods=120).std().loc[start:]
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.70, 0.30], vertical_spacing=0.05)
    _band(fig, fv.index, fv * np.exp(-2 * sd), fv * np.exp(2 * sd), INK2, 0.07, "적정가 ±2σ", 1, 1)
    _band(fig, fv.index, fv * np.exp(-sd), fv * np.exp(sd), INK2, 0.12, "적정가 ±1σ", 1, 1)
    fig.add_trace(go.Scatter(x=fv.index, y=fv, name="단기 적정가(STFV)", line=dict(color=INK2, width=1.5, dash="dot"),
                             hovertemplate="%{y:,.1f}원<extra>적정가</extra>"), row=1, col=1)
    fig.add_trace(go.Scatter(x=act.index, y=act, name="원/달러 종가", line=dict(color=KRW, width=2),
                             hovertemplate="%{y:,.1f}원<extra>종가</extra>"), row=1, col=1)
    z = sf.mis_z.loc[start:]
    fig.add_trace(go.Bar(x=z.index, y=z, name="괴리 z", marker_color=np.where(z > 0, UP, DN), showlegend=False,
                         hovertemplate="괴리 %{y:+.2f}σ<extra></extra>"), row=2, col=1)
    r2 = sf.r2.dropna().iloc[-1]
    style_fig(fig, height=height, title=_title("단기 적정가(STFV) vs 실제",
                                             f"롤링 2년 OLS: log(원/달러) ~ DXY·위안·KOSPI·한미금리차·VIX · R² {r2:.2f} · 괴리 반감기 약 {sf.half_life:.0f}영업일 · 아래 = 괴리(σ, 주황 = 적정가보다 높음)"))
    fig.update_layout(bargap=0)
    fig.update_yaxes(tickformat=",.0f", row=1, col=1)
    fig.update_yaxes(title_text="괴리 σ", row=2, col=1)
    return fig


@_safe
def attribution_chart(fc: E.Forecast, days: int = 20):
    a = Fe.attribution(fc.sf, fc.asof - pd.tseries.offsets.BDay(days), fc.asof)
    lab = [K.LABEL.get(k, k) for k in a.index]
    act = float(np.log(fc.daily["USDKRW"].iloc[-1] / fc.daily["USDKRW"].iloc[-days - 1]) * 100)
    fig = go.Figure(go.Bar(y=lab, x=a.values, orientation="h", marker_color=np.where(a.values > 0, UP, DN),
                           text=[f"{v:+.2f}%" for v in a.values], textposition="outside",
                           textfont=dict(color=INK2), hovertemplate="%{y}: %{x:+.2f}%<extra></extra>"))
    fig.add_vline(x=0, line=dict(color=AXIS, width=1))
    style_fig(fig, height=340, hovermode="closest", bargap=0.45,
              title=_title(f"최근 {days}영업일 원/달러 변화 요인 분해",
                           f"실제 {act:+.2f}% = 드라이버(현재 계수 × 변화) + 괴리 변화 · 주황 = 원화 약세 기여"))
    m = float(np.nanmax(np.abs(a.values))) if len(a) else 1.0
    fig.update_traces(cliponaxis=False)
    fig.update_xaxes(ticksuffix="%", range=[-m * 1.45, m * 1.45])
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(margin=dict(l=8, r=40, t=74, b=30))
    return fig


# ── 3. 방향 신호 ──────────────────────────────────────────────────────────────
@_safe
def signal_chart(fc: E.Forecast):
    s = fc.signals.iloc[-1].reindex(list(Fe.SIGNALS))
    lab = [Fe.SIGNALS[k] for k in s.index]
    fig = go.Figure(go.Bar(y=lab, x=s.values, orientation="h", marker_color=np.where(s.values > 0, UP, DN),
                           text=[f"{v:+.2f}" for v in s.values], textposition="outside", textfont=dict(color=INK2),
                           hovertemplate="%{y}: %{x:+.2f}σ<extra></extra>"))
    fig.add_vline(x=0, line=dict(color=AXIS, width=1))
    style_fig(fig, height=340, hovermode="closest", bargap=0.45,
              title=_title("방향 신호 (z-점수)", "주황 = 원/달러 상승(원화 약세) 쪽 · 파랑 = 하락(원화 강세) 쪽 · 직전 3년 기준"))
    fig.update_traces(cliponaxis=False)
    fig.update_xaxes(range=[-3.6, 3.6])
    fig.update_yaxes(autorange="reversed")
    return fig


@_safe
def contrib_chart(fc: E.Forecast, h: int = 20):
    """시계 h 방향 점수 = Σ 가중치 × 신호 z — 신호별 기여(막대)와 합계·확률."""
    w = Fe.WEIGHTS[E.weights_for(h)]
    s = fc.signals.iloc[-1]
    c = pd.Series({k: v * float(s[k]) for k, v in w.items() if np.isfinite(s.get(k, np.nan))})
    den = sum(v for k, v in w.items() if np.isfinite(s.get(k, np.nan)))
    c = c / den if den else c
    c = c.reindex(c.abs().sort_values(ascending=False).index)
    lab = [f"{Fe.SIGNALS[k].split(' (')[0]} · {w[k]:.0%}" for k in c.index]
    r, cal = fc.table.loc[h], fc.calibs[h]
    fig = go.Figure(go.Bar(y=lab, x=c.values, orientation="h", marker_color=np.where(c.values > 0, UP, DN),
                           text=[f"{v:+.2f}" for v in c.values], textposition="outside", textfont=dict(color=INK2),
                           customdata=[float(s[k]) for k in c.index],
                           hovertemplate="%{y}<br>기여 %{x:+.2f} (신호 z %{customdata:+.2f})<extra></extra>"))
    fig.add_vline(x=0, line=dict(color=AXIS, width=1))
    word = "판단 보류(최근 8년 신호 부호 반대)" if cal.k <= 0 else f"상승확률 {r.prob_up:.0%}"
    style_fig(fig, height=330, hovermode="closest", bargap=0.62,
              title=_title(f"{E.HORIZONS[h]} 방향 점수 구성 — 합계 {r.score:+.2f} → {word}",
                           "막대 = 가중치 × 신호 z (주황 = 원화 약세 쪽) · 확률은 최근 8년 표본외 보정"))
    m = max(float(np.nanmax(np.abs(c.values))) if len(c) else 0.5, 0.3)
    fig.update_traces(cliponaxis=False)
    fig.update_xaxes(range=[-m * 1.5, m * 1.5])
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(margin=dict(l=8, r=40, t=74, b=30))
    return fig


@_safe
def score_history(fc: E.Forecast, h: int = 20, years: int = 3):
    start = fc.asof - pd.DateOffset(years=years)
    sc = fc.scores[h].loc[start:]
    px = fc.daily["USDKRW"].loc[start:]
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.55, 0.45], vertical_spacing=0.06)
    fig.add_trace(go.Scatter(x=px.index, y=px, name="원/달러", line=dict(color=KRW, width=2),
                             hovertemplate="%{y:,.1f}원<extra></extra>"), row=1, col=1)
    fig.add_trace(go.Bar(x=sc.index, y=sc, name=f"{E.HORIZONS[h]} 방향 점수", marker_color=np.where(sc > 0, UP, DN),
                         hovertemplate="점수 %{y:+.2f}<extra></extra>"), row=2, col=1)
    style_fig(fig, height=460, bargap=0, title=_title(f"{E.HORIZONS[h]} 방향 점수 이력",
                                                      "점수 (+) → 이후 원/달러 상승 쪽, (−) → 하락 쪽 (확률 변환은 최근 8년 표본외 보정)"))
    fig.update_yaxes(tickformat=",.0f", row=1, col=1)
    return fig


# ── 4. 변동성 ────────────────────────────────────────────────────────────────
@_safe
def vol_chart(fc: E.Forecast, years: int = 5):
    start = fc.asof - pd.DateOffset(years=years)
    r = np.log(fc.daily["USDKRW"]).diff() * 100
    rv = (r.rolling(20).std() * np.sqrt(250)).loc[start:]
    fv = np.sqrt(fc.hvar[20] / 20 * 250).loc[start:]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=rv.index, y=rv, name="실현 변동성(20일, 연율)", line=dict(color=MUTED, width=1.5),
                             hovertemplate="%{y:.1f}%<extra>실현</extra>"))
    fig.add_trace(go.Scatter(x=fv.index, y=fv, name="예측 변동성(향후 1개월, 연율)", line=dict(color=KRW, width=2),
                             hovertemplate="%{y:.1f}%<extra>예측</extra>"))
    style_fig(fig, height=340, title=_title("원/달러 변동성 — 실현 vs 예측",
                                             f"GARCH(1,1) 50% + EWMA(λ .94/.99) 50% · 현재 예측 {fv.iloc[-1]:.1f}% (5년 중앙 {fv.median():.1f}%)"))
    fig.update_yaxes(ticksuffix="%")
    return fig


@_safe
def candles(fc: E.Forecast, days: int = 90):
    d = fc.daily[["KRW_OPEN", "KRW_HIGH", "KRW_LOW", "USDKRW"]].dropna().iloc[-days:]
    fig = go.Figure(go.Candlestick(x=d.index, open=d.KRW_OPEN, high=d.KRW_HIGH, low=d.KRW_LOW, close=d.USDKRW,
                                   increasing=dict(line=dict(color=UP, width=1), fillcolor=UP),
                                   decreasing=dict(line=dict(color=DN, width=1), fillcolor=DN), name="원/달러"))
    t = fc.table.loc[1]
    nd = fc.fan_dates[1]
    fig.add_trace(go.Scatter(x=[nd, nd], y=[t["q0.1"], t["q0.9"]], mode="lines+markers", name="다음 거래일 80%",
                             line=dict(color=INK, width=3), marker=dict(size=8, symbol="line-ew-open", color=INK)))
    style_fig(fig, height=380, hovermode="x", title=_title(f"최근 {days}거래일 일봉 + 다음 거래일 80% 범위",
                                                           f"다음 거래일 종가 80%: {t['q0.1']:,.1f} ~ {t['q0.9']:,.1f}원 · 평균 일중 고저폭 {fc.ctx['range_ewm']:.1f}원"))
    fig.update_xaxes(rangeslider_visible=False, rangebreaks=[dict(bounds=["sat", "mon"])])
    fig.update_yaxes(tickformat=",.0f")
    return fig


# ── 5. 드라이버 소형 다중 ─────────────────────────────────────────────────────
@_safe
def drivers_grid(fc: E.Forecast, days: int = 260):
    d = fc.daily.iloc[-days:]
    keys = [("DXY", "달러인덱스"), ("CNY", "달러/위안"), ("KOSPI", "KOSPI"), ("SPREAD", "한미 금리차 %p"),
            ("VIX", "VIX"), ("FNB20", "외국인 20일 누적 순매수 억$")]
    fig = make_subplots(rows=2, cols=3, subplot_titles=[k[1] for k in keys], vertical_spacing=0.16, horizontal_spacing=0.06)
    for i, (k, lab) in enumerate(keys):
        s = d["FNB"].rolling(20, min_periods=15).sum() if k == "FNB20" else d[k]
        s = s.dropna()
        fig.add_trace(go.Scatter(x=s.index, y=s, name=lab, line=dict(color=KRW, width=1.6),
                                 showlegend=False, hovertemplate=f"{lab} %{{y:,.2f}}<extra></extra>"),
                      row=i // 3 + 1, col=i % 3 + 1)
    style_fig(fig, height=480, hovermode="x", margin=dict(l=8, r=10, t=104, b=30),
              title=_title("주요 드라이버 (최근 1년)", "global 계열은 서울 종가 시점 기준 전일 값"))
    for a in fig.layout.annotations:
        a.font = dict(size=11.5, color=INK2)
    return fig


# ── 6. 펀더멘털: REER · 국제수지 수급 ──────────────────────────────────────────
@_safe
def reer_chart(fd, years: int = 20, height: int = 400):
    if fd is None or not fd.ok_reer:
        return empty_fig("REER 데이터 없음")
    t = fd.reer.dropna(subset=["REER"])
    t = t.loc[t.index[-1] - pd.DateOffset(years=years):]
    n = fd.reer_now
    fig = go.Figure()
    w = t.dropna(subset=["mean10"])
    _band(fig, w.index, w["lo1"], w["hi1"], INK2, 0.10, "10년 평균 ±1σ")
    fig.add_trace(go.Scatter(x=w.index, y=w["mean10"], name="직전 10년 평균", line=dict(color=INK2, width=1.5, dash="dot"),
                             hovertemplate="%{y:.1f}<extra>10년 평균</extra>"))
    fig.add_trace(go.Scatter(x=t.index, y=t["REER"], name="실질실효환율(REER, 월)", line=dict(color=KRW, width=2),
                             customdata=t["gap"], hovertemplate="%{y:.1f} (괴리 %{customdata:+.1f}σ)<extra>REER</extra>"))
    x_now = n["neer_date"] if n.get("extended") else n["month"]
    fig.add_trace(go.Scatter(x=[x_now], y=[n["level"]], mode="markers", marker=_dot(KRW, 10), showlegend=False,
                             hovertemplate=f"현재 추정 %{{y:.1f}}<extra>{x_now:%m-%d}</extra>"))
    fig.add_annotation(x=x_now, y=n["level"], text=f"{n['level']:.1f}", showarrow=False, xanchor="left", xshift=8,
                       font=dict(size=11.5, color=INK))
    side = "저평가" if n["gap"] < 0 else "고평가"
    style_fig(fig, height=height, title=_title("원화 실질실효환율(REER) — 10년 평균 대비",
                                             f"BIS broad 64개국, 2020=100, ↑ = 원화 강세 · 현재 {n['level']:.1f} = 10년 평균 대비 {n['dev_pct']:+.1f}% ({n['gap']:+.1f}σ, 하위 {n['pct10']:.0%}) → 원화 실질 {side}"))
    fig.update_yaxes(tickformat=".0f")
    return fig


@_safe
def bop_flow_chart(fd, months: int = 30):
    """월별 '달러 수급' 분해: 경상수지(+) · 외국인 국내주식(EQL) · 내국인 해외주식(−EQA) → 편차 = 합계."""
    if fd is None or not fd.ok_bop:
        return empty_fig("국제수지 데이터 없음")
    b = fd.bop.dropna(subset=["CA", "EQA", "EQL"]).iloc[-months:]
    nc = (b["status"] == "나우캐스트").to_numpy()
    x = [f"{m:%y.%m}" for m in b.index]
    ca, eql, eqa = b["CA"] / 100, b["EQL"] / 100, -b["EQA"] / 100
    gap = b["GAP"] / 100
    fig = go.Figure()
    for y, name, col in ((ca, "경상수지", BLUE), (eql, "외국인 국내주식", AQUA), (eqa, "내국인 해외주식(−)", ORANGE)):
        op = np.where(nc, 0.45, 1.0)
        fig.add_trace(go.Bar(x=x, y=y, name=name, marker=dict(color=col, opacity=op, line=dict(width=0)),
                             hovertemplate="%{y:+,.0f}억$<extra>" + name + "</extra>"))
    fig.add_trace(go.Scatter(x=x, y=gap, name="편차 = 경상 − 주식 순유출", mode="lines+markers",
                             line=dict(color=INK, width=2), marker=_dot(INK, 7),
                             hovertemplate="%{y:+,.0f}억$<extra>편차</extra>"))
    if "GAP_lo" in b and nc.any():
        g = b[nc]
        xs = [f"{m:%y.%m}" for m in g.index]
        fig.add_trace(go.Scatter(x=xs, y=g["GAP"] / 100, mode="markers", showlegend=False, hoverinfo="skip",
                                 marker=dict(size=1, color=INK),
                                 error_y=dict(type="data", symmetric=False, array=(g["GAP_hi"] - g["GAP"]) / 100,
                                              arrayminus=(g["GAP"] - g["GAP_lo"]) / 100, color=INK, thickness=1.2, width=4)))
    if nc.any():
        i0 = int(np.argmax(nc))
        fig.add_vrect(x0=i0 - 0.5, x1=len(x) - 0.5, fillcolor=rgba(INK2, 0.06), line_width=0, layer="below")
        fig.add_annotation(x=(i0 + len(x) - 1) / 2, y=1.0, yref="paper", text="나우캐스트", showarrow=False,
                           yanchor="bottom", font=dict(size=11, color=INK2))
    w = fd.window(3)
    sub = (f"최근 3개월(나우캐스트 포함) 경상 {w['CA']:+,.0f} · 주식 순유출 {w['EQ_NET']:+,.0f} · 편차 {w['GAP']:+,.0f}억$ "
           f"(교역액 대비 2005년 이후 상위 {1 - w['gap_ratio_pct']:.0%}) · 흐린 막대 = 추정, 수염 = 편차 80%") if w else ""
    style_fig(fig, height=420, barmode="relative", bargap=0.30,
              title=_title("월별 달러 수급 — 경상수지 vs 주식 자금 (나우캐스트 포함)", sub))
    fig.update_yaxes(ticksuffix="억$", tickformat=",.0f")
    fig.update_xaxes(type="category", tickangle=0, nticks=12)
    return fig


def supply_year_end(fd, fc) -> dict | None:
    """진행 중인 해의 연말 원화가치 변화 전망(팬차트 연말 분위수 → 전년 말 대비 %). 연말이 팬 범위 밖이면 None."""
    if fc is None or fd is None or not fd.ok_supply:
        return None
    from . import narrative as N                              # 지연 import (순환 방지)
    ye = N.year_end(fc)
    d = fd.supply
    cy = fd.supply_meta.get("cur_year")
    if ye is None or cy is None or ye[0].year != cy or (cy - 1) not in d.index:
        return None
    prev = float(d.loc[cy - 1, "usdkrw_end"])
    fa = ye[2]
    chg = lambda lv: (prev / float(lv) - 1) * 100            # noqa: E731
    return {"date": ye[0], "days": ye[1], "mid": chg(fa[0.5]), "lo": chg(fa[0.90]), "hi": chg(fa[0.10]),
            "level_mid": float(fa[0.5]), "level_lo": float(fa[0.10]), "level_hi": float(fa[0.90])}


@_safe
def usd_supply_chart(fd, fc=None, start: int = 2022):
    """연간 달러 순공급(환헤지 반영, 억$) 구성 + 합계, 아래 = 원화가치 변화(전년 말 대비 %). 이중축 없이 위아래 두 칸.
    x 는 숫자 위치(눈금에 연도 라벨) — 진행 중인 해의 '연말 전망' 표시를 막대 옆으로 비켜 놓기 위해."""
    if fd is None or not fd.ok_supply:
        return empty_fig("국제수지 데이터 없음")
    from .fundamentals import GROUP_LABEL
    d = fd.supply.loc[start:]
    meta = fd.supply_meta
    lab = [f"{y}" + ("E" if k == "추정" else "F" if k == "전망" else "") for y, k in zip(d.index, d["kind"])]
    xs = np.arange(len(d), dtype=float)
    est = (d["kind"] != "실적").to_numpy()
    op = np.where(est, 0.5, 1.0)
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.66, 0.34], vertical_spacing=0.07)
    colors = {"g_CA": BLUE, "g_OUT": ORANGE, "g_IN": AQUA, "g_DI": SLOT[3]}
    for gk in ("g_CA", "g_DI", "g_OUT", "g_IN"):
        fig.add_trace(go.Bar(x=xs, y=d[gk], name=GROUP_LABEL[gk], width=0.56, customdata=lab,
                             marker=dict(color=colors[gk], opacity=op, line=dict(width=0)),
                             hovertemplate="%{customdata} %{y:+,.0f}억$<extra>" + GROUP_LABEL[gk] + "</extra>"), row=1, col=1)
    rng = meta.get("range")
    ny = meta.get("next_year")
    err_hi = [(rng[1] - v) if (rng and y == ny) else 0 for y, v in zip(d.index, d["total"])]
    err_lo = [(v - rng[0]) if (rng and y == ny) else 0 for y, v in zip(d.index, d["total"])]
    fig.add_trace(go.Scatter(x=xs, y=d["total"], name="달러 순공급(합계)", mode="lines+markers+text", customdata=lab,
                             line=dict(color=INK, width=2), marker=_dot(INK, 9),
                             error_y=dict(type="data", symmetric=False, array=err_hi, arrayminus=err_lo, color=INK,
                                          thickness=1.5, width=6, visible=bool(rng)),
                             text=[f"<b>{v:+,.0f}</b>" for v in d["total"]],
                             textposition=["middle left" if (rng and y == ny) else "top center" for y in d.index],
                             textfont=dict(size=11.5, color=INK), cliponaxis=False,
                             hovertemplate="%{customdata} %{y:+,.0f}억$<extra>달러 순공급</extra>"), row=1, col=1)
    if rng and ny in d.index:
        i_ny = list(d.index).index(ny)
        fig.add_annotation(x=xs[i_ny] + 0.07, y=(rng[0] + float(d.loc[ny, "total"])) / 2, xanchor="left", showarrow=False,
                           text=f"범위<br>{rng[0]:,.0f}~{rng[1]:,.0f}", font=dict(size=10.5, color=INK2), row=1, col=1)
    k = d["krw_chg"]
    fig.add_trace(go.Bar(x=xs, y=k, name="원화가치 변화(전년 말 대비)", showlegend=False, width=0.56, customdata=lab,
                         marker=dict(color=np.where(k >= 0, BLUE, ORANGE), opacity=op, line=dict(width=0)),
                         text=["" if pd.isna(v) else f"{v:+.1f}%" + (" YTD" if e else "") for v, e in zip(k, est)],
                         textposition="outside", textfont=dict(size=11, color=INK2), cliponaxis=False,
                         hovertemplate="%{customdata} %{y:+.1f}%<extra>원화가치 변화</extra>"), row=2, col=1)
    ye = supply_year_end(fd, fc)
    if ye:
        i = list(d.index).index(meta["cur_year"])
        fig.add_trace(go.Scatter(x=[xs[i] + 0.40], y=[ye["mid"]], mode="markers+text", name=f"연말 전망(모형, {ye['date']:%m-%d}) 중앙·80%",
                                 text=[f"연말 {ye['mid']:+.1f}%"], textposition="middle right", textfont=dict(size=11, color=INK2),
                                 marker=dict(size=9, color=INK, symbol="diamond", line=dict(color=SURF, width=2)),
                                 error_y=dict(type="data", symmetric=False, array=[ye["hi"] - ye["mid"]],
                                              arrayminus=[ye["mid"] - ye["lo"]], color=INK, thickness=1.5, width=5),
                                 hovertemplate=f"{meta['cur_year']}년 말 중앙 %{{y:+.1f}}% (원/달러 {ye['level_mid']:,.0f})<br>"
                                               f"80% {ye['lo']:+.1f}~{ye['hi']:+.1f}%<extra>모형 전망</extra>"), row=2, col=1)
    if est.any():
        i0 = int(np.argmax(est))
        fig.add_vrect(x0=i0 - 0.5, x1=len(xs) - 0.5, fillcolor=rgba(INK2, 0.06), line_width=0, layer="below", row="all", col=1)
        fig.add_annotation(x=(i0 + len(xs) - 1) / 2, y=1.0, yref="paper", text="추정·전망", showarrow=False, yanchor="bottom",
                           font=dict(size=11, color=INK2))
    h = meta.get("hedge", {})

    def mult(key):
        m = 1 - h.get(key, 0)
        return "" if abs(m - 1) < 1e-9 else f"×{m:.2f}".rstrip("0").rstrip(".")
    sub = (f"순공급 = 경상 − 해외직접{mult('DIA')} + 외국인직접{mult('DIL')} − 해외주식{mult('EQA')} − 해외채권{mult('DEBTA')} "
           f"+ 외국인주식{mult('EQL')} + 외국인채권{mult('DEBTL')} (환헤지 몫 제외) · 흐린 막대 = 추정·전망 · 아래 = 원화가치(파랑 = 강세)")
    style_fig(fig, height=560, hovermode="closest", barmode="relative", title=_title("연간 달러 순공급과 원화가치 변화", sub))
    fig.update_xaxes(tickvals=xs, ticktext=lab, range=[-0.6, len(xs) - 0.4], showgrid=False, zeroline=False)
    fig.update_yaxes(ticksuffix="억$", tickformat=",.0f", row=1, col=1)
    fig.update_yaxes(ticksuffix="%", tickformat="+.0f", row=2, col=1)
    lo, hi = float(np.nanmin(k.to_numpy(dtype=float))), float(np.nanmax(k.to_numpy(dtype=float)))
    if ye:
        lo, hi = min(lo, ye["lo"]), max(hi, ye["hi"])
    pad = max(2.0, 0.25 * (hi - lo))
    fig.update_yaxes(range=[min(lo, 0) - pad, max(hi, 0) + pad], row=2, col=1)
    return fig


@_safe
def usd_supply_monthly_chart(fd, months: int = 36):
    """월별 달러 순공급(연간과 같은 공식·환헤지 가정, 억$) + 3개월 평균, 아래 = 월간 원화가치 변화(전월 말 대비 %)."""
    if fd is None or fd.supply_m is None or fd.supply_m.empty:
        return empty_fig("월별 국제수지 데이터 없음")
    from .fundamentals import GROUP_LABEL
    d = fd.supply_m.iloc[-months:]
    x = [f"{m:%y.%m}" for m in d.index]
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.66, 0.34], vertical_spacing=0.07)
    colors = {"g_CA": BLUE, "g_OUT": ORANGE, "g_IN": AQUA, "g_DI": SLOT[3]}
    for gk in ("g_CA", "g_DI", "g_OUT", "g_IN"):
        fig.add_trace(go.Bar(x=x, y=d[gk], name=GROUP_LABEL[gk], marker=dict(color=colors[gk], line=dict(width=0)),
                             hovertemplate="%{y:+,.0f}억$<extra>" + GROUP_LABEL[gk] + "</extra>"), row=1, col=1)
    fig.add_trace(go.Scatter(x=x, y=d["total"], name="달러 순공급(합계)", mode="markers",
                             marker=_dot(INK, 7), hovertemplate="%{y:+,.0f}억$<extra>순공급</extra>"), row=1, col=1)
    fig.add_trace(go.Scatter(x=x, y=d["total_3m"], name="순공급 3개월 평균", mode="lines",
                             line=dict(color=INK, width=2), hovertemplate="%{y:+,.0f}억$<extra>3개월 평균</extra>"), row=1, col=1)
    last = d.iloc[-1]
    k = d["krw_chg"]
    fig.add_trace(go.Bar(x=x, y=k, name="원화가치 변화(전월 말 대비)", showlegend=False,
                         marker=dict(color=np.where(k >= 0, BLUE, ORANGE), line=dict(width=0)),
                         hovertemplate="%{y:+.1f}%<extra>원화가치</extra>"), row=2, col=1)
    tot = d["total"]
    ytd = d[d.index.year == d.index[-1].year]
    corr = float(d["total"].corr(d["krw_chg"])) if d["krw_chg"].notna().sum() >= 12 else np.nan
    sub = (f"연간 차트와 같은 공식(환헤지 반영) · 최근 {d.index[-1]:%Y-%m} {last['total']:+,.0f}억$(3개월 평균 {last['total_3m']:+,.0f}) · {d.index[-1].year}년 1~{d.index[-1].month}월 합계 "
           f"{ytd['total'].sum():+,.0f}억$ · 최근 {len(d)}개월 월간 순공급과 원화가치 상관 {corr:+.2f} · 아래 = 원화가치(파랑 = 강세)")
    style_fig(fig, height=520, barmode="relative", bargap=0.25, title=_title("월별 달러 순공급과 원화가치 변화", sub))
    fig.update_yaxes(ticksuffix="억$", tickformat=",.0f", row=1, col=1)
    fig.update_yaxes(ticksuffix="%", tickformat="+.0f", row=2, col=1)
    fig.update_xaxes(type="category", tickangle=0, nticks=12)
    return fig


@_safe
def dxy_chart(o):
    """달러인덱스 최근 1년 + 향후 3개월 50%·80% 범위 (방향 신호 없음)."""
    if o is None:
        return empty_fig("달러인덱스 데이터 없음")
    s = o.hist.iloc[-180:]
    x, f = o.fan_dates, o.fan
    fig = go.Figure()
    _band(fig, x, f[0.10], f[0.90], SLOT[6], 0.16, "80% 구간")
    _band(fig, x, f[0.25], f[0.75], SLOT[6], 0.30, "50% 구간")
    fig.add_trace(go.Scatter(x=s.index, y=s, name="달러인덱스(DXY, 전일 뉴욕 종가)", line=dict(color=SLOT[6], width=2),
                             hovertemplate="%{y:.2f}<extra>DXY</extra>"))
    fig.add_trace(go.Scatter(x=x, y=f[0.5], name="중앙값 경로", line=dict(color=INK2, width=1.5, dash="dot"),
                             hovertemplate="%{y:.2f}<extra>중앙값</extra>"))
    for h in (20, 60):
        r = o.table.loc[h]
        d = x[min(h, len(x) - 1)]
        fig.add_trace(go.Scatter(x=[d], y=[r["q0.5"]], mode="markers", showlegend=False, marker=_dot(INK, 8),
                                 error_y=dict(type="data", symmetric=False, array=[r["q0.9"] - r["q0.5"]],
                                              arrayminus=[r["q0.5"] - r["q0.1"]], color=INK, thickness=1.5, width=5),
                                 hovertemplate=f"{r['label']}: 50% {r['q0.25']:.1f}~{r['q0.75']:.1f} · 80% {r['q0.1']:.1f}~{r['q0.9']:.1f}<extra></extra>"))
        fig.add_annotation(x=d, y=r["q0.9"], text=f"{r['label']} {r['q0.25']:.1f}~{r['q0.75']:.1f}", showarrow=False, yshift=12,
                           font=dict(size=11, color=INK2))
    cv = o.coverage
    style_fig(fig, height=420, title=_title("달러인덱스(DXY) 범위 전망 — 참고",
                                             f"현재 {o.level:.2f} · 원/달러와 같은 변동성 엔진, 방향 신호 없음 · 2010~ 표본외 적중 50% "
                                             f"{cv['50%'].min():.0%}~{cv['50%'].max():.0%}, 80% {cv['80%'].min():.0%}~{cv['80%'].max():.0%}"))
    fig.update_yaxes(tickformat=".1f")
    return fig


# ── 7. 백테스트 ──────────────────────────────────────────────────────────────
@_safe
def bt_band_chart(fc: E.Forecast, h: int = 20, years: int = 3):
    if not fc.bt:
        return empty_fig("백테스트 없음")
    g = fc.bt["records"]
    g = g[(g.h == h)].dropna(subset=["fwd"]).set_index("date")
    g = g.loc[g.index[-1] - pd.DateOffset(years=years):]
    lo = g.spot * np.exp((g.mu + g["z0.1"] * g.sigma) / 100)
    hi = g.spot * np.exp((g.mu + g["z0.9"] * g.sigma) / 100)
    tgt = pd.bdate_range(g.index[0], periods=len(g) + h * 2)
    shift = lambda s: pd.Series(s.to_numpy(), index=[tgt[min(tgt.searchsorted(x) + h, len(tgt) - 1)] for x in s.index])  # noqa: E731
    lo2, hi2, real = shift(lo), shift(hi), shift(g.real)
    inside = (real >= lo2) & (real <= hi2)
    fig = go.Figure()
    _band(fig, lo2.index, lo2, hi2, KRW, 0.20, f"{E.HORIZONS[h]} 전에 낸 80% 구간")
    fig.add_trace(go.Scatter(x=real.index, y=real, name="실제", line=dict(color=INK, width=1.5),
                             hovertemplate="%{y:,.1f}원<extra>실제</extra>"))
    out = real[~inside]
    fig.add_trace(go.Scatter(x=out.index, y=out, mode="markers", name="구간 이탈",
                             marker=dict(color=ORANGE, size=6, line=dict(color=SURF, width=1)),
                             hovertemplate="%{y:,.1f}원<extra>이탈</extra>"))
    above = float((real > hi2).mean())
    below = float((real < lo2).mean())
    style_fig(fig, height=380, title=_title(f"표본외 검증 — {E.HORIZONS[h]} 전에 낸 80% 구간 vs 실제",
                                             f"최근 {years}년 적중 {inside.mean():.0%} (목표 80%) · 위로 이탈 {above:.0%} · 아래로 {below:.0%}"))
    fig.update_yaxes(tickformat=",.0f")
    return fig


@_safe
def bt_rolling_hit(fc: E.Forecast, win: int = 250):
    if not fc.bt:
        return empty_fig("백테스트 없음")
    g = fc.bt["records"].dropna(subset=["fwd"])
    fig = go.Figure()
    for h in (5, 20, 60):
        x = g[g.h == h].set_index("date")
        call = (x.prob - 0.5).abs() > 1e-6
        hit = ((x.prob > 0.5) == (x.fwd > 0)).where(call)
        rh = hit.rolling(win, min_periods=60).mean()
        fig.add_trace(go.Scatter(x=rh.index, y=rh * 100, name=f"{E.HORIZONS[h]}", line=dict(color=HCOL[h], width=2),
                                 hovertemplate="%{y:.0f}%<extra>" + E.HORIZONS[h] + "</extra>"))
    fig.add_hline(y=50, line=dict(color=AXIS, width=1))
    style_fig(fig, height=340, title=_title("방향 적중률 (판단일 기준, 최근 1년 이동)",
                                             "50% = 동전 던지기 · 판단 보류(신호 부호가 최근 8년과 반대) 날은 제외"))
    fig.update_yaxes(ticksuffix="%")
    return fig


@_safe
def calib_drift(fc: E.Forecast):
    """매월 재보정된 로지스틱 기울기 k — 커질수록 같은 점수에 더 강한 확률. 0 = 판단 보류."""
    if not fc.bt:
        return empty_fig("백테스트 없음")
    g = fc.bt["records"]
    fig = go.Figure()
    for h in (5, 20, 60):
        x = g[(g.h == h) & (g.score.abs() > 0.05)].set_index("date")
        k = (np.log(x.prob / (1 - x.prob)) / x.score).groupby(x.index.to_period("M")).median()
        k.index = k.index.to_timestamp()
        fig.add_trace(go.Scatter(x=k.index, y=k, name=E.HORIZONS[h], line=dict(color=HCOL[h], width=2, shape="hv"),
                                 hovertemplate="k %{y:.2f}<extra>" + E.HORIZONS[h] + "</extra>"))
    style_fig(fig, height=340, title=_title("확률 보정 기울기 k 추이 (매월, 최근 8년 창)",
                                             "급등 = 최근 신호가 잘 맞아 확률을 세게 줌 → 국면이 바뀌면 과신 위험. 0 = 판단 보류"))
    return fig


# ── 8. 외화자금·스왑 (참고) ──────────────────────────────────────────────────
@_safe
def funding_rates(fu, years: int = 3):
    if fu is None or not fu.ok:
        return empty_fig("외화자금 데이터 없음")
    d = fu.df.loc[fu.df.index[-1] - pd.DateOffset(years=years):]
    fig = go.Figure()
    for col, name, color, dash in (("diff3m", "내외금리차 CD91 − 미 달러 3개월", MUTED, "dot"),
                                   ("swap3m_rate", "3개월 스왑레이트", BLUE, "solid"),
                                   ("arb3m", "차익거래 유인 = 금리차 − 스왑레이트", ORANGE, "solid")):
        if col in d:
            s = d[col].dropna()
            fig.add_trace(go.Scatter(x=s.index, y=s, name=name, line=dict(color=color, width=2, dash=dash),
                                     hovertemplate="%{y:+.2f}<extra>" + name + "</extra>"))
    fig.add_hline(y=0, line=dict(color=AXIS, width=1))
    style_fig(fig, height=380, title=_title("단기 달러 조달 비용 — 3개월 스왑레이트·내외금리차·차익거래 유인 (%, %p)",
                                             f"차익거래 유인이 오를수록 달러가 귀함(2008·2020 경색 때 급등) · 스왑레이트가 더 음수일수록 달러 조달 비용 ↑ · 미 달러 3개월 = {fu.usd_short}"))
    return fig


@_safe
def funding_basis(fu, years: int = 5):
    if fu is None or not fu.ok:
        return empty_fig("외화자금 데이터 없음")
    d = fu.df.loc[fu.df.index[-1] - pd.DateOffset(years=years):]
    fig = go.Figure()
    for i, t in enumerate(("1y", "3y", "5y")):
        col = f"basis{t}"
        if col in d:
            s = d[col].dropna()
            fig.add_trace(go.Scatter(x=s.index, y=s, name=f"CRS−IRS {t.upper()}", line=dict(color=SLOT[i], width=2),
                                     hovertemplate="%{y:+.0f}bp<extra>" + t.upper() + "</extra>"))
    fig.add_hline(y=0, line=dict(color=AXIS, width=1))
    style_fig(fig, height=380, title=_title("장기 달러 조달 여건 — CRS−IRS 베이시스 (bp)",
                                             "통화스왑 − 금리스왑 금리 · 더 음수 = 장기로 달러를 빌리기 어려움 · 서울외국환중개 장 마감 호가"))
    fig.update_yaxes(ticksuffix="bp")
    return fig


def split_title(fig: go.Figure) -> tuple[str, str]:
    """그림의 (제목, 부제) 텍스트 — 리포트는 이걸 HTML 제목으로 쓰고 그림에서는 뺀다."""
    t = fig.layout.title
    title = re.sub(r"</?b>", "", (t.text or "")) if t else ""
    sub = (t.subtitle.text or "") if t and t.subtitle else ""
    return title, sub


def fig_json(fig: go.Figure) -> str:
    """리포트용 JSON (제목은 HTML 로 따로 그리므로 레이아웃에서 뺀다)."""
    f = go.Figure(fig)
    top = 34 if any(getattr(a, "yref", "") == "paper" and (a.y or 0) >= 1 for a in (f.layout.annotations or [])) else 16
    f.update_layout(title=None, margin=dict(t=top), height=max(int(f.layout.height or 400) - 50, 220))
    return f.to_json()
