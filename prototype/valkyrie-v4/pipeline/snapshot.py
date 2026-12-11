"""20_SNAPSHOT: the public build (REPLAY history + the latest EOD).

Snapshot dates = the fixed REPLAY history (engine.SNAPSHOT_DATES, ending at the 2026-09-30 demo) + the newest engine
date (engine.snapshot_dates, D-019). The page boots from the newest date.

Outputs
  data/20_SNAPSHOT/snapshot_<date>.json   each snapshot date x preset scenarios (nodes, relations, 3 decisions)
  data/20_SNAPSHOT/decision_log.json      REAL 1 + SIMULATED ~30
  data/20_SNAPSHOT/decision_log.csv       9-column mock CSV (design doc)
  data/20_SNAPSHOT/odin_feed.json         ODIN research feed mock (5 snapshots, 7 fields)
  web/data/bundle.js                      offline bundle: the whole demo without the server (file://)
  web/fx/teamlead.html                    '채권리서치 원달러 Quant 모델 (1)' page from data/40_FX (valkyrie/fx_page.py)
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from valkyrie import decisions as D  # noqa: E402
from valkyrie import ontology as O  # noqa: E402
from valkyrie.command import PRESET_QUESTIONS, answer  # noqa: E402
from valkyrie.engine import PRESETS, Engine, snapshot_dates  # noqa: E402
from valkyrie.paths import SNAPSHOT, WEB  # noqa: E402
from valkyrie.similar import Similar  # noqa: E402
from valkyrie.live import Live  # noqa: E402
from valkyrie.tools import Tools  # noqa: E402

from valkyrie import briefing as BR  # noqa: E402
from valkyrie import plan as PL  # noqa: E402
from valkyrie import watch as WATCH  # noqa: E402
from valkyrie import risk as RK  # noqa: E402
from valkyrie import fx_page as FXP  # noqa: E402

SERIES_KEYS = ["ktb3", "ktb10", "aa3", "bok", "ust10", "fed", "kosdaq", "kospi", "credit_bp", "curve_bp",
               "kr_cpi", "us_cpi", "taylor", "taylor_gap", "gdp_now", "ipo_demand", "loss_share", "kr_cpi_fcst",
               "kospi_risk", "kosdaq_risk", "temp_all", "temp_mac", "temp_rat", "temp_eq"] + [f"risk_{n}" for n in RK.KEYS]


def slim(st):
    st = dict(st)
    cb = dict(st["cb"])
    cb["all"] = sorted(cb["all"], key=lambda c: (not c["put_risk"], c["score"]))[:12]
    st["cb"] = cb
    return st


def main():
    SNAPSHOT.mkdir(parents=True, exist_ok=True)
    e = Engine()
    dates = snapshot_dates(e.dates)
    sim = Similar(e)
    tools = Tools()
    tools.refresh_equity()
    live_payload = Live().snapshot_payload()
    cal = (live_payload.get("calendar") or {}).get("data") or {}
    cal_lines = [f"{x['date'][5:]} {({'KOR': 'KR', 'USA': 'US'}).get(x.get('nation'), '')} {x.get('title', '')}"
                 for x in cal.get("items", []) if x.get("category") == "economicIndicators"][:4]

    logs = [D.REAL_ENTRY] + D.generate_simulated(e)
    (SNAPSHOT / "decision_log.json").write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding="utf-8")
    with_perf = D.all_logs(e, user=False)      # static bundle: no decisions recorded on this machine
    (SNAPSHOT / "decision_log.csv").write_text(D.to_csv(with_perf), encoding="utf-8-sig", newline="")
    print(f"decision log: {len(logs)} entries ({sum(l['source'] == 'SIMULATED' for l in logs)} SIMULATED)")

    bundle = {"meta": meta(e, dates), "ontology": O.ontology(), "presets": {k: v for k, v in PRESETS.items()},
              "questions": PRESET_QUESTIONS, "snapshots": {}, "similar": {}, "commands": {}, "decisions": {},
              "series": e.series(SERIES_KEYS)}
    feed = []
    live_sets = {k: (v or {}).get("data") for k, v in live_payload.items()}
    for d in dates:
        anc = tools.anchors(e.resolve(d))
        states = {k: e.state(d, p["shock"], anc) for k, p in PRESETS.items()}
        rd = states["base"]["date"]
        logs_asof = D.all_logs(e, as_of=rd, user=False)
        for st in states.values():
            st["replay_conflicts"] = D.replay_conflicts(e, st, logs_asof)
            st["tools"] = tools.verdicts(st["date"], st["signals"])
            st["plan"] = PL.build(st, cal_lines)
            st["watch"] = WATCH.build(st, live_sets)
        (SNAPSHOT / f"snapshot_{d}.json").write_text(json.dumps({
            "mode": "SNAPSHOT", "as_of": rd, "requested": d, "vintage": states["base"]["vintage"],
            "ontology": O.ontology(), "states": states}, ensure_ascii=False, indent=1), encoding="utf-8")
        bundle["snapshots"][d] = {k: slim(v) for k, v in states.items()}
        bundle["similar"][d] = {k: sim.search(v, logs_asof) for k, v in states.items()}
        bundle["commands"][d] = {q["q"]: answer(e, rd, q["q"]) for q in PRESET_QUESTIONS}
        bundle["decisions"][d] = logs_asof
        b = states["base"]
        for dom, key in (("채권", "rates"), ("코스닥", "equity"), ("매크로", "macro")):
            s = b["signals"][key]
            feed.append({"발간일": rd, "자산군": dom, "제목": f"{rd} {dom} — {s['call']}",
                         "한 줄 결론": b["briefing"]["text"], "판단 방향": s["dir"], "컨피던스": s["confidence"],
                         "근거 노드": s["evidence"]})
        print(f"snapshot {d} -> {rd}: {b['briefing']['text']}")
    bundle["decisions"]["latest"] = with_perf
    bundle["live"] = live_payload   # last NAVER files on disk (offline market strip)
    last = bundle["snapshots"][dates[-1]]["base"]
    bundle["briefing"] = BR.build(last, last["plan"], {k: (v or {}).get("data") for k, v in live_payload.items()})
    bundle["feed"] = feed
    (SNAPSHOT / "odin_feed.json").write_text(json.dumps(feed, ensure_ascii=False, indent=2), encoding="utf-8")

    # The page boots from the latest date only. Older snapshot dates (REPLAY / timeline) are split into
    # data/snap_<date>.js and loaded on demand by web/js/api.js, so the public first load stays small.
    out_dir = WEB / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    lazy = {}
    for d in dates[:-1]:
        lazy[d] = {"snapshots": bundle["snapshots"].pop(d), "similar": bundle["similar"].pop(d),
                   "commands": bundle["commands"].pop(d), "decisions": bundle["decisions"].pop(d)}
    bundle["lazy"] = sorted(lazy)
    for old in out_dir.glob("snap_*.js"):
        if old.stem[5:] not in lazy:
            old.unlink()
    for d, part in lazy.items():
        (out_dir / f"snap_{d}.js").write_text(
            "window.VK_SNAP=window.VK_SNAP||{};window.VK_SNAP[" + json.dumps(d) + "]="
            + json.dumps(part, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    out = out_dir / "bundle.js"
    out.write_text("window.VK_BUNDLE=" + json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + ";\n",
                   encoding="utf-8")
    lazy_kb = sum((out_dir / f"snap_{d}.js").stat().st_size for d in lazy) / 1024
    print(f"bundle: {out.stat().st_size / 1024:.0f} KB (+ {len(lazy)} lazy snapshot files, {lazy_kb:.0f} KB) · boots at {dates[-1]}")
    try:                    # the '(1)' page is optional: a bad FX file must not fail the bundle step (as in collect_fx.py)
        page = FXP.write()
        print(f"FX page: {page.relative_to(WEB.parent).as_posix() if page else 'skipped (no data/40_FX/fx_models.json)'}")
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] FX page not rebuilt (previous page kept): {type(exc).__name__}: {str(exc)[:160]}")


def meta(e, dates):
    kst = timezone(timedelta(hours=9))
    return {"first": e.dates[0], "last": e.dates[-1], "rows": len(e.dates), "snapshot_dates": dates,
            "manifest": e.manifest, "model": e.model_meta,
            # where/when this bundle was frozen: shown in the web build's Mode tooltip
            "built_at": datetime.now(kst).strftime("%Y-%m-%d %H:%M KST"),
            "built_on": "github-actions" if os.environ.get("GITHUB_ACTIONS") else "local"}


if __name__ == "__main__":
    main()
