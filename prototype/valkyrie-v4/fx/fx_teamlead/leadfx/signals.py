"""점수판(주간 6줄) · 모멘텀 시그널(1주 · 1개월) · 뉴스 입력.

점수판 규칙 (원본 엔진 코드가 없어 다시 정했다 — 대시보드 각주에 그대로 적는다):
  · 금리차 · 달러인덱스: 1주(5영업일) 변화가 최근 1년 같은 변화 표준편차의 0.5배를 넘으면 그 방향
  · 외국인 채권 · 개인 미국주식 · 외국인 주식: 이번 주(7일) 순매수의 전주 대비 변동이 최근 52주 같은 변동 표준편차의
    0.5배를 넘으면 그 방향 (표의 '변동' 칸이 곧 신호 근거)
  · 관세청 순수출: 직전 발표 대비 12개월 합 증가분의 부호 (늘면 원화 강세)
모멘텀 (원본 '대쉬보드_모멘텀' 설명대로):
  · 1주 = 6개 지표의 최근 5일 변화 ÷ 최근 1년 같은 변화의 표준편차(z) × 표본 안(~2022) z 와 미래 5일 환율 변화의 상관 부호, 6개 평균
  · 1개월 = 환율 자기 20일 변화의 같은 z × 표본 안 부호
  · 강/약 기준 = 표본 안 |점수| 의 80 · 50 백분위,  종합 = 정량 등급(−2~+2) + 뉴스 기울기(−1~+1)
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import data as D
from .model import IS_END
from .settings import INPUT_DIR

Z_SIG = 0.5
NEWS_FILE = INPUT_DIR / "news.json"
NEWS_OLD = INPUT_DIR / "뉴스.json"          # 예전 이름도 읽는다
NEWS_STALE_DAYS = 10


# ── 점수판 ──────────────────────────────────────────────────────────────────
def _wsum(daily: pd.Series, t: pd.Timestamp, k: int = 0) -> float:
    hi = t - pd.Timedelta(days=7 * k)
    lo = hi - pd.Timedelta(days=7)
    d = daily[(daily.index > lo) & (daily.index <= hi)]
    return float(d.sum()) if len(d) else np.nan


def _flow_item(daily: pd.Series, t: pd.Timestamp, usd_weak_sign: int) -> tuple[float, float, int]:
    """이번 주 순매수, 전주 대비 변동, 신호(+1 약세 · −1 강세 · 0). usd_weak_sign=+1 → 많이 사면 원화 약세."""
    if daily is None or not len(daily):
        return np.nan, np.nan, 0
    lv = np.array([_wsum(daily, t, k) for k in range(0, 54)])
    now, prev = lv[0], lv[1]
    chg = lv[:-1] - lv[1:]                       # 주간 순매수의 전주 대비 변동 (0 = 이번 주)
    hist = chg[1:][~np.isnan(chg[1:])]
    sig = 0
    if len(hist) >= 20 and hist.std() > 0 and chg[0] == chg[0]:
        z = chg[0] / hist.std()
        sig = usd_weak_sign * (1 if z >= Z_SIG else -1 if z <= -Z_SIG else 0)
    return now, now - prev, sig


def _level_item(x: pd.Series, usd_weak_sign: int) -> tuple[float, float, int]:
    d5 = x.diff(5)
    sd = d5.iloc[-252:].std()
    chg = float(d5.iloc[-1])
    sig = 0
    if sd > 0:
        z = chg / sd
        sig = usd_weak_sign * (1 if z >= Z_SIG else -1 if z <= -Z_SIG else 0)
    return float(x.iloc[-1]), chg, sig


def sig_cell(v: int) -> tuple[str, str]:
    return {1: ("up", "▲ 약세"), -1: ("down", "▼ 강세")}.get(v, ("flat", "◆ 중립"))


def total_label(tot: int) -> tuple[str, str]:
    if tot >= 2:
        return "up", "▲ 약세 우위"
    if tot <= -2:
        return "down", "▼ 강세 우위"
    return "flat", "◆ 중립/혼조"


def scorecard(p: D.Panel) -> dict:
    df, wk, t = p.df, p.weekly, p.df.index[-1]
    items = []
    v, c, s = _level_item(df["x1"], -1)
    items.append(("한·미 2Y 금리차 (주간, bp)", f"{v:+.2f}%p", f"{c * 100:+.1f}bp", s))
    v, c, s = _level_item(df["x2"], +1)
    pct = c / (v - c) * 100 if v - c else 0.0
    items.append(("달러인덱스 (주간, 상승률 %)", f"{v:.2f}", f"{pct:+.2f}%", s))
    v, c, s = _flow_item(wk.get("fbond"), t, -1)
    items.append(("외국인 채권 순매수 (주간, 조원)", f"{v:+.2f}" if v == v else "–", f"{c:+.2f}" if c == c else "–", s))
    v, c, s = _flow_item(wk.get("us"), t, +1)
    items.append(("개인 미국주식 순매수 (주간, 백만달러)", f"{v:+,.1f}" if v == v else "–", f"{c:+,.1f}" if c == c else "–", s))
    v, c, s = _flow_item(wk.get("fnb"), t, -1)
    items.append(("외국인 국내주식 순매수 (주간, 조원)", f"{v:+.2f}" if v == v else "–", f"{c:+.2f}" if c == c else "–", s))
    ev = p.nx_events[p.nx_events["date"] <= t].iloc[-1]
    per = {"d10": "1~10일", "d20": "1~20일", "full": "월간"}[ev["window"]]
    s = -1 if ev["delta"] >= 1 else (1 if ev["delta"] <= -1 else 0)
    items.append((f"관세청 순수출 ({ev['month']:%Y-%m} {per}, 억달러)", f"{ev['value']:,.1f}", f"{ev['delta']:+,.1f}", s))
    tot = sum(i[3] for i in items)
    fin = sum(i[3] for i in items[:5])
    return {"items": items, "total": tot, "fin": fin, "label": total_label(tot)}


# ── 모멘텀 ──────────────────────────────────────────────────────────────────
@dataclass
class Horizon:
    h: int
    A: pd.Series            # 6개 지표 점수
    C: pd.Series            # 환율 자기 모멘텀 점수
    contrib: pd.Series      # 마지막 날 A 의 지표별 기여
    signs: pd.Series
    sign_c: int
    hit: dict               # {"A": %, "C": %, "up": %}
    thr: dict               # {"A": (강, 약), "C": (강, 약)}
    pct: dict               # 세기 백분위: 전 기간 |점수| 가운데 지금보다 약했던 날 비율


def _sgn(c: float) -> int:
    return -1 if c == c and c < 0 else 1


def _z(x: pd.Series, h: int) -> pd.Series:
    d = x.diff(h)
    sd = d.rolling(252, min_periods=120).std()
    return (d / sd.replace(0, np.nan)).clip(-4, 4).fillna(0.0)


def horizon(df: pd.DataFrame, h: int) -> Horizon:
    s = df["s"]
    fut = s.shift(-h) - s
    ins = df.index <= IS_END
    Z = pd.DataFrame({c: _z(df[c], h) for c in D.MOM_COLS})
    signs = pd.Series({c: float(_sgn(Z[c][ins].corr(fut[ins]))) for c in D.MOM_COLS})     # z 와 미래 변화의 표본 안 상관 부호
    A = (Z * signs).mean(axis=1)
    zs = _z(s, h)
    sign_c = _sgn(zs[ins].corr(fut[ins]))
    C = zs * sign_c
    oos = (df.index > IS_END) & fut.notna().to_numpy() & (fut != 0).to_numpy()
    hit = {k: float(np.mean(np.sign(v[oos]) == np.sign(fut[oos])) * 100) for k, v in (("A", A), ("C", C))}
    hit["up"] = float(np.mean(fut[oos] > 0) * 100)
    thr = {k: (float(v[ins].abs().quantile(0.8)), float(v[ins].abs().quantile(0.5))) for k, v in (("A", A), ("C", C))}
    pct = {k: float((v.abs() < abs(v.iloc[-1])).mean() * 100) for k, v in (("A", A), ("C", C))}   # 세기 백분위 (|점수|, 전 기간)
    contrib = (Z.iloc[-1] * signs) / len(D.MOM_COLS)
    return Horizon(h, A, C, contrib, signs, sign_c, hit, thr, pct)


def grade(v: float, thr: tuple[float, float]) -> int:
    strong, weak = thr
    a = abs(v)
    g = 2 if a >= strong else 1 if a >= weak else 0
    return int(np.sign(v)) * g


def grade_text(g: int) -> str:
    return {2: "▲ 약세", 1: "▲ 약세 쪽", 0: "◆ 중립", -1: "▼ 강세 쪽", -2: "▼ 강세"}[max(-2, min(2, g))]


def news_text(n: int) -> str:
    return {1: "▲ 약세 쪽", 0: "◆ 중립", -1: "▼ 강세 쪽"}[max(-1, min(1, n))]


def combined(total: int) -> tuple[str, str]:
    a = abs(total)
    if a == 0:
        return "flat", "◆ 중립"
    word = "▲ 원화약세" if total > 0 else "▼ 원화강세"
    cls = "up" if total > 0 else "down"
    return cls, word + (" (약함)" if a == 1 else " (강함)" if a >= 3 else "")


# ── 뉴스 (수기/LLM 입력 파일) ───────────────────────────────────────────────
def load_news(asof: pd.Timestamp) -> dict:
    """inputs/news.json — {"date", "w", "m", "range", "items":[{"dir":"up|down","text","url"}]}.
    없거나 asof 보다 NEWS_STALE_DAYS 넘게 오래되면 기울기 0 으로 두고 stale 표시."""
    out = {"date": None, "w": 0, "m": 0, "range": "", "items": [], "stale": True, "missing": True}
    f = NEWS_FILE if NEWS_FILE.exists() else NEWS_OLD
    if not f.exists():
        return out
    try:
        js = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return out
    d = pd.Timestamp(js.get("date")) if js.get("date") else None
    out.update({"date": d, "range": js.get("range", ""), "items": js.get("items", []), "missing": False,
                "source": js.get("source", "manual"), "auto": bool(js.get("auto"))})
    out["stale"] = d is None or (asof - d).days > NEWS_STALE_DAYS
    if not out["stale"]:
        out["w"] = int(max(-1, min(1, int(js.get("w", 0)))))
        out["m"] = int(max(-1, min(1, int(js.get("m", 0)))))
    return out
