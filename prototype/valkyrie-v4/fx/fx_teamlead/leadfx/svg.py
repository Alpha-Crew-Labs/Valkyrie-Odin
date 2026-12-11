"""팀장님 v11 대시보드와 같은 인라인 SVG 조각 (좌표 규칙 · 클래스 · 색을 원본에서 그대로 따왔다)."""
from __future__ import annotations

import math
from html import escape

import numpy as np
import pandas as pd

OR, BLUE, INK, BROWN = "#F37321", "#3E6FB8", "#2B2B2B", "#8A4A1C"
DONUT = ["#F37321", "#C85A12", "#F89B6C", "#FBB584", "#8A4A1C", "#FDD9BF", "#9A9A9A", "#5C3A21", "#E8A06A",
         "#B0B0B0", "#D9773A"]


def esc(s) -> str:
    return escape(str(s), quote=True)


def _nice_step(span: float, target: int = 4) -> float:
    raw = span / max(target, 1)
    p = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * p:
            return m * p
    return 10 * p


def _ticks(lo: float, hi: float, target: int = 4, min_n: int = 2) -> list[float]:
    step = _nice_step(hi - lo, target)
    for _ in range(3):
        t0 = math.ceil(lo / step) * step
        out, v = [], t0
        while v <= hi + 1e-9:
            out.append(round(v, 10))
            v += step
        if len(out) >= min_n:
            return out
        step /= 2                                   # 눈금이 모자라면 간격을 반으로 (100 → 50)
    return out


class Frame:
    """x: 54 ~ w−18, y: top ~ h−28 (원본 배치)."""

    def __init__(self, w: int, h: int, dates: pd.DatetimeIndex, lo: float, hi: float, top: float = 8.0, bottom_pad: float = 28.0):
        self.w, self.h = w, h
        self.x0, self.x1 = 54.0, w - 18.0
        self.top, self.bot = top, h - bottom_pad
        self.dates = dates
        pad = (hi - lo) * 0.06 or 1.0
        self.lo, self.hi = lo - pad, hi + pad
        self.n = len(dates)

    def x(self, i: int) -> float:
        return self.x0 + (self.x1 - self.x0) * (i / max(self.n - 1, 1))

    def y(self, v: float) -> float:
        return self.bot - (v - self.lo) / (self.hi - self.lo) * (self.bot - self.top)

    def grid(self, fmt, target: int = 4) -> str:
        out = []
        for v in _ticks(self.lo, self.hi, target, min_n=min(target, 3)):
            y = self.y(v)
            out.append(f'<line x1="54" x2="{self.x1:g}" y1="{y:.1f}" y2="{y:.1f}" class="gr"/>'
                       f'<text x="48" y="{y + 4:.1f}" class="ax" text-anchor="end">{fmt(v)}</text>')
        return "".join(out)

    def xlabels(self, kind: str = "quarter") -> str:
        d = self.dates
        out = []
        if kind == "quarter":
            per = d.to_period("M")
            first = ~per.duplicated()
            for i in np.flatnonzero(first):
                if i == 0 or d[i].month not in (1, 4, 7, 10):
                    continue
                out.append(f'<text x="{self.x(i):.1f}" y="{self.h - 8}" class="ax" text-anchor="middle">{d[i]:%y.%m}</text>')
        else:
            yrs = d.year
            for i in range(1, len(d)):
                if yrs[i] != yrs[i - 1] and yrs[i] % 4 == 0:
                    out.append(f'<text x="{self.x(i):.1f}" y="{self.h - 8}" class="ax" text-anchor="middle">{yrs[i]}</text>')
        return "".join(out)

    def pts(self, vals) -> str:
        return " ".join(f"{self.x(i):.1f},{self.y(v):.1f}" for i, v in enumerate(vals) if v == v)


def fmt_won(v: float) -> str:
    return f"{v:,.0f}"


def fmt_signed0(v: float) -> str:
    return f"{v:+,.0f}" if abs(v) >= 1e-9 else "+0"


def fmt_signed1(v: float) -> str:
    return f"{v:+.1f}" if abs(v) >= 1e-9 else "+0.0"


def lines(w: int, h: int, dates, series: list[dict], fmt=fmt_won, target: int = 3) -> str:
    """series: [{vals, color, width, dash}] — 원본 '적정환율과 실제환율' 형식."""
    allv = np.concatenate([np.asarray(s["vals"], float) for s in series])
    allv = allv[~np.isnan(allv)]
    F = Frame(w, h, pd.DatetimeIndex(dates), float(allv.min()), float(allv.max()))
    out = [f'<svg viewBox="0 0 {w} {h}" class="ch">', F.grid(fmt, target), F.xlabels("quarter")]
    for s in series:
        dash = f' stroke-dasharray="{s["dash"]}"' if s.get("dash") else ""
        out.append(f'<polyline points="{F.pts(s["vals"])}" fill="none" stroke="{s["color"]}" stroke-width="{s.get("width", 2)}"{dash}/>')
        last = [(i, v) for i, v in enumerate(s["vals"]) if v == v][-1]
        out.append(f'<circle cx="{F.x(last[0]):.1f}" cy="{F.y(last[1]):.1f}" r="4" fill="{s["color"]}"/>')
    out.append("</svg>")
    return "".join(out)


def area(w: int, h: int, dates, vals, band: float, fmt=fmt_signed0, xkind: str = "quarter", width: float = 1.2,
         target: int = 4) -> str:
    """0 위 주황 · 아래 파랑 면 + 갈색 선, 점선 ±band (원본 '괴리 추이' · '정량 점수' 형식)."""
    v = np.asarray(vals, float)
    lo, hi = min(float(np.nanmin(v)), -band, 0.0), max(float(np.nanmax(v)), band, 0.0)
    F = Frame(w, h, pd.DatetimeIndex(dates), lo, hi)
    z = F.y(0)
    n = len(v)
    pos = f"{F.x(0):.1f},{z:.1f} " + " ".join(f"{F.x(i):.1f},{F.y(max(x, 0)):.1f}" for i, x in enumerate(v)) + f" {F.x(n - 1):.1f},{z:.1f}"
    neg = f"{F.x(0):.1f},{z:.1f} " + " ".join(f"{F.x(i):.1f},{F.y(min(x, 0)):.1f}" for i, x in enumerate(v)) + f" {F.x(n - 1):.1f},{z:.1f}"
    out = [f'<svg viewBox="0 0 {w} {h}" class="ch">', F.grid(fmt, target), F.xlabels(xkind),
           f'<line x1="54" x2="{F.x1:g}" y1="{z:.1f}" y2="{z:.1f}" class="zr"/>',
           f'<line x1="54" x2="{F.x1:g}" y1="{F.y(band):.1f}" y2="{F.y(band):.1f}" class="bd"/>',
           f'<line x1="54" x2="{F.x1:g}" y1="{F.y(-band):.1f}" y2="{F.y(-band):.1f}" class="bd"/>',
           f'<polygon points="{pos}" fill="{OR}" opacity=".35"/>', f'<polygon points="{neg}" fill="{BLUE}" opacity=".35"/>',
           f'<polyline points="{F.pts(v)}" fill="none" stroke="{BROWN}" stroke-width="{width}"/>',
           f'<circle cx="{F.x(n - 1):.1f}" cy="{F.y(v[-1]):.1f}" r="4" fill="{BROWN}"/>', "</svg>"]
    return "".join(out)


def spark(vals) -> str:
    v = np.asarray(vals, float)
    v = v[~np.isnan(v)]
    lo, hi = float(v.min()), float(v.max())
    rng = (hi - lo) or 1.0
    pts = " ".join(f"{2 + 146 * i / max(len(v) - 1, 1):.1f},{32 - 30 * (x - lo) / rng:.1f}" for i, x in enumerate(v))
    return (f'<svg viewBox="0 0 150 34" class="sp"><polyline points="{pts}" fill="none" stroke="#fff" '
            f'stroke-width="1.8"/></svg>')


def _badge_w(txt: str) -> float:
    return 44.0 if len(txt) >= 5 else 36.8


def hbars(rows: list[tuple[str, float, str]], w: int = 380, step: int = 27, bar_h: int = 15, zero: float = 252.0,
          maxw: float = 78.0) -> str:
    """기여 막대 (원본 '1주간 적정환율 변화의 기여' · '팩터별 기여'). rows: (이름, 값, 표시 문자열)."""
    h = 8 + step * len(rows)                        # 원본: 12줄 × 27 → 332, 6줄 × 30 → 188
    m = max((abs(v) for _, v, _ in rows), default=1.0) or 1.0
    sc = maxw / m
    out = [f'<svg viewBox="0 0 {w} {h}" class="ch">', f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="2" y2="{h - 4}" class="zr"/>']
    for i, (name, v, txt) in enumerate(rows):
        top = 11 + step * i
        bw = max(abs(v) * sc, 1.5)
        col = OR if v >= 0 else BLUE
        bx = zero if v >= 0 else zero - bw
        tw = _badge_w(txt)
        if bar_h == 15:
            ly, by, ty = top + 10.5, top - 0.5, top + 12.5
        else:
            ly, by, ty = top + 12, top + 1, top + 14
        tx = (zero + bw + 4) if v >= 0 else (zero - bw - 4 - tw)
        out.append(f'<text x="118" y="{ly:.1f}" class="hl" text-anchor="end">{esc(name)}</text>'
                   f'<rect x="{bx:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{bar_h}" rx="2" fill="{col}"/>'
                   f'<rect x="{tx:.1f}" y="{by:.1f}" width="{tw:.1f}" height="18" rx="3" fill="{col}"/>'
                   f'<text x="{tx + 4:.1f}" y="{ty:.1f}" class="vb">{esc(txt)}</text>')
    out.append("</svg>")
    return "".join(out)


def ref_bars(rows: list[tuple[str, float, str]], w: int, h: int, x0: float, lab_x: float, ref: float, ref_px: float,
             ref_label: str, step: int = 34) -> str:
    """기준선이 있는 가로 막대 (원본 '표본 외 검증' · '방향 적중률'). ref 값이 ref_px 픽셀 길이."""
    sc = ref_px / ref
    line_end = 11 + step * len(rows) - 12 + 11
    out = [f'<svg viewBox="0 0 {w} {h}" class="ch">',
           f'<line x1="{x0 + ref_px:.1f}" x2="{x0 + ref_px:.1f}" y1="0" y2="{line_end}" stroke="#2B2B2B" stroke-width="1.5" stroke-dasharray="5 3"/>',
           f'<text x="{x0 + ref_px:.1f}" y="{h - 3}" class="ax" text-anchor="middle">{esc(ref_label)}</text>']
    for i, (name, v, txt) in enumerate(rows):
        top = 11 + step * i
        bw = max(v * sc, 1.5)
        out.append(f'<text x="{lab_x:g}" y="{top + 14:.1f}" class="hl" text-anchor="end">{esc(name)}</text>'
                   f'<rect x="{x0:.1f}" y="{top:.1f}" width="{bw:.1f}" height="22" rx="2" fill="{OR}"/>'
                   f'<rect x="{x0 + bw + 4:.1f}" y="{top + 3:.1f}" width="36.8" height="18" rx="3" fill="{OR}"/>'
                   f'<text x="{x0 + bw + 8:.1f}" y="{top + 16:.1f}" class="vb">{esc(txt)}</text>')
    out.append("</svg>")
    return "".join(out)


def donut(parts: list[tuple[float, str]], center: str, sub: str) -> str:
    """parts: (비중, 색). 12시 방향에서 시계 방향 (원본 R 99 · r 65)."""
    tot = sum(p for p, _ in parts) or 1.0
    cx = cy = 105.0
    R, r = 99.0, 65.0
    out = ['<svg viewBox="0 0 210 210" class="dn">']
    a0 = -math.pi / 2
    for p, col in parts:
        frac = p / tot
        if frac <= 0:
            continue
        a1 = a0 + 2 * math.pi * min(frac, 0.99999)
        large = 1 if frac > 0.5 else 0
        xo0, yo0 = cx + R * math.cos(a0), cy + R * math.sin(a0)
        xo1, yo1 = cx + R * math.cos(a1), cy + R * math.sin(a1)
        xi1, yi1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
        xi0, yi0 = cx + r * math.cos(a0), cy + r * math.sin(a0)
        out.append(f'<path d="M{xo0:.2f} {yo0:.2f} A{R:.2f} {R:.2f} 0 {large} 1 {xo1:.2f} {yo1:.2f} L{xi1:.2f} {yi1:.2f} '
                   f'A{r:.2f} {r:.2f} 0 {large} 0 {xi0:.2f} {yi0:.2f} Z" fill="{col}" stroke="#fff" stroke-width="1.5"/>')
        a0 = a1
    out.append(f'<text x="105.0" y="109.0" class="dc" text-anchor="middle">{esc(center)}</text>'
               f'<text x="105.0" y="129.0" class="ds" text-anchor="middle">{esc(sub)}</text></svg>')
    return "".join(out)


def legend(items: list[tuple[str, str]]) -> str:
    return '<div class="lg">' + "".join(f'<span><i style="background:{c}"></i>{esc(t)}</span>' for t, c in items) + "</div>"
