"""Acceptance checks for the design-doc success criteria (run: python pipeline/check.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from valkyrie.engine import Engine, snapshot_dates  # noqa: E402
from valkyrie import ontology as O  # noqa: E402

e = Engine()
SNAPS = snapshot_dates(e.dates)   # fixed REPLAY history + the newest engine date (D-019)
ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(f"[{'PASS' if cond else 'FAIL'}] {name}  {detail}")


check("ontology 17 nodes / 24 edges", len(O.NODES) == 17 and len(O.EDGES) == 24)

base = e.state()
s = e.state(shock={"ust": 50})
dk = s["nodes"]["rat_ktb"]["delta_bp"]
b_uk = next(w for a, b, w, sg_, k in O.EDGES if (a, b) == ("rat_ust", "rat_ktb"))
check("1. UST +50bp -> 국고3Y recomputed by beta", abs(dk - b_uk * 50) < 1e-9, f"Δ국고3Y={dk:.1f}bp (β{b_uk:.2f})")
print("   ", " | ".join(s["nodes"]["rat_ktb"]["formula"]["lines"]))
for row in s["impact"]:
    print(f"    {row['label']:10s} {row['before']:9.2f} -> {row['after']:9.2f}")

lo = e.state(shock={"credit_level": 52})
hi = e.state(shock={"credit_level": 68})
d_lo, d_hi = lo["cb"]["demo"], hi["cb"]["demo"]
check("2. credit 52->68bp lowers demo CB score", d_hi["score"] < d_lo["score"], f"{d_lo['score']}/5 -> {d_hi['score']}/5")
check("2b. CB put risk in IPO decision reasons", any("CB" in r for r in hi["signals"]["equity"]["reasons"]),
      str(hi["signals"]["equity"]["reasons"]))
for it_lo, it_hi in zip(d_lo["items"], d_hi["items"]):
    print(f"    {it_lo['key']:6s} {it_lo['fmt']:>10s} {'O' if it_lo['pass'] else 'X'}  ->  {it_hi['fmt']:>10s} {'O' if it_hi['pass'] else 'X'}")

check("0. public build boots at the newest engine date", SNAPS[-1] == e.dates[-1], f"{SNAPS[0]}..{SNAPS[-1]} ({len(SNAPS)} dates)")
for d in SNAPS:
    st = e.state(d)
    sg = st["signals"]
    print(f"  {d} ({st['date']}): {sg['macro']['call']} | {sg['rates']['call']} | {sg['equity']['call']}"
          f" | conflict={bool(st['conflict'])}  | {st['briefing']['text']}")

r = e.state()
check("3. risk thermometer + KOSPI node", r["risk"]["temps"]["all"] is not None and r["nodes"]["eq_kospi"]["market_risk"]["base"] is not None,
      f"temp {r['risk']['temps']} · KOSPI risk {r['nodes']['eq_kospi']['market_risk']['base']}")
sh = e.state(shock={"ust": 50})
check("3b. UST +50bp lowers KOSPI and raises its risk", sh["nodes"]["eq_kospi"]["value"] < r["nodes"]["eq_kospi"]["value"]
      and sh["nodes"]["eq_kospi"]["market_risk"]["value"] > r["nodes"]["eq_kospi"]["market_risk"]["value"],
      f"{r['nodes']['eq_kospi']['value']:.0f} -> {sh['nodes']['eq_kospi']['value']:.0f} · temp {r['risk']['temps']['all']} -> {sh['risk']['temps']['all']}")
# ---- D-018: USD/KRW owner models (data/40_FX) — present only where collect_fx.py ran or the file was committed
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
from valkyrie import fx as FXM  # noqa: E402
from valkyrie.tools import Tools  # noqa: E402

if FXM.PATH.exists():
    raw = FXM.PATH.read_text(encoding="utf-8")
    doc = json.loads(raw)
    # a key VALUE fails; a redaction marker ("key=***") or the words "api key" in a status note do not
    check("4. FX file has no local paths or keys",
          not re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/]|Users[\\/]|/home/|api[_-]?key=(?!\*)[^&\s\"'<>]{8,}"
                        r"|/api/[A-Za-z]+/[0-9A-Za-z]{16,}/|sk-ant-", raw, re.I))
    for k in ("forecast", "teamlead"):
        b = doc.get(k)
        if not b:
            print(f"   (no {k} block)")
            continue
        h = b["history"]["rows"]
        dates = [r[0] for r in h]
        check(f"4. FX {k}: history sorted, unique, ends at as-of", dates == sorted(set(dates)) and dates[-1] <= b["asof"],
              f"{len(dates)} rows {dates[0]}..{dates[-1]} · as-of {b['asof']} · status {b.get('status')}")
        if k == "forecast":
            bands = [b["horizons"][x] for x in b["horizons"]] + [dict(lo80=r[7], lo50=r[5], hi50=r[6], hi80=r[8], prob_up=r[3]) for r in h]
            check("4. FX forecast: probabilities in [0,1], bands ordered 80%⊃50%",
                  all(0 <= z["prob_up"] <= 1 and z["lo80"] <= z["lo50"] <= z["hi50"] <= z["hi80"] for z in bands))
    t = Tools()
    pit = []
    for d in SNAPS:
        rd = e.resolve(d)
        a = t.anchors(rd).get("fx") or {}
        pit.append(all(x is None or x <= rd for x in (a.get("forecast_date"), a.get("v11_date"))))
    check("4. FX values are point-in-time on every snapshot date", all(pit))
    anc = t.anchors(e.dates[-1])
    s0, s1 = e.state(None, None, anc), e.state(None, {"ust": 50}, anc)
    check("4. FX evidence is not moved by a what-if shock (outside the chain)",
          s0["signals"]["macro"]["fx"] == s1["signals"]["macro"]["fx"] and s0["signals"]["macro"]["dir"] == e.state(None, None, {k: v for k, v in anc.items() if k != "fx"})["signals"]["macro"]["dir"],
          (s0["signals"]["macro"]["reasons"][-1] if s0["signals"]["macro"].get("fx") else "no FX anchor"))
else:
    print("   (data/40_FX/fx_models.json not present — FX checks skipped)")
pages = sorted((Path(__file__).resolve().parent.parent / "web" / "fx").glob("*.html"))
if pages:   # D-019: the public '(1)' / '(2)' pages (same bans as pipeline/collect_fx.py report_problem)
    # a key VALUE fails ("api_key=***" left by the projects' own redaction does not); so do vendor / company names, and
    # in a public build (FX_PUBLIC_REPORT=1: the GitHub Pages workflow) a source whose raw data may not be redistributed
    public = os.environ.get("FX_PUBLIC_REPORT", "").strip().lower() in ("1", "true", "yes")
    rx = (r"[A-Za-z]:[\\/]+Users[\\/]|api[_-]?key=(?!\*)[^&\s\"'<>]{8,}|/api/[A-Za-z]+/[0-9A-Za-z]{16,}/"
          r"|sk-ant-|Bloomberg|블룸버그|팀장님|한화자산운용" + (r"|smbs\.biz|서울외국환중개" if public else ""))
    # ... and (public build) no raw Yahoo / 802Y001 value in the report's data-status table (date and state only)
    status_rx = r"<td>(?:Yahoo |ECOS 802Y001)[^<]*</td>\s*<td>[^<]*</td>\s*<td>[^<]*\d[^<]*</td>"
    bad = [p.name for p in pages if re.search(rx, p.read_text(encoding="utf-8"), re.I)
           or (public and re.search(status_rx, p.read_text(encoding="utf-8")))]
    check("4. public FX pages have no local paths, keys, vendor or company names"
          + (" or non-redistributable sources" if public else ""), not bad,
          ", ".join(sorted(p.name for p in pages)) + (f" · problem: {', '.join(bad)}" if bad else ""))

print("ALL PASS" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
