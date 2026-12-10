"""40_FX: USD/KRW owner models (MACRO · 정희강) -> data/40_FX/fx_models.json   (docs/DECISIONS.md D-018)

Two FX projects live outside this repository. Their folders are set in .env (never committed):
  FX_FORECAST_DIR  fx_forecast  서울 15:30 종가의 1일·1주·1개월·3개월 방향 확률과 분위수 범위 (표본외 보정), 단기 적정가(STFV)
  FX_TEAMLEAD_DIR  fx_teamlead  v11 적정환율 (지수 가중 최소제곱 · 매주 재추정) · 괴리 · 모멘텀 1주/1개월 · 주간 점수판
  FX_PYTHON        interpreter that runs them (default: Anaconda if present, else this Python)

Each project runs READ-ONLY in its own subprocess with its own data cache: the same calculation its dashboard makes,
but no HTML/Excel is written. Only public model outputs are kept: levels, probabilities, bands, fair values, scores,
validation statistics and a daily point-in-time history from 2023-06 (REPLAY dates). No keys, no local paths, no vendor
raw data. A project that is missing or fails keeps its previous block (status "kept"). The committed file is what the
public GitHub Pages build reads, so the web never shows an FX number the owner's model did not compute (D-007).

  python pipeline/collect_fx.py              # both projects; each refreshes its own stale caches
  python pipeline/collect_fx.py --refresh    # force both projects to re-download
  python pipeline/collect_fx.py --only teamlead
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from valkyrie.paths import FX, load_env  # noqa: E402

KST = timezone(timedelta(hours=9))
OUT = FX / "fx_models.json"
HIST_FROM = "2023-06-01"              # same replay window as the bond history (tools._load_bond)
MARK = "@@VALKYRIE_FX@@"
ANACONDA = Path(r"C:\ProgramData\anaconda3\python.exe")
TIMEOUT = 600

# --------------------------------------------------------------------------- fx_forecast (방향 확률 · 범위)
FORECAST_SCRIPT = r'''
import json, math, sys
proj, hist_from, refresh, mark = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4]
sys.path.insert(0, proj)
out, sys.stdout = sys.stdout, sys.stderr          # the project's own prints never mix with the JSON line
import pandas as pd
from fxnow import backtest as BT, dataset as D, engine as E, features as Fe, narrative as N
from fxnow.keys import redact

def r(x, d=1):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, d) if math.isfinite(x) else None

ds = D.build(refresh=refresh)
bt = BT.ensure(ds)                                # out-of-sample records, re-calibrated monthly (point-in-time)
fc = E.forecast(ds, bt=bt)
px = fc.daily["USDKRW"].dropna()
hz = {}
for h, lab in E.HORIZONS.items():
    row, cal = fc.table.loc[h], fc.calibs[h]
    p = float(row["prob_up"])
    hz[str(h)] = {"label": lab, "prob_up": r(p, 4), "score": r(row["score"], 3), "hold": bool(cal.k <= 0),
                  "word": N.direction_word(p, cal.k), "arrow": N.arrow(p, cal.k),
                  "median": r(row["q0.5"]), "lo50": r(row["q0.25"]), "hi50": r(row["q0.75"]),
                  "lo80": r(row["q0.1"]), "hi80": r(row["q0.9"]), "lo95": r(row["q0.025"]), "hi95": r(row["q0.975"]),
                  "sigma_pct": r(row["sigma_pct"], 3)}
sig = fc.signals.iloc[-1]
summ = bt["summary"]
val = {}
for h in (5, 20, 60):
    if h in summ.index:
        s = summ.loc[h]
        val[str(h)] = {"hit": r(s["적중률(판단일)"], 3), "call_share": r(s["판단 비중"], 3), "auc": r(s["AUC"], 3),
                       "cover50": r(s["50% 적중"], 3), "cover80": r(s["80% 적중"], 3), "n": int(s["n"])}
rec = bt["records"]
rec = rec[(rec["date"] >= pd.Timestamp(hist_from)) & rec["h"].isin([5, 20, 60])]
g = {h: x.set_index("date") for h, x in rec.groupby("h")}
rows = []
for d, a in g[20].iterrows():
    q = lambda z: a["spot"] * math.exp((a["mu"] + a[z] * a["sigma"]) / 100)
    p5 = g[5]["prob"].get(d) if 5 in g else None
    p60 = g[60]["prob"].get(d) if 60 in g else None
    rows.append([d.strftime("%Y-%m-%d"), r(a["spot"]), r(p5, 4), r(a["prob"], 4), r(p60, 4),
                 r(q("z0.25")), r(q("z0.75")), r(q("z0.1")), r(q("z0.9")), r(q("z0.5"))])
res = {"model": "fx_forecast", "app": "원/달러 방향·범위 전망", "port": 8505,
       "asof": fc.asof.strftime("%Y-%m-%d"), "spot": r(fc.spot), "chg": r(px.iloc[-1] - px.iloc[-2]) if len(px) > 1 else None,
       "horizons": hz,
       "drivers": [{"key": k, "label": Fe.SIGNALS[k].split(" (")[0], "contrib": r(v, 3)} for k, v in N.top_drivers(fc, 20, n=3)],
       "signals": [{"key": k, "label": lab, "z": r(sig.get(k), 2), "w1m": Fe.WEIGHTS[20].get(k, 0.0)} for k, lab in Fe.SIGNALS.items()],
       "stfv": {"fair": r(fc.sf.fv.iloc[-1]), "gap_pct": r(fc.sf.mis.iloc[-1] * 100, 2), "gap_z": r(fc.sf.mis_z.iloc[-1], 2)},
       "ctx": {k: r(fc.ctx.get(k), 3) for k in ("vol20", "vol250", "pos52", "hi52", "lo52", "fnb20", "speed5")},
       "validation": val, "oos_from": "2010-01",
       "errors": {str(k): redact(v)[:160] for k, v in (fc.errors or {}).items()},
       "history": {"cols": ["date", "spot", "p1w", "p1m", "p3m", "lo50_1m", "hi50_1m", "lo80_1m", "hi80_1m", "med_1m"],
                   "rows": rows, "basis": "표본외 백테스트 기록 (매월 그 시점까지 자료로 재보정 · PIT)"}}
print(mark + json.dumps(res, ensure_ascii=False), file=out)
'''

# --------------------------------------------------------------------------- fx_teamlead (v11 적정환율 · 모멘텀)
TEAMLEAD_SCRIPT = r'''
import json, math, sys
proj, hist_from, refresh, mark = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4]
sys.path.insert(0, proj)
out, sys.stdout = sys.stdout, sys.stderr
import pandas as pd
from leadfx import data as D, model as M, pipeline as P, signals as S

def r(x, d=1):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, d) if math.isfinite(x) else None

R = P.compute(refresh=refresh, news=False)        # news.json is read as is (the project updates it on its own runs)
info = P.summary(R)
df, fit = R.panel.df, R.fit
w, c, nw = R.mom[5], R.mom[20], R.news
a_now, c_now = float(w.A.iloc[-1]), float(c.C.iloc[-1])
g1, g2 = S.grade(a_now, w.thr["A"]), S.grade(c_now, c.thr["C"])
cls1, txt1 = S.combined(g1 + nw["w"])
cls2, txt2 = S.combined(g2 + nw["m"])
shr = M.shares(fit.last)
beta = fit.last["beta"]
fair = fit.fair[fit.fair.index >= pd.Timestamp(hist_from)]
spot = df["s"].reindex(fair.index)
A, C = w.A.reindex(fair.index), c.C.reindex(fair.index)
rows = [[d.strftime("%Y-%m-%d"), r(spot[d]), r(fair[d]), r(spot[d] - fair[d]), r(A[d], 2), r(C[d], 2)] for d in fair.index]
mom = lambda h, sc, g, tl, cls, n: {"score": r(sc, 2), "grade": int(g), "grade_text": S.grade_text(g), "news": int(n),
                                    "final": tl, "tone": cls, "pct": r(h.pct["A" if h.h == 5 else "C"], 0),
                                    "hit": r(h.hit["A" if h.h == 5 else "C"], 1), "hit_up": r(h.hit["up"], 1),
                                    "thr": [r(x, 3) for x in h.thr["A" if h.h == 5 else "C"]]}   # (strong, weak) |score| cut-offs
res = {"model": "fx_teamlead", "app": "환율 모니터링 대시보드 v11",
       "asof": info["asof"], "spot": info["usdkrw"], "fair": info["fair"], "gap": info["gap"],
       "gap_pct": r(info["gap"] / info["fair"] * 100, 2) if info["fair"] else None,
       "half": info["half"], "r2": info["r2"], "est_date": fit.last["tau"].strftime("%Y-%m-%d"),
       "drivers": [{"key": k, "label": D.NAMES.get(k, k), "share": r(v, 3), "sign": 1 if beta[k] >= 0 else -1} for k, v in shr.head(4).items()],
       "scorecard": {"items": [{"name": n, "value": v, "change": ch, "signal": int(sg)} for n, v, ch, sg in R.score["items"]],
                     "total": int(R.score["total"]), "label": R.score["label"][1]},
       "momentum": {"1w": mom(w, a_now, g1, txt1, cls1, nw["w"]), "1m": mom(c, c_now, g2, txt2, cls2, nw["m"])},
       "news": {"date": nw["date"].strftime("%Y-%m-%d") if nw["date"] is not None else None, "stale": bool(nw["stale"]),
                "missing": bool(nw["missing"]), "auto": bool(nw.get("auto"))},
       "validation": {"oos_rmse": info["oos_rmse"], "conv_oos": info["conv_oos"], "cw_t": info["cw_t"],
                      "rmse_ratio": {str(h): r(v.get("ratio"), 3) for h, v in R.fc.items()}},
       "stale_sources": {str(k): str(v)[:120] for k, v in (info.get("stale_sources") or {}).items()},
       "history": {"cols": ["date", "spot", "fair", "gap", "mom_1w", "mom_1m"], "rows": rows,
                   "basis": "적정환율 = 그 주까지 자료로 추정한 베타 (매주 재추정) · 모멘텀 부호는 2022년까지 표본에서 정함"}}
print(mark + json.dumps(res, ensure_ascii=False), file=out)
'''

MODELS = {"forecast": ("FX_FORECAST_DIR", FORECAST_SCRIPT), "teamlead": ("FX_TEAMLEAD_DIR", TEAMLEAD_SCRIPT)}
PATHLIKE = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|]*")


def _python(env):
    p = env.get("FX_PYTHON")
    if p and Path(p).exists():
        return p
    return str(ANACONDA) if ANACONDA.exists() else sys.executable


def _clean(v):
    """Public file: strip anything that looks like a local path from every string."""
    if isinstance(v, str):
        return PATHLIKE.sub("<local>", v)
    if isinstance(v, list):
        return [_clean(x) for x in v]
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    return v


def run_model(name, folder, py, refresh):
    script = MODELS[name][1]
    t0 = time.time()
    p = subprocess.run([py, "-X", "utf8", "-c", script, str(folder), HIST_FROM, "1" if refresh else "0", MARK],
                       cwd=str(folder), capture_output=True, timeout=TIMEOUT,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    line = next((x for x in p.stdout.decode("utf-8", "replace").splitlines() if x.startswith(MARK)), None)
    if p.returncode != 0 or not line:
        err = [x for x in p.stderr.decode("utf-8", "replace").strip().splitlines() if x.strip()]
        raise RuntimeError((err[-1] if err else f"exit {p.returncode}")[:200])
    return json.loads(line[len(MARK):]), round(time.time() - t0, 1)


def main():
    ap = argparse.ArgumentParser(description="USD/KRW owner models -> data/40_FX/fx_models.json")
    ap.add_argument("--refresh", action="store_true", help="force each FX project to re-download its data")
    ap.add_argument("--only", choices=sorted(MODELS), help="run one project only")
    a = ap.parse_args()
    env = load_env()
    py = _python(env)
    old = {}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
    doc = {"version": 1, "owner": "정희강", "domain": "FX", "updated_at": old.get("updated_at"),
           "note": "원/달러 담당 모델 산출물 (공개 자료 기반). 숫자는 모두 담당자 모델이 계산했고 VALKYRIE는 읽기만 한다 (D-018)."}
    ran, failed = 0, 0
    for name, (key, _) in MODELS.items():
        prev = old.get(name)
        if a.only and name != a.only:
            doc[name] = prev
            continue
        folder = env.get(key)
        if not folder or not Path(folder).is_dir():
            doc[name] = prev and {**prev, "status": "kept", "status_note": f"{key} 미설정 → 직전 파일 유지"}
            print(f"[skip] {name}: {key} not set or missing — keeping the previous block" + ("" if prev else " (none yet)"))
            continue
        try:
            data, sec = run_model(name, folder, py, a.refresh)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            msg = _clean(f"{type(exc).__name__}: {exc}")[:200]
            doc[name] = prev and {**prev, "status": "kept", "status_note": f"실행 실패 → 직전 파일 유지 · {msg}"}
            print(f"[fail] {name}: {msg}")
            continue
        ran += 1
        doc[name] = _clean({**data, "status": "ok", "ran_at": now, "sec": sec})
        print(f"[ok]   {name}: asof {data['asof']} · {len(data['history']['rows'])} history rows · {sec}s")
    if ran:
        doc["updated_at"] = now
    if not any(doc.get(n) for n in MODELS):
        print("no FX data yet — set FX_FORECAST_DIR / FX_TEAMLEAD_DIR in .env (see .env.example)")
        return 0
    FX.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(FX.parent.parent)} ({OUT.stat().st_size / 1024:.0f} KB)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
