"""국제수지 피드 — ECOS 공표치 + 옆 프로젝트 bop_nowcast(포트 8504)의 나우캐스트.

* 공표치: ECOS 301Y013 (월, 백만달러, 최신 수정치) — 경상·상품·서비스·본원·이전·수출·수입·주식(자산/부채).
* 라이브 나우캐스트: bop_nowcast 를 **별도 프로세스**(cwd = bop_nowcast)로 돌려 JSON 만 받는다 → 그쪽 코드·캐시를 건드리지
  않고, 실패·지연이 환율 전망을 막지 않는다 (제한 시간 LIVE_TIMEOUT 초). 결과는 data_cache/bop/live.json 에 저장(TTL 3시간),
  실패하면 마지막 저장본 → 통합 허브 스냅샷(nowcast_hub/data_cache/snapshots/bop.json) 순으로 폴백.
* 과거 시점 재현: bop_nowcast 의 의사-실시간 백테스트 기록(data_cache/backtest/records.parquet — 대상월 × 시점 A~D)에서
  그날까지 나와 있던 가장 늦은 시점의 추정치를 쓴다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

import pandas as pd

from ..settings import CACHE_DIR, WORKSPACE_DIR, get_logger
from . import ecos

log = get_logger(__name__)
BOP_DIR = WORKSPACE_DIR / "bop_nowcast"
HUB_SNAPSHOT = WORKSPACE_DIR / "nowcast_hub" / "data_cache" / "snapshots" / "bop.json"
LIVE_JSON = CACHE_DIR / "bop" / "live.json"
LIVE_TTL_HOURS = 3
LIVE_TIMEOUT = 240
ITEMS = {"CA": "000000", "GOODS": "100000", "SERV": "200000", "PRIM": "300000", "SEC": "400000",
         "GX": "110000", "GM": "120000", "EQA": "BOPF21100000", "EQL": "BOPF22100000",
         # 연간 달러 순공급용 금융계정 (자산 + = 거주자의 해외투자 증가, 부채 + = 외국인의 국내투자 증가)
         "DIA": "BOPF11000000", "DIL": "BOPF12000000", "DEBTA": "BOPF21200000", "DEBTL": "BOPF22200000",
         # 참고(수식 밖): 기타투자 자산·부채(무역신용·대출·현금및예금 등), 준비자산
         "OIA": "BOPF41000000", "OIL": "BOPF42000000", "RES": "BOPF50000000"}
CORE = ("CA", "GOODS", "SERV", "PRIM", "SEC", "GX", "GM", "EQA", "EQL")
HUB_LABELS = {"경상수지": "CA", "상품수지": "GOODS", "상품수출": "GX", "상품수입": "GM", "서비스수지": "SERV",
              "본원소득수지": "PRIM", "이전소득수지": "SEC", "주식(자산)": "EQA", "주식(부채)": "EQL"}

# bop_nowcast 안에서 실행되는 스크립트 — 표준출력의 마지막 줄 = JSON
_SCRIPT = r"""
import json, sys
sys.path.insert(0, '.')
from bopnow import app_backend as B
from bopnow import backtest as BT
ds = B.load_dataset(refresh=False, web=True)
bt, meta = BT.load(ds)
res = B.compute_nowcast(ds, None, bt=bt)
out = {"asof": str(res.asof.date()), "last_bop": str(res.last_bop.date()), "months": [],
       "errors": {k: str(v)[:160] for k, v in ds.errors.items()}, "bt_stale": bool(meta.get("stale"))}
for m in res.months:
    v = res.values.loc[m]
    rel, known = res.releases[m]
    band = {}
    for it in ("CA", "GAP_CA", "EQ_NET", "GOODS"):
        lo, hi = res.band(it, m, 80)
        band[it] = [float(lo), float(hi)]
    out["months"].append({"month": str(m.date()), "values": {k: float(v[k]) for k in v.index},
                          "band80": band, "release": str(rel.date()), "known": bool(known),
                          "states": {k: str(x) for k, x in res.states[m].items()}})
print(json.dumps(out, ensure_ascii=False))
"""


class BopFeedError(RuntimeError):
    pass


def actuals(refresh: bool = False) -> pd.DataFrame:
    """ECOS 국제수지 공표치 (백만달러). 실패한 항목은 빠진다(경상수지는 필수)."""
    cols, errs = {}, {}
    for k, code in ITEMS.items():
        try:
            cols[k] = ecos.get_series("301Y013", code, "M", "199001", refresh=refresh, max_age_hours=12)
        except Exception as e:  # noqa: BLE001
            errs[k] = str(e)
    if "CA" not in cols:
        raise BopFeedError(f"ECOS 국제수지(301Y013) 실패: {errs.get('CA', '')}")
    df = pd.DataFrame(cols).sort_index()
    df.index = pd.DatetimeIndex(df.index)
    return df


def records() -> pd.DataFrame | None:
    """bop_nowcast 의사-실시간 백테스트 기록 (없으면 None)."""
    p = BOP_DIR / "data_cache" / "backtest" / "records.parquet"
    if not p.exists():
        return None
    try:
        df = pd.read_parquet(p)
        df["month"] = pd.to_datetime(df["month"])
        df["asof"] = pd.to_datetime(df["asof"])
        return df
    except Exception as e:  # noqa: BLE001
        log.warning("bop 백테스트 기록 읽기 실패: %s", e)
        return None


def _read_json(p) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _run_live() -> dict:
    if not (BOP_DIR / "bopnow").exists():
        raise BopFeedError(f"bop_nowcast 폴더 없음: {BOP_DIR}")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONWARNINGS="ignore")
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=str(BOP_DIR), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=LIVE_TIMEOUT, env=env)
    except subprocess.TimeoutExpired:
        raise BopFeedError(f"bop_nowcast 계산 시간 초과({LIVE_TIMEOUT}초)") from None
    lines = [x for x in (r.stdout or "").strip().splitlines() if x.startswith("{")]
    if r.returncode != 0 or not lines:
        tail = (r.stderr or "").strip().splitlines()[-1:] or ["(출력 없음)"]
        raise BopFeedError(f"bop_nowcast 실행 실패(코드 {r.returncode}): {tail[0][:200]}")
    out = json.loads(lines[-1])
    out["seconds"] = round(time.time() - t0, 1)
    out["saved_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return out


def _from_hub() -> dict | None:
    """통합 허브 스냅샷의 요약표(억$)를 같은 형식으로 — 밴드·세부 상태 없음."""
    d = _read_json(HUB_SNAPSHOT)
    if not d or not d.get("ok") or not d.get("table"):
        return None
    cols, rows = d["table"]["columns"], d["table"]["rows"]
    months = []
    for j, c in enumerate(cols[1:], start=1):
        vals = {}
        for r in rows:
            k = HUB_LABELS.get(r[0])
            if k:
                try:
                    vals[k] = float(str(r[j]).replace(",", "")) * 100
                except ValueError:
                    pass
        rel = next((x for x in d.get("releases", []) if x.get("label", "").endswith(f"{int(c[5:7])}월 국제수지")), {})
        months.append({"month": f"{c}-01", "values": vals, "band80": {}, "release": rel.get("date", ""),
                       "known": bool(rel.get("known")), "states": {}})
    return {"asof": d.get("asof", ""), "last_bop": "", "months": months, "errors": {},
            "saved_at_utc": d.get("finished", "")}


def live(refresh: bool = False) -> tuple[dict | None, str, str]:
    """(결과, 출처 'live'|'cache'|'hub'|'', 메모).  refresh=False 면 TTL 안의 저장본을 그대로 쓴다."""
    cached = _read_json(LIVE_JSON) if LIVE_JSON.exists() else None
    if cached and not refresh:
        age = (time.time() - LIVE_JSON.stat().st_mtime) / 3600
        if age <= LIVE_TTL_HOURS:
            return cached, "cache", f"bop_nowcast 저장본 ({age:.1f}시간 전 계산)"
    try:
        out = _run_live()
        LIVE_JSON.parent.mkdir(parents=True, exist_ok=True)
        LIVE_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        return out, "live", f"bop_nowcast 실시간 계산 ({out.get('seconds', '?')}초)"
    except Exception as e:  # noqa: BLE001
        log.warning("bop_nowcast 실시간 계산 실패: %s", e)
        if cached:
            return cached, "cache", f"⚠ 실시간 계산 실패 → 저장본 사용 ({cached.get('saved_at_utc', '?')[:16]} UTC): {e}"
        hub = _from_hub()
        if hub:
            return hub, "hub", f"⚠ 실시간 계산 실패 → 통합 허브 스냅샷({hub.get('asof')}) 사용: {e}"
        return None, "", f"✖ 국제수지 나우캐스트 없음: {e}"
