"""'채권리서치 원달러 Quant 모델 (1)' public page: web/fx/teamlead.html, drawn from data/40_FX/fx_models.json (D-019).

The owner's fx_teamlead project makes its own HTML from the team lead's original page (design, fonts and the company
logo). That template is not public, so the public site and the server build get this page instead: VALKYRIE's own
look, the same model outputs, nothing else. Every number comes from the teamlead block of fx_models.json (the owner's
model computed it; this module only formats and draws). Stdlib only, no JavaScript: it works from file://, in print
and on GitHub Pages. The page is a pure function of fx_models.json, so rebuilding it without new FX data changes
nothing.

  python -m valkyrie.fx_page            # writes web/fx/teamlead.html (pipeline/snapshot.py does this on every build)
"""
from __future__ import annotations

import html
import json
import math
import zlib
from pathlib import Path

from .paths import FX, WEB

SRC = FX / "fx_models.json"
OUT = WEB / "fx" / "teamlead.html"
TITLE = "채권리서치 원달러 Quant 모델 (1)"

C = {"bg": "#06080C", "pn": "#0B0F16", "pn2": "#0E141D", "bd": "#19212C", "bd2": "#26313F", "fg": "#EDF1F7",
     "mut": "#8A94A6", "dim": "#6A7587", "grid": "#1A222D", "cy": "#3FD9E6", "am": "#EFA83A", "vi": "#8C7BF7",
     "rd": "#EF5A61", "gr": "#31C08C"}
TONE = {"up": C["am"], "down": C["cy"]}


def esc(v) -> str:
    return html.escape("" if v is None else str(v))


def num(v, d=1, sign=False) -> str:
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "—"
    s = f"{v:+,.{d}f}" if sign else f"{v:,.{d}f}"
    return s.replace("-", "−")


def _ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    span = (hi - lo) or abs(hi) or 1.0
    raw = span / max(n - 1, 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = min((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), default=10 * mag)
    first = math.floor(lo / step) * step
    out, v = [], first
    while v <= hi + step * 0.001:
        if v >= lo - step * 0.001:
            out.append(round(v, 10))
        v += step
    return out


def chart(dates: list[str], series: list[dict], *, h: int = 260, fmt=lambda v: num(v, 0), zero: bool = False,
          bands: list[tuple] | None = None, area: dict | None = None, label: str = "") -> str:
    """Inline SVG line chart. series: [{name, color, values, width}]; area: {values, pos, neg} (filled around 0);
    bands: [(value, text)] dashed reference lines. x = trading-day index, ticks every January and July."""
    W, L, R, T, B = 1000, 58, 66, 14, 26
    pw, ph = W - L - R, h - T - B
    vals = [v for s in series for v in s["values"] if v is not None]
    if area:
        vals += [v for v in area["values"] if v is not None]
    for b in bands or []:
        vals.append(b[0])
    if zero:
        vals.append(0.0)
    if not vals or len(dates) < 2:
        return '<div class="empty">자료 없음</div>'
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.06 or 1.0
    lo, hi = lo - pad, hi + pad
    n = len(dates)
    X = lambda i: L + pw * i / (n - 1)
    Y = lambda v: T + ph * (1 - (v - lo) / (hi - lo))
    out = [f'<svg viewBox="0 0 {W} {h}" role="img" aria-label="{esc(label)}">']
    for t in _ticks(lo, hi):
        y = Y(t)
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{C["grid"]}" stroke-width="1"/>'
                   f'<text x="{L - 8}" y="{y + 4:.1f}" text-anchor="end" class="ax">{esc(fmt(t))}</text>')
    for i, d in enumerate(dates):
        if i and d[5:7] in ("01", "07") and dates[i - 1][5:7] != d[5:7]:
            x = X(i)
            out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{T}" y2="{T + ph}" stroke="{C["grid"]}" stroke-width="1"/>'
                       f'<text x="{x:.1f}" y="{h - 8}" text-anchor="middle" class="ax">{d[:4]}.{d[5:7]}</text>')
    if zero and lo < 0 < hi:
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{C["bd2"]}" stroke-width="1.2"/>')
    notes = []                                          # band labels go on top of the lines
    for v, text in bands or []:
        if lo < v < hi:
            y = Y(v)
            out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{C["dim"]}" stroke-width="1" '
                       f'stroke-dasharray="4 4" opacity=".7"/>')
            notes.append(f'<text x="{L + 6}" y="{y - 5:.1f}" class="ax" stroke="{C["pn"]}" stroke-width="4" '
                         f'paint-order="stroke">{esc(text)}</text>')
    if area:
        y0 = Y(0) if lo < 0 < hi else (Y(lo) if lo >= 0 else Y(hi))
        pts = [(X(i), Y(v)) for i, v in enumerate(area["values"]) if v is not None]
        if pts:
            poly = f"M{pts[0][0]:.1f},{y0:.1f} " + " ".join(f"L{x:.1f},{y:.1f}" for x, y in pts) + f" L{pts[-1][0]:.1f},{y0:.1f} Z"
            cid = zlib.crc32(label.encode()) % 10 ** 6
            out.append(f'<clipPath id="ab{cid}"><rect x="{L}" y="{T}" width="{pw}" height="{max(y0 - T, 0):.1f}"/></clipPath>'
                       f'<clipPath id="be{cid}"><rect x="{L}" y="{y0:.1f}" width="{pw}" height="{max(T + ph - y0, 0):.1f}"/></clipPath>'
                       f'<path d="{poly}" fill="{area["pos"]}" opacity=".55" clip-path="url(#ab{cid})"/>'
                       f'<path d="{poly}" fill="{area["neg"]}" opacity=".45" clip-path="url(#be{cid})"/>')
    tags = []
    for s in series:
        pts = [(X(i), Y(v)) for i, v in enumerate(s["values"]) if v is not None]
        if not pts:
            continue
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        out.append(f'<path d="{d}" fill="none" stroke="{s["color"]}" stroke-width="{s.get("width", 1.6)}" '
                   f'stroke-linejoin="round" vector-effect="non-scaling-stroke"/>')
        x, y = pts[-1]
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{s["color"]}"/>')
        tags.append([y, x, s["color"], fmt(s["values"][-1])])
    tags.sort()
    for i in range(1, len(tags)):                       # last-value labels never sit on top of each other
        tags[i][0] = max(tags[i][0], tags[i - 1][0] + 15)
    for y, x, color, text in tags:
        out.append(f'<text x="{x + 7:.1f}" y="{y + 4:.1f}" class="lv" fill="{color}">{esc(text)}</text>')
    out += notes
    out.append("</svg>")
    return "".join(out)


def legend(items: list[tuple]) -> str:
    return '<div class="lg">' + "".join(
        f'<span><i style="background:{c}"></i>{esc(t)}</span>' for c, t in items) + "</div>"


def _kpi(label, value, sub="", tone=None) -> str:
    st = f' style="color:{tone}"' if tone else ""
    return f'<div class="kpi"><div class="kl">{esc(label)}</div><div class="kv num"{st}>{value}</div><div class="ks">{sub}</div></div>'


def _short(m) -> str:
    """'▼ 원화강세 (약함)' -> '▼ 강세'."""
    return (m.get("final") or "—").split(" (")[0].replace("원화", "").strip() if m else "—"


def _strength(m) -> str:
    f = (m or {}).get("final") or ""
    return f.split("(")[1].rstrip(")") if "(" in f else "—"


def _mom_card(key, m, label) -> str:
    if not m:
        return ""
    tone = TONE.get(m.get("tone"), C["mut"])
    thr = m.get("thr") or [None, None]
    news = {1: "▲ 약세 쪽", -1: "▼ 강세 쪽", 0: "중립"}.get(m.get("news"), "—")
    return (f'<div class="mom"><div class="mh"><b>{esc(label)}</b><span class="ml">{esc(key)}</span></div>'
            f'<div class="mf" style="color:{tone}">{esc(m.get("final"))}</div>'
            f'<table class="kv2"><tr><th>정량 점수</th><td class="num">{num(m.get("score"), 2, True)}</td>'
            f'<th>정량 등급</th><td>{esc(m.get("grade_text"))}</td></tr>'
            f'<tr><th>세기 백분위</th><td class="num">{num(m.get("pct"), 0)}%</td><th>뉴스 기울기</th><td>{esc(news)}</td></tr>'
            f'<tr><th>방향 적중률</th><td class="num">{num(m.get("hit"), 1)}%</td><th>상승 적중률</th><td class="num">{num(m.get("hit_up"), 1)}%</td></tr>'
            f'<tr><th>강 · 약 기준</th><td class="num" colspan="3">|점수| ≥ {num(thr[0], 2)} 강 · ≥ {num(thr[1], 2)} 약</td></tr></table></div>')


def render(doc: dict) -> str:
    t = doc.get("teamlead") or {}
    if not t or not (t.get("history") or {}).get("rows"):
        body = '<div class="empty">fx_teamlead 결과가 아직 없습니다 — python pipeline/collect_fx.py</div>'
        return _page(body, "—")
    cols = t["history"]["cols"]
    rows = t["history"]["rows"]
    ix = {c: i for i, c in enumerate(cols)}
    col = lambda c: [r[ix[c]] for r in rows]
    dates = col("date")
    mom = t.get("momentum") or {}
    w1, m1 = mom.get("1w") or {}, mom.get("1m") or {}
    gap_tone = C["am"] if (t.get("gap") or 0) > 0 else C["cy"]
    val = t.get("validation") or {}
    conv = val.get("conv_oos") or {}
    rr = val.get("rmse_ratio") or {}
    cw = val.get("cw_t") or {}
    status = t.get("status", "ok")
    note = t.get("status_note") or ""
    stale = t.get("stale_sources") or {}
    news = t.get("news") or {}

    kpis = "".join([
        _kpi("원/달러 종가", num(t.get("spot"), 1), f"서울 15:30 · {esc(t.get('asof'))}"),
        _kpi("적정환율", num(t.get("fair"), 1), f"추정 {esc(t.get('est_date'))} · 매주 재추정", C["cy"]),
        _kpi("괴리", num(t.get("gap"), 1, True) + "원", f"{num(t.get('gap_pct'), 2, True)}% · 종가 − 적정", gap_tone),
        _kpi("반감기 · 가중 R²", f"{esc(t.get('half'))} · {num(t.get('r2'), 2)}", "지수 가중 최소제곱"),
        _kpi("표본외 괴리 RMSE", num(val.get("oos_rmse"), 1) + "원", "2010~ 확장창 · 원"),
        _kpi("1주 · 1개월 신호", f'<span style="color:{TONE.get(w1.get("tone"), C["mut"])}">{esc(_short(w1))}</span>'
             f' · <span style="color:{TONE.get(m1.get("tone"), C["mut"])}">{esc(_short(m1))}</span>',
             f"세기 {esc(_strength(w1))} · {esc(_strength(m1))}"),
    ])

    level = chart(dates, [{"name": "원/달러", "color": C["fg"], "values": col("spot")},
                          {"name": "적정환율", "color": C["cy"], "values": col("fair"), "width": 2}],
                  h=300, label="원/달러와 적정환율")
    gap = chart(dates, [], h=170, zero=True, fmt=lambda v: "0" if abs(v) < 1e-9 else num(v, 0, True),
                area={"values": col("gap"), "pos": C["am"], "neg": C["cy"]}, label="괴리")
    thr_w = w1.get("thr") or [None, None]
    bands = [(v, f"{tag}{num(abs(v), 2)}") for v, tag in ((thr_w[0], "강 "), (-(thr_w[0] or 0), "강 −"))
             if v is not None and thr_w[0] is not None]
    momc = chart(dates, [{"name": "1주", "color": C["vi"], "values": col("mom_1w"), "width": 1.2},
                         {"name": "1개월", "color": C["am"], "values": col("mom_1m"), "width": 1.6}],
                 h=210, zero=True, fmt=lambda v: "0" if abs(v) < 1e-9 else num(v, 1, True), bands=bands, label="모멘텀 점수")

    sc = t.get("scorecard") or {}
    sig = {1: ("▲", C["am"], "원화 약세 쪽"), -1: ("▼", C["cy"], "원화 강세 쪽"), 0: ("–", C["dim"], "중립")}
    sc_rows = "".join(
        f'<tr><td>{esc(it.get("name"))}</td><td class="num r">{esc(it.get("value"))}</td><td class="num r">{esc(it.get("change"))}</td>'
        f'<td class="c" style="color:{sig.get(it.get("signal"), sig[0])[1]}" title="{sig.get(it.get("signal"), sig[0])[2]}">'
        f'{sig.get(it.get("signal"), sig[0])[0]}</td></tr>' for it in sc.get("items", []))
    total = sc.get("total")
    total_txt = f'합계 {num(total, 0, True) if total is not None else "—"} · {esc(sc.get("label") or "")}'

    drv = t.get("drivers") or []
    mx = max([d.get("share") or 0 for d in drv] or [1]) or 1
    drv_rows = "".join(
        f'<div class="bar"><span class="bn">{esc(d.get("label"))}</span><span class="bt"><i style="width:{100 * (d.get("share") or 0) / mx:.0f}%;'
        f'background:{C["am"] if d.get("sign", 1) > 0 else C["cy"]}"></i></span>'
        f'<span class="bv num">{num(100 * (d.get("share") or 0), 1)}%</span><span class="bs">{"오르면 환율 ↑" if d.get("sign", 1) > 0 else "오르면 환율 ↓"}</span></div>'
        for d in drv)

    hz = [("5", "1주"), ("20", "1개월"), ("60", "3개월")]
    vt = "".join(f'<tr><td>{lab}</td><td class="num r">{num(rr.get(k), 3)}</td><td class="num r">{num(cw.get(k), 2)}</td></tr>' for k, lab in hz)
    cv = " · ".join(f"{k}일 {num(v, 1)}%" for k, v in conv.items()) or "—"

    flags = []
    if status != "ok":
        flags.append(f'<div class="flag">상태 {esc(status)} · {esc(note)}</div>')
    if stale:
        flags.append('<div class="flag">오래된 자료로 계산: ' + esc(", ".join(f"{k} ({v})" for k, v in stale.items())) + "</div>")
    if news.get("stale") or news.get("missing"):
        flags.append('<div class="flag">뉴스 입력이 ' + ("없어" if news.get("missing") else "오래돼") + " 뉴스 기울기를 0으로 둠</div>")

    body = f"""
<section class="kpis">{kpis}</section>
{''.join(flags)}
<section class="card">
  <div class="ch"><h2>적정환율 모니터</h2><span class="ml">2023-06 ~ {esc(t.get('asof'))} · 일별</span></div>
  {legend([(C['fg'], '원/달러 15:30 종가'), (C['cy'], '적정환율 (그 주까지 자료로 추정)')])}
  <div class="svg">{level}</div>
  {legend([(C['am'], '+ 종가가 적정보다 높음 (원화 저평가 쪽)'), (C['cy'], '− 종가가 적정보다 낮음 (원화 고평가 쪽)')])}
  <div class="svg">{gap}</div>
</section>
<section class="grid2">
  <div class="card">
    <div class="ch"><h2>적정환율을 움직인 변수</h2><span class="ml">최근 추정 · 기여 비중 상위 4</span></div>
    {drv_rows or '<div class="empty">—</div>'}
    <div class="note">비중 = 최근 추정 베타 × 변수 변동의 크기 (합계 100%). 색은 변수가 오를 때 적정환율이 움직이는 방향.</div>
  </div>
  <div class="card">
    <div class="ch"><h2>모형 검증</h2><span class="ml">표본외</span></div>
    <table class="tb"><tr><th>시계</th><th class="r">RMSE 비 (랜덤워크 = 1)</th><th class="r">Clark-West t</th></tr>{vt}</table>
    <div class="note">되돌림 (괴리를 실제가 메운 몫): {esc(cv)}<br>RMSE 비가 1보다 작고 t가 2 안팎이면 랜덤워크보다 낫다는 뜻.</div>
  </div>
</section>
<section class="card">
  <div class="ch"><h2>방향 시그널</h2><span class="ml">정량 모멘텀 + 뉴스 기울기 · 기준 {esc(t.get('asof'))}</span></div>
  <div class="grid2">{_mom_card('1W', w1, '1주')}{_mom_card('1M', m1, '1개월')}</div>
  {legend([(C['vi'], '1주 점수 (6개 지표 5일 변화)'), (C['am'], '1개월 점수 (환율 20일 변화)')])}
  <div class="svg">{momc}</div>
  <div class="note">점수 + 쪽 = 원화 약세 신호, − 쪽 = 원화 강세 신호. 점선 = 1주 '강' 기준선. 부호는 2022년까지 표본에서 정했다.
  뉴스 입력 {esc(news.get('date') or '—')}{' (자동 분류)' if news.get('auto') else ''}.</div>
</section>
<section class="card">
  <div class="ch"><h2>주간 점수판</h2><span class="ml">{total_txt}</span></div>
  <table class="tb"><tr><th>지표</th><th class="r">값</th><th class="r">주간 변화</th><th class="c">신호</th></tr>{sc_rows}</table>
  <div class="note">신호: 주간 변화가 최근 1년 주간 변동 표준편차의 0.5배를 넘으면 그 방향 (▲ 원화 약세 쪽 · ▼ 원화 강세 쪽).</div>
</section>"""
    return _page(body, t.get("asof"), t)


def _page(body: str, asof, t: dict | None = None) -> str:
    t = t or {}
    basis = (t.get("history") or {}).get("basis", "")
    ran = t.get("ran_at") or "—"
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE} · VALKYRIE</title>
<meta name="description" content="v11 적정환율 · 방향 시그널 · 주간 점수판 (공개 자료 기반)">
<style>
:root{{color-scheme:dark}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:{C['bg']};color:{C['fg']};font-family:Pretendard,"Malgun Gothic",-apple-system,"Segoe UI",sans-serif;font-size:15px;line-height:1.55;-webkit-font-smoothing:antialiased}}
.wrap{{max-width:1180px;margin:0 auto;padding:22px 20px 40px}}
.num{{font-variant-numeric:tabular-nums}}
header{{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;flex-wrap:wrap;border-bottom:1px solid {C['bd']};padding-bottom:14px;margin-bottom:16px}}
.brand{{font-size:12px;letter-spacing:.3em;font-weight:800;color:{C['mut']}}} .brand b{{color:{C['cy']}}}
h1{{font-size:24px;font-weight:800;letter-spacing:-.01em;margin-top:4px}}
.sub{{color:{C['mut']};font-size:14px;margin-top:2px}}
.links{{display:flex;gap:8px;flex-wrap:wrap}}
.links a{{color:{C['fg']};text-decoration:none;font-size:13px;border:1px solid {C['bd2']};padding:6px 11px;border-radius:3px;background:{C['pn']}}}
.links a:hover{{border-color:{C['cy']};color:{C['cy']}}}
.ml{{font-size:12px;letter-spacing:.08em;color:{C['dim']};font-weight:700}}
.kpis{{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;margin-bottom:12px}}
.kpi{{background:{C['pn']};border:1px solid {C['bd']};border-radius:4px;padding:11px 12px}}
.kl{{font-size:12px;color:{C['mut']};font-weight:700;letter-spacing:.02em}}
.kv{{font-size:22px;font-weight:800;margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.ks{{font-size:12px;color:{C['dim']};margin-top:2px}}
.card{{background:{C['pn']};border:1px solid {C['bd']};border-radius:4px;padding:14px 16px;margin-bottom:12px}}
.ch{{display:flex;align-items:baseline;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px}}
h2{{font-size:16px;font-weight:800}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:12px}} .grid2>.card{{margin-bottom:0}} section.grid2{{margin-bottom:12px}}
.svg svg{{width:100%;height:auto;display:block}}
.ax{{fill:{C['dim']};font-size:12px}} .lv{{font-size:12.5px;font-weight:700}}
.lg{{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:{C['mut']};margin:6px 0 2px}}
.lg i{{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}}
.tb{{width:100%;border-collapse:collapse;font-size:14px}}
.tb th{{text-align:left;color:{C['mut']};font-weight:700;font-size:12.5px;border-bottom:1px solid {C['bd2']};padding:6px 6px}}
.tb td{{border-bottom:1px solid {C['bd']};padding:7px 6px}}
.r{{text-align:right}} .c{{text-align:center}}
.mom{{background:{C['pn2']};border:1px solid {C['bd']};border-radius:4px;padding:12px 14px}}
.mh{{display:flex;justify-content:space-between;align-items:baseline}} .mh b{{font-size:15px}}
.mf{{font-size:20px;font-weight:800;margin:4px 0 8px}}
.kv2{{width:100%;border-collapse:collapse;font-size:13.5px}}
.kv2 th{{color:{C['mut']};font-weight:600;text-align:left;padding:3px 6px 3px 0;white-space:nowrap}}
.kv2 td{{padding:3px 10px 3px 0}}
.bar{{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr) 54px 92px;gap:10px;align-items:center;font-size:14px;padding:6px 0;border-bottom:1px solid {C['bd']}}}
.bt{{height:8px;background:{C['pn2']};border-radius:4px;overflow:hidden}} .bt i{{display:block;height:100%;border-radius:4px}}
.bv{{text-align:right;font-weight:700}} .bs{{font-size:12px;color:{C['dim']}}}
.note{{font-size:13px;color:{C['mut']};margin-top:8px}}
.flag{{border:1px solid #4A3A1E;background:#1A1408;color:{C['am']};border-radius:4px;padding:8px 12px;font-size:13.5px;margin-bottom:12px}}
.empty{{color:{C['dim']};padding:20px 0}}
footer{{color:{C['dim']};font-size:12.5px;line-height:1.7;border-top:1px solid {C['bd']};padding-top:12px;margin-top:6px}}
@media (max-width:980px){{.kpis{{grid-template-columns:repeat(3,minmax(0,1fr))}}}}
@media (max-width:720px){{.grid2{{grid-template-columns:1fr}} .kpis{{grid-template-columns:repeat(2,minmax(0,1fr))}} .kv{{font-size:19px;white-space:normal}} .bar{{grid-template-columns:minmax(0,1fr) 70px 50px}} .bs{{display:none}} h1{{font-size:20px}}}}
@media print{{body{{background:#fff;color:#111}} .card,.kpi,.mom{{background:#fff;border-color:#ccc}} .links{{display:none}}}}
</style></head>
<body><div class="wrap">
<header>
  <div><div class="brand">VALKYRIE · <b>FX</b> · MACRO 정희강</div>
  <h1>{TITLE}</h1>
  <div class="sub">v11 적정환율 · 방향 시그널 · 주간 점수판 — 기준일 {esc(asof)} · 모형 실행 {esc(ran)}</div></div>
  <nav class="links"><a href="../">VALKYRIE로 →</a><a href="report.html">원달러 Quant 모델 (2) 리포트 →</a></nav>
</header>
{body}
<footer>
  숫자는 담당 모델(fx_teamlead)이 공개 자료로 계산했고 이 화면은 그 결과를 그대로 옮겨 그린다 (VALKYRIE는 읽기만 함 · D-018).
  {esc(basis)}.<br>
  자료: 한국은행 ECOS, FRED, Yahoo Finance, 한국예탁결제원 SEIBro, 관세청 수출입무역통계, 금융투자협회 FreeSIS. 참고용 정보이며 투자 권유가 아니다.
</footer>
</div></body></html>
"""


def write(src: Path = SRC, out: Path = OUT) -> Path | None:
    if not src.exists():
        return None
    doc = json.loads(src.read_text(encoding="utf-8"))
    out.parent.mkdir(parents=True, exist_ok=True)
    page = render(doc)
    if not out.exists() or out.read_text(encoding="utf-8") != page:
        out.write_text(page, encoding="utf-8", newline="\n")
    return out


if __name__ == "__main__":
    p = write()
    print(f"wrote {p}" if p else f"no {SRC} — nothing written")
