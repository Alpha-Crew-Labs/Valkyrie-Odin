"""40_FX: USD/KRW owner models (MACRO · 정희강) -> data/40_FX/fx_models.json   (docs/DECISIONS.md D-018, D-019)

The two FX projects are in this repository under fx/ (a public, allowlisted copy of the owner's live projects, D-019):
  fx/fx_forecast  서울 15:30 종가의 1일·1주·1개월·3개월 방향 확률과 분위수 범위 (표본외 보정), 단기 적정가(STFV)
  fx/fx_teamlead  v11 적정환율 (지수 가중 최소제곱 · 매주 재추정) · 괴리 · 모멘텀 1주/1개월 · 주간 점수판
.env (never committed) can point at the owner's live folders instead, which then win over the in-repo copies:
  FX_FORECAST_DIR, FX_TEAMLEAD_DIR   owner folders (empty = in-repo fx/ copies)
  FX_PYTHON                          interpreter that runs them (default: this Python; Anaconda only if this one lacks the FX packages)
  FX_SKIP=1                          skip this step (teammates who do not need FX numbers)
ECOS_API_KEY / FRED_API_KEY from .env are passed to the projects as environment variables, never printed or written:
every message that reaches the console or the committed file is redacted first.

Each project runs READ-ONLY in its own subprocess with its own data cache: the same calculation its dashboard makes,
and nothing is written into the project folder. Two public pages follow the numbers:
  web/fx/teamlead.html  '(1)' page, re-rendered from the new file on every run (valkyrie/fx_page.py)
  web/fx/report.html    '(2)' page, the project's own HTML report; rebuilt only when the in-repo copy ran (CI, a
                        company server) and only after the public-repo checks (guard content rules, this machine's key
                        values, vendor / team lead / company names, local paths; --no-report skips it). The owner's PC
                        never writes it.
FX_PUBLIC_REPORT=1 (the GitHub Pages workflow sets it) builds that page without the two reference panels whose raw
data may not be redistributed (서울외국환중개 swap / CRS / IRS quotes, the Yahoo dollar-index line; neither feeds the
model) and refuses a page that still names that broker. A company server leaves it unset and gets the full report.
Only public model outputs are kept: levels, probabilities, bands, fair values, scores,
validation statistics and a daily point-in-time history from 2023-06 (REPLAY dates). No keys, no local paths, no vendor
raw data. A project that is missing or fails keeps its previous block (status "kept"); so does fx_forecast when one
of its model inputs could not be fetched (a partial run would overwrite good numbers; --allow-partial accepts it).
The committed file is what the public GitHub Pages build reads, so the web never shows an FX number the owner's model
did not compute (D-007).

  python pipeline/collect_fx.py              # both projects; each refreshes its own stale caches
  python pipeline/collect_fx.py --refresh    # force both projects to re-download (do this after a fresh clone)
  python pipeline/collect_fx.py --only teamlead
  python pipeline/collect_fx.py --repo       # always the in-repo fx/ copies, even if .env points elsewhere
"""
import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from valkyrie.paths import FX, FX_SRC, WEB, load_env  # noqa: E402

KST = timezone(timedelta(hours=9))
REPO = Path(__file__).resolve().parents[3]
OUT = FX / "fx_models.json"
REPORT = WEB / "fx" / "report.html"   # public '(2)' page
REPORT_BANS = ("Bloomberg", "블룸버그", "팀장님", "한화자산운용")        # vendor, the team lead, the company
PUBLIC_REPORT_BANS = ("smbs.biz", "서울외국환중개")                     # FX_PUBLIC_REPORT=1: no broker quotes
# FX_PUBLIC_REPORT=1: the 데이터 상태 table keeps date and state but no value for Yahoo rows and the ECOS table the
# Korea Exchange compiles (802Y001); a row (pandas to_html: 계열, 출처, 최근, 최근값, 상태) whose value has a digit fails
PUBLIC_STATUS_VALUE = re.compile(r"<td>(?:Yahoo |ECOS 802Y001)[^<]*</td>\s*<td>[^<]*</td>\s*<td>[^<]*\d[^<]*</td>")
# pipeline/check.py's rule for the public FX pages, same expression (keep the two in step): a page this let through but
# check.py rejected would make CI deploy the committed bundle, i.e. drop the whole day's v4 rebuild, not just this page
PAGE_RULE = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]|api[_-]?key=(?!\*)[^&\s\"'<>]{8,}|/api/[A-Za-z]+/[0-9A-Za-z]{16,}/"
                       r"|sk-ant-|Bloomberg|블룸버그|팀장님|한화자산운용", re.I)
PAGE_RULE_PUBLIC = re.compile(r"smbs\.biz|서울외국환중개", re.I)
HIST_FROM = "2023-06-01"              # same replay window as the bond history (tools._load_bond)
MARK = "@@VALKYRIE_FX@@"
ANACONDA = Path(r"C:\ProgramData\anaconda3\python.exe")
TIMEOUT = 600
DAILY_TRIES = 3          # --daily-after: a model that failed is tried again on later runs that day, at most this often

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
report = sys.argv[5] if len(sys.argv) > 5 else ""
public = len(sys.argv) > 6 and sys.argv[6] == "public"
if report:                                        # the project's own HTML report (pipeline.run adds its panels)
    try:
        from pathlib import Path
        from fxnow import export as X, pipeline as PL
        # public build: no 서울외국환중개 / Yahoo-DXY reference panels (an older copy without the option fails here,
        # so the previous page stays rather than a page with those panels)
        fcr = PL.run(ds=ds, reference_panels=False) if public else PL.run(ds=ds)
        if public:                                # and in its 데이터 상태 table no raw value from Yahoo or the ECOS
            fcr.status = [{**s, "최근값": "공개본 생략"}   # table the Korea Exchange compiles (802Y001): date and state stay
                          if str(s.get("출처", "")).startswith("Yahoo") or "802Y001" in str(s.get("출처", "")) else s
                          for s in fcr.status]
        X.save_html_report(fcr, Path(report))
    except Exception as e:                        # the report is optional: the numbers above stand
        res["report_error"] = redact(f"{type(e).__name__}: {e}")[:160]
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
res = {"model": "fx_teamlead", "app": "채권리서치 원달러 Quant 모델 (1)",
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

MODELS = {"forecast": ("FX_FORECAST_DIR", FORECAST_SCRIPT, "fx_forecast"),
          "teamlead": ("FX_TEAMLEAD_DIR", TEAMLEAD_SCRIPT, "fx_teamlead")}
PATHLIKE = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/][^\s\"'<>|]*|(?<![\w.])/(?:home|Users|root|tmp|mnt|opt|srv|var)/[^\s\"'<>|]*")
KEYS = ("ECOS_API_KEY", "FRED_API_KEY")


FX_MODULES = ("pandas", "numpy", "scipy", "sklearn", "pyarrow", "requests")    # fx/requirements.txt (model runs)


def _python(env):
    """FX_PYTHON wins. Otherwise this Python (a server's venv: run_all.py starts everything with it), unless it lacks
    the FX packages and the owner's Anaconda is there (the owner's PC may start the server with another Python)."""
    p = env.get("FX_PYTHON")
    if p and Path(p).exists():
        return p
    if ANACONDA.exists() and not all(importlib.util.find_spec(m) for m in FX_MODULES):
        return str(ANACONDA)
    return sys.executable


def _fresh(block, after):
    """--daily-after: this model already ran OK today at or after the hour ('YYYY-MM-DD HH' prefix of ran_at)."""
    return bool(block) and block.get("status") == "ok" and str(block.get("ran_at", ""))[:13] >= after


def _folder(name, env, repo_only=False):
    """(folder, code_from): the owner's live project from .env wins; otherwise the in-repo copy under fx/."""
    key, _, sub = MODELS[name]
    own = env.get(key)
    if own and not repo_only:
        if Path(own).is_dir():
            return Path(own), "owner"
        print(f"[warn] {name}: {key} is set but is not a folder - using the in-repo copy fx/{sub}")
    repo = FX_SRC / sub
    return (repo, "repo") if repo.is_dir() else (None, None)


def _age_caches(folder):
    """fx_forecast ages its caches by file time (fxnow/sources/cache.py), and a checkout stamps every committed cache
    with the checkout time, so a fresh clone would treat old data as new. Give each cache file its real age back from
    the saved_at_utc of its .meta.json. fx_teamlead reads saved_at itself and needs nothing."""
    n = 0
    pairs = [(m, m.with_name(m.name[:-len(".meta.json")] + ".parquet"))
             for m in (Path(folder) / "data_cache").glob("*/*.meta.json")]
    live = Path(folder) / "data_cache" / "bop" / "live.json"   # BoP nowcast: carries its own saved_at_utc
    for meta, data in pairs + [(live, live)]:
        try:
            saved = datetime.fromisoformat(json.loads(meta.read_text(encoding="utf-8"))["saved_at_utc"]).timestamp()
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if data.exists() and data.stat().st_mtime > saved + 60:
            os.utime(data, (saved, saved))
            n += 1
    return n


def _redact(text, env):
    """Never let a key reach the console or the committed file: exact values, api_key=..., ECOS URL path keys."""
    text = str(text)
    for k in KEYS:
        v = env.get(k)
        if v and len(v) >= 8:
            text = text.replace(v, "***")
    text = re.sub(r"(?i)api[_-]?key=[^&\s\"']+", "key=***", text)
    text = re.sub(r"(/api/[A-Za-z]+/)[0-9A-Za-z]{12,}(/)", r"\1***\2", text)
    return PATHLIKE.sub("<local>", text)


def _public_report(env):
    """FX_PUBLIC_REPORT=1 (environment or .env): build the '(2)' page for the public site (see the module docstring)."""
    return os.environ.get("FX_PUBLIC_REPORT", env.get("FX_PUBLIC_REPORT", "")).strip().lower() in ("1", "true", "yes")


def report_problem(data, env, public):
    """Why this fx_forecast report must not become web/fx/report.html (None = fine): the public-repo guard's path and
    content rules, an exact scan for this machine's key values (never printed), vendor / team lead / company names,
    local user paths, and in a public build the broker whose quotes may not be redistributed or a raw Yahoo / 802Y001
    value in the data-status table."""
    spec = importlib.util.spec_from_file_location("public_repo_guard", REPO / "scripts" / "public_repo_guard.py")
    G = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(G)
    path = "prototype/valkyrie-v4/web/fx/report.html"
    why = G.reason(path) or G.content_reason(path, data)[0]
    text = data.decode("utf-8", "ignore")
    keys = {v.strip() for k, v in list(env.items()) + list(os.environ.items())
            if v and len(v.strip()) >= 12 and (k.endswith(("_KEY", "_TOKEN", "_SECRET")) or k in KEYS)}
    if not why and any(k.encode() in data for k in keys):
        why = "contains a key value from this machine"
    bans = REPORT_BANS + (PUBLIC_REPORT_BANS if public else ())
    if not why and any(b in text for b in bans):
        why = "names a vendor, the team lead, the company or a non-redistributable source: " + ", ".join(b for b in bans if b in text)
    if not why and G.USER_PATH.search(text):
        why = "contains a local Windows user path"
    if not why and public and PUBLIC_STATUS_VALUE.search(text):
        why = "prints a raw Yahoo or 802Y001 value in the data-status table"
    if not why and (PAGE_RULE.search(text) or (public and PAGE_RULE_PUBLIC.search(text))):
        why = "fails the public-page rule of pipeline/check.py (local path, key value, vendor or company name)"
    return why


def _publish_report(tmp, env, public=False):
    """Copy the report the in-repo fx_forecast just wrote to web/fx/report.html after report_problem(). Returns None
    when published (or unchanged), else why not; the previous page then stays."""
    tmp = Path(tmp)
    if not tmp.is_file() or tmp.stat().st_size == 0:
        return "no report was written"
    text = tmp.read_text(encoding="utf-8").replace("\r\n", "\n")
    base = FX_SRC.parent                   # status notes can name a folder of this checkout (e.g. ../bop_nowcast)
    for form in sorted({str(base), base.as_posix(), str(base).replace("\\", "\\\\")}, key=len, reverse=True):
        text = text.replace(form, "valkyrie-v4")
    data = text.encode("utf-8")
    try:
        why = report_problem(data, env, public)
    except Exception as exc:  # noqa: BLE001 - no checks, no publishing
        why = f"checks unavailable ({type(exc).__name__})"
    if why:
        return why
    if not REPORT.exists() or REPORT.read_bytes() != data:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_bytes(data)
    return None


def _clean(v):
    """Public file: strip anything that looks like a local path from every string."""
    if isinstance(v, str):
        return PATHLIKE.sub("<local>", v)
    if isinstance(v, list):
        return [_clean(x) for x in v]
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    return v


def run_model(name, folder, py, refresh, env, extra=()):
    script = MODELS[name][1]
    t0 = time.time()
    child = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    child.update({k: env[k] for k in KEYS if env.get(k)})      # both projects read the environment variable first
    try:
        p = subprocess.run([py, "-X", "utf8", "-c", script, str(folder), HIST_FROM, "1" if refresh else "0", MARK,
                            *extra], cwd=str(folder), capture_output=True, timeout=TIMEOUT, env=child)
    except subprocess.TimeoutExpired:    # its message would carry the whole embedded script into the status note
        raise RuntimeError(f"시간 초과 ({TIMEOUT}초)") from None
    line = next((x for x in p.stdout.decode("utf-8", "replace").splitlines() if x.startswith(MARK)), None)
    if p.returncode != 0 or not line:
        err = [x for x in p.stderr.decode("utf-8", "replace").strip().splitlines() if x.strip()]
        raise RuntimeError(_redact((err[-1] if err else f"exit {p.returncode}"), env)[:200])
    return json.loads(line[len(MARK):]), round(time.time() - t0, 1)


def main():
    ap = argparse.ArgumentParser(description="USD/KRW owner models -> data/40_FX/fx_models.json")
    ap.add_argument("--refresh", action="store_true", help="force each FX project to re-download its data")
    ap.add_argument("--only", choices=sorted(MODELS), help="run one project only")
    ap.add_argument("--repo", action="store_true", help="always use the in-repo fx/ copies (ignore FX_*_DIR in .env)")
    ap.add_argument("--allow-partial", action="store_true",
                    help="accept an fx_forecast run with missing inputs (default: keep the previous block)")
    ap.add_argument("--daily-after", type=int, metavar="HOUR",
                    help="scheduled jobs: weekdays at or after HOUR o'clock KST, until both models ran OK that day "
                         f"(a failed model is tried again on later runs, at most {DAILY_TRIES} tries a day)")
    ap.add_argument("--no-report", action="store_true",
                    help="in-repo runs: do not rebuild the public report page web/fx/report.html")
    a = ap.parse_args()
    env = load_env()
    if os.environ.get("FX_SKIP", env.get("FX_SKIP", "")).strip() in ("1", "true", "yes"):
        print("[skip] FX_SKIP=1 - USD/KRW owner models not run, data/40_FX unchanged")
        return _ran(0)
    old = {}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
    kst = datetime.now(KST)
    today = kst.strftime("%Y-%m-%d")
    tries = old.get("tries") if (old.get("tries") or {}).get("date") == today else {"date": today, "n": 0}
    after = f"{today} {a.daily_after:02d}" if a.daily_after is not None else None   # a run before the hour does not count
    if a.daily_after is not None:
        if kst.weekday() >= 5 or kst.hour < a.daily_after:
            print(f"[skip] --daily-after {a.daily_after}: weekend or before {a.daily_after}:00 KST")
            return _ran(0)
        done = all(_fresh(old.get(n), after) for n in MODELS)
        if done or tries["n"] >= DAILY_TRIES:
            print(f"[skip] --daily-after {a.daily_after}: " + (f"both models already ran after {a.daily_after}:00 today" if done else
                  f"{tries['n']} tries today and a model still failed - next weekday"))
            return _ran(0)
    py = _python(env)
    public = _public_report(env)
    now = kst.strftime("%Y-%m-%d %H:%M KST")
    doc = {"version": 1, "owner": "정희강", "domain": "FX", "updated_at": old.get("updated_at"),
           "tries": {"date": today, "n": tries["n"] + 1} if a.daily_after is not None else old.get("tries"),
           "note": "원/달러 담당 모델 산출물 (공개 자료 기반). 숫자는 모두 담당자 모델이 계산했고 VALKYRIE는 읽기만 한다 (D-018)."}
    ran, failed = 0, 0
    for name, (key, _, sub) in MODELS.items():
        prev = old.get(name)
        if a.only and name != a.only:
            doc[name] = prev
            continue
        if after and _fresh(prev, after):          # a retry runs only the model that failed
            doc[name] = prev
            print(f"[skip] {name}: already ran OK after {a.daily_after}:00 today ({prev.get('ran_at')})")
            continue
        folder, origin = _folder(name, env, a.repo)
        if not folder:
            doc[name] = prev and {**prev, "status": "kept", "status_note": f"fx/{sub} 없음 · {key} 미설정 → 직전 파일 유지"}
            print(f"[skip] {name}: no fx/{sub} and {key} not set — keeping the previous block" + ("" if prev else " (none yet)"))
            continue
        tmp = None
        if name == "forecast" and origin == "repo":
            fixed = _age_caches(folder)
            if fixed:
                print(f"[info] forecast: {fixed} cache files given their saved_at time back (checkout time would look fresh)")
            if not a.no_report:
                fd, tmp = tempfile.mkstemp(prefix="valkyrie_fx_report_", suffix=".html")
                os.close(fd)
        try:
            data, sec = run_model(name, folder, py, a.refresh, env,
                                  ((tmp, "public" if public else "full") if tmp else ()))
            errs = {k: v for k, v in (data.get("errors") or {}).items() if v}
            if errs and not a.allow_partial:
                raise RuntimeError("입력 일부 수집 실패 (" + ", ".join(sorted(errs)) + ") — 부분 결과로 덮어쓰지 않음")
            rep_err = data.pop("report_error", None)
            if tmp:
                why = rep_err or _publish_report(tmp, env, public)
                kind = "public report (no broker / DXY reference panels)" if public else "report"
                print(f"[ok]   forecast: {kind} -> web/fx/report.html" if not why
                      else f"[warn] forecast: report page not updated (previous page kept): {_redact(why, env)[:160]}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            msg = _redact(f"{type(exc).__name__}: {exc}", env)[:200]
            doc[name] = prev and {**prev, "status": "kept", "status_note": f"실행 실패 → 직전 파일 유지 · {msg}"}
            print(f"[fail] {name}: {msg}")
            if not env.get("ECOS_API_KEY") and "ECOS" not in msg:
                print(f"       {name}: no ECOS_API_KEY in .env or the environment, so the ECOS series it needs "
                      "(KOSPI, USD/KRW, ...) were not downloaded")
            continue
        finally:
            if tmp:
                Path(tmp).unlink(missing_ok=True)
        ran += 1
        doc[name] = _clean({**data, "status": "ok", "ran_at": now, "sec": sec, "code_from": origin})
        print(f"[ok]   {name}: asof {data['asof']} · {len(data['history']['rows'])} history rows · {sec}s · code {origin}")
    if ran:
        doc["updated_at"] = now
    if not ran and not failed:
        print("no FX model ran - data/40_FX unchanged")
        return _ran(0)
    if not any(doc.get(n) for n in MODELS):
        print("no FX data yet - check fx/ (or FX_FORECAST_DIR / FX_TEAMLEAD_DIR in .env, see .env.example)")
        return _ran(0)
    FX.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(FX.parent.parent)} ({OUT.stat().st_size / 1024:.0f} KB)")
    try:                                   # '(1)' page follows the file (snapshot.py renders it too; same output)
        from valkyrie import fx_page as FXP
        page = FXP.write()
        print(f"FX page: {page.relative_to(FX.parent.parent).as_posix()}" if page else "FX page: skipped")
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] FX page not rebuilt: {_redact(f'{type(exc).__name__}: {exc}', env)[:160]}")
    return _ran(ran + failed, 1 if failed else 0)    # the file changed either way (a failed model's block says 'kept')


def _ran(n, rc=0):
    """GitHub Actions: expose whether the FX file was written (steps.<id>.outputs.ran) so the workflow persists it,
    also after a failure: the kept blocks and the day's try count must survive to the next run."""
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("ran=" + ("true" if n else "false") + "\n")
    return rc


if __name__ == "__main__":
    sys.exit(main())
