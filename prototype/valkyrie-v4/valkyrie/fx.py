"""USD/KRW owner models (MACRO · 정희강): reader for data/40_FX/fx_models.json (docs/DECISIONS.md D-018).

Both models are computed by the owner's own code, never here (pipeline/collect_fx.py runs the in-repo copies under fx/
or, on the owner's PC, the live projects, read-only; D-019):
  fx_forecast  서울 15:30 종가의 1주·1개월·3개월 방향 확률과 분위수 범위 (2010~ 표본외 보정)
  fx_teamlead  v11 적정환율 (지수 가중 최소제곱, 매주 재추정) · 괴리 · 모멘텀 1주/1개월 · 주간 점수판

They sit OUTSIDE the chain: no node, no relation, no response to a what-if shock (the ontology stays 17 / 24).
Point-in-time: for chain date d only what was known on d is used — the latest block when its as-of <= d, otherwise
the history row on or before d (fx_forecast: out-of-sample records; fx_teamlead: weekly re-estimated betas).
"""
import bisect
import json
from datetime import date

from .paths import FX

PATH = FX / "fx_models.json"
STALE_DAYS = {"forecast": 7, "teamlead": 10}      # calendar days between the FX value and the chain date
HZ = {"1w": "5", "1m": "20", "3m": "60"}
LABEL = {"1w": "1주", "1m": "1개월", "3m": "3개월"}


def word(p, hold=False):
    """fx_forecast narrative.direction_word for a calibrated slope k > 0. Exactly 50% means k <= 0 (판단 보류)."""
    if p is None:
        return "—"
    if hold or abs(p - 0.5) < 1e-9:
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


def direction(p, hold=False):
    if p is None:
        return None
    if hold or abs(p - 0.5) < 1e-9:
        return "HOLD"
    return "UP" if p >= 0.54 else "DOWN" if p <= 0.46 else "NEUTRAL"


def grade_text(score, thr):
    """fx_teamlead signals.grade + grade_text (quant grade only, without the news slope)."""
    if score is None or not thr or None in thr:
        return "—"
    strong, weak = thr
    g = 2 if abs(score) >= strong else 1 if abs(score) >= weak else 0
    return {2: "▲ 약세", 1: "▲ 약세 쪽", 0: "◆ 중립", -1: "▼ 강세 쪽", -2: "▼ 강세"}[g if score >= 0 else -g]


def _lag(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _n(v, d=1):
    return "—" if v is None else f"{v:,.{d}f}"


def _pct(p):
    return "—" if p is None else f"{p * 100:.0f}%"


def _sg(v, d=1):
    return "—" if v is None else ("+" if v >= 0 else "−") + f"{abs(v):,.{d}f}"


class FXModels:
    def __init__(self, path=PATH):
        self.path = path
        self._mtime = None
        self.doc, self._idx = {}, {}
        self.reload()

    def reload(self):
        """Cheap mtime check: the collector (or a git pull) may replace the file while the server runs."""
        try:
            mt = self.path.stat().st_mtime
        except OSError:
            self.doc, self._idx, self._mtime = {}, {}, None
            return
        if mt == self._mtime:
            return
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self._idx = {k: [r[0] for r in (((doc.get(k) or {}).get("history") or {}).get("rows") or [])] for k in ("forecast", "teamlead")}
        self.doc, self._mtime = doc, mt

    def _row(self, k, d):
        dates = self._idx.get(k) or []
        i = bisect.bisect_right(dates, d) - 1
        if i < 0:
            return None
        h = self.doc[k]["history"]
        return dict(zip(h["cols"], h["rows"][i]))

    def _meta(self, k, b, v, d):
        lag = _lag(v["date"], d)
        v.update({"model": b.get("model"), "app": b.get("app"), "status": b.get("status"), "status_note": b.get("status_note"),
                  "ran_at": b.get("ran_at"), "lag_days": lag, "stale": lag > STALE_DAYS[k]})
        return v

    def forecast(self, d):
        b = self.doc.get("forecast")
        if not b:
            return None
        if b.get("asof") and b["asof"] <= d:
            hz = b.get("horizons") or {}
            v = {"date": b["asof"], "src": "latest", "spot": b.get("spot"), "chg": b.get("chg"),
                 "h": {k: dict(hz[h], label=LABEL[k]) for k, h in HZ.items() if hz.get(h)},
                 "drivers": b.get("drivers") or [], "signals": b.get("signals") or [], "stfv": b.get("stfv"), "ctx": b.get("ctx")}
        else:
            r = self._row("forecast", d)
            if not r:
                return None
            hp = {"1w": r["p1w"], "1m": r["p1m"], "3m": r["p3m"]}
            v = {"date": r["date"], "src": "history", "spot": r["spot"], "basis": b["history"].get("basis"),
                 "h": {k: {"label": LABEL[k], "prob_up": p, "word": word(p), "hold": direction(p) == "HOLD"} for k, p in hp.items() if p is not None}}
            if "1m" in v["h"]:
                v["h"]["1m"].update({"lo50": r["lo50_1m"], "hi50": r["hi50_1m"], "lo80": r["lo80_1m"], "hi80": r["hi80_1m"], "median": r["med_1m"]})
        v["validation"] = b.get("validation")
        return self._meta("forecast", b, v, d)

    def teamlead(self, d):
        b = self.doc.get("teamlead")
        if not b:
            return None
        mom = b.get("momentum") or {}
        if b.get("asof") and b["asof"] <= d:
            v = {"date": b["asof"], "src": "latest", **{k: b.get(k) for k in ("spot", "fair", "gap", "gap_pct", "half", "r2", "est_date",
                                                                              "drivers", "scorecard", "news")}, "momentum": mom}
        else:
            r = self._row("teamlead", d)
            if not r:
                return None
            v = {"date": r["date"], "src": "history", "spot": r["spot"], "fair": r["fair"], "gap": r["gap"],
                 "gap_pct": round(100 * r["gap"] / r["fair"], 2) if r["fair"] and r["gap"] is not None else None,
                 "basis": b["history"].get("basis"),
                 "momentum": {k: {"score": r[c], "grade_text": grade_text(r[c], (mom.get(k) or {}).get("thr"))}
                              for k, c in (("1w", "mom_1w"), ("1m", "mom_1m"))}}
        v["validation"] = b.get("validation")
        return self._meta("teamlead", b, v, d)

    def view(self, d):
        self.reload()
        return {"forecast": self.forecast(d), "teamlead": self.teamlead(d), "updated_at": self.doc.get("updated_at")}


# ------------------------------------------------------------------ wording shared by tools / plan / briefing / AI
def m1(v):
    return (((v or {}).get("forecast") or {}).get("h") or {}).get("1m")


def verdict(v):
    m, t = m1(v), (v or {}).get("teamlead")
    if m:
        return m["word"]
    if t and t.get("gap") is not None:
        return f"v11 적정 대비 {_sg(t['gap'], 0)}원"
    return "대기"


def dir_of(v):
    m = m1(v)
    return direction(m["prob_up"], m.get("hold")) if m else None


def headline(v):
    f, t = v.get("forecast"), v.get("teamlead")
    base = f or t
    if not base:
        return "FX 결과 없음"
    parts = [f"원/달러 {_n(base['spot'])} ({base['date'][5:]})"]
    m = m1(v)
    if m:
        parts.append(f"1개월 상승확률 {_pct(m['prob_up'])}" + (f" · 50% 범위 {_n(m['lo50'], 0)}~{_n(m['hi50'], 0)}" if m.get("lo50") is not None else ""))
    if t and t.get("fair") is not None:
        parts.append(f"v11 적정 {_n(t['fair'])} ({_sg(t['gap'])}원" + (f" · {t['date'][5:]}" if f and t["date"] != f["date"] else "") + ")")
    if (f and f.get("stale")) or (t and t.get("stale")):
        parts.append("오래된 값")
    return " · ".join(parts)


def anchor(v):
    """Compact FX input for the engine (macro reason line) and the AI context. Not a signal, never moved by a shock."""
    f, t = v.get("forecast") or {}, v.get("teamlead") or {}
    m = m1(v) or {}
    tm = t.get("momentum") or {}
    hz = f.get("h") or {}
    return {"date": f.get("date") or t.get("date"), "spot": f.get("spot") or t.get("spot"), "dir": dir_of(v), "word": m.get("word"),
            "prob_up": {k: (hz.get(k) or {}).get("prob_up") for k in ("1w", "1m", "3m")},
            "band50_1m": [m.get("lo50"), m.get("hi50")] if m.get("lo50") is not None else None,
            "band80_1m": [m.get("lo80"), m.get("hi80")] if m.get("lo80") is not None else None,
            "median_1m": m.get("median"), "forecast_date": f.get("date"), "forecast_src": f.get("src"),
            "fair_v11": t.get("fair"), "gap_v11": t.get("gap"), "gap_v11_pct": t.get("gap_pct"), "v11_date": t.get("date"), "v11_src": t.get("src"),
            "momentum_v11": {k: (tm.get(k) or {}).get("final") or (tm.get(k) or {}).get("grade_text") for k in ("1w", "1m")},
            "scorecard_v11": (t.get("scorecard") or {}).get("label"),
            "stale": bool(f.get("stale") or t.get("stale"))}


def reason_line(a, shocked=False):
    if not a or a.get("spot") is None:
        return None
    s = f"원/달러 {_n(a['spot'])}원"
    if a.get("word"):
        s += f" · 1개월 {a['word']} · 상승확률 {_pct(a['prob_up'].get('1m'))}"
    if a.get("fair_v11") is not None:
        s += f" · v11 적정 {_n(a['fair_v11'])}원 ({_sg(a['gap_v11'])}원)"
    return s + (" · FX 모델은 충격 미반영" if shocked else "") + (" · 오래된 값" if a.get("stale") else "")


def plan_lines(v):
    """Macro desk lines (src 'FX 정희강'). Facts from the two models only — no new trading rule is invented here."""
    out = []
    f, t = v.get("forecast"), v.get("teamlead")
    m = m1(v)
    if m:
        hz = f.get("h") or {}
        txt = f"원/달러 1개월 {m['word']} · 상승확률 {_pct(m['prob_up'])}"
        if m.get("lo50") is not None:
            txt += f" · 50% 범위 {_n(m['lo50'], 0)}~{_n(m['hi50'], 0)}원"
        why = " · ".join(x for x in (
            f"1주 {_pct((hz.get('1w') or {}).get('prob_up'))} · 3개월 {_pct((hz.get('3m') or {}).get('prob_up'))}",
            "주된 동인 " + ", ".join(f"{d['label']} {'↑' if (d.get('contrib') or 0) > 0 else '↓'}" for d in (f.get("drivers") or [])[:2]) if f.get("drivers") else "",
            f"표본외 1개월 적중 {_pct(((f.get('validation') or {}).get('20') or {}).get('hit'))}(판단일)",
            f"{f['date']} {'기록' if f.get('src') == 'history' else '종가'}" + (" · 오래된 값" if f.get("stale") else "")) if x)
        out.append({"src": "FX 정희강", "text": txt, "why": why})
    if t and t.get("fair") is not None:
        mm = t.get("momentum") or {}
        mom = lambda k: (mm.get(k) or {}).get("final") or (mm.get(k) or {}).get("grade_text") or "—"
        why = f"모멘텀 1주 {mom('1w')} · 1개월 {mom('1m')}"
        if (t.get("scorecard") or {}).get("label"):
            why += f" · 점수판 {t['scorecard']['label']} ({t['scorecard']['total']:+d})"
        why += f" · {t['date']} {'기록' if t.get('src') == 'history' else '종가'}" + (" · 오래된 값" if t.get("stale") else "")
        out.append({"src": "FX 정희강", "text": f"v11 적정환율 {_n(t['fair'])}원 · 현재 {_sg(t['gap'])}원 ({_sg(t.get('gap_pct'), 1)}%)", "why": why})
    return out
