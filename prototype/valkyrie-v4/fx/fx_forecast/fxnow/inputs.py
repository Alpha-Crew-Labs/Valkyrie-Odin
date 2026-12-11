"""수기 입력값 — inputs/manual_inputs.json (대시보드에서 저장, CLI·리포트는 읽기만).

현재 항목: 연간 달러 순공급(usd_supply)의 가정값
  hedge         : 항목별 환헤지 비율 (0 = 전액 현물환 거래 → 그대로 반영, 0.9 = 90% 헤지 → 10%만 반영)
  ca_forecast   : 연도별 경상수지 전망(억$)과 출처·공표일 — 진행 중인 해와 다음 해에 쓴다 (과거 재현에서는 공표일 이후만)
  ytd_through   : 진행 중인 해의 금융계정 연율화 기준월 ('YYYY-MM', 비우면 최신 공표월)
  eql_annualize : 외국인 국내주식도 연율화할지 (기본 False — 상반기 리밸런싱 매도 일회성 감안, 연초~기준월 실적 그대로)
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .settings import PROJECT_DIR

INPUT_DIR = PROJECT_DIR / "inputs"
FILE = INPUT_DIR / "manual_inputs.json"

DEFAULTS: dict = {
    "usd_supply": {
        # 사용자 정의(2026-11-16): 직접투자·해외주식 헤지 0%, 해외채권 80%, 외국인 국내주식 10%, 외국인 국내채권 90%
        "hedge": {"DIA": 0.0, "DIL": 0.0, "EQA": 0.0, "DEBTA": 0.8, "EQL": 0.1, "DEBTL": 0.9},
        "ca_forecast": {
            "2026": {"value": 4500.0, "source": "한국은행 경제전망(2026-08-27)", "date": "2026-08-27"},
            "2027": {"value": 5630.0, "source": "한국금융연구원(2026-11-10)", "date": "2026-11-10"},
        },
        "ytd_through": "",
        "eql_annualize": False,
        # 다음 해(F) 내국인 해외투자(직접·주식·채권 자산): 'scale' = 경상흑자에 비례(올해 환류율 유지, 기본) | 'flat' = 올해 금액 유지
        "next_outflow": "scale",
    }
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load(path: Path | None = None) -> dict:
    p = Path(path or FILE)
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except Exception:  # noqa: BLE001 — 깨진 파일이면 기본값
        data = {}
    return _merge(DEFAULTS, data)


def save(data: dict, path: Path | None = None) -> Path:
    p = Path(path or FILE)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return p


def usd_supply(path: Path | None = None) -> dict:
    return load(path)["usd_supply"]


BOK_OUTLOOK_MONTHS = (2, 5, 8, 11)        # 한국은행 경제전망(수정경제전망) 공표 달 — 그달 하순 금통위 때 발표
BOK_OUTLOOK_DAY = 28                      # 보수적으로 28일 이후면 '이미 공표'로 본다


def latest_bok_outlook(today=None):
    """오늘 기준 이미 공표됐을 최근 한은 경제전망의 (연, 월)."""
    import pandas as pd
    t = pd.Timestamp(today or pd.Timestamp.today()).normalize()
    for back in range(0, 13):
        m = (t - pd.DateOffset(months=back))
        if m.month in BOK_OUTLOOK_MONTHS:
            pub = pd.Timestamp(m.year, m.month, BOK_OUTLOOK_DAY)
            if pub <= t:
                return pub
    return None


def forecast_warnings(cfg: dict | None = None, years=None, today=None) -> list[str]:
    """경상수지 전망 입력값이 최근 한은 경제전망보다 오래됐거나 한은 전망이 아닌 경우 알림 문구."""
    import pandas as pd
    cfg = cfg if cfg is not None else usd_supply()
    pub = latest_bok_outlook(today)
    out = []
    for y, rec in sorted((cfg.get("ca_forecast") or {}).items()):
        if years is not None and int(y) not in years:
            continue
        if not rec or rec.get("value") in (None, 0):
            continue
        d = pd.Timestamp(rec["date"]) if rec.get("date") else None
        src = str(rec.get("source", ""))
        if pub is not None and (d is None or d < pub - pd.Timedelta(days=5)):
            out.append(f"{y}년 경상수지 전망 입력값({src or '출처 미기재'}, {d:%Y-%m-%d} 기준)이 한은 {pub.month}월 경제전망({pub:%Y-%m} 공표)보다 "
                       "오래됨 — 대시보드 🌐 탭에서 갱신 필요" if d is not None else
                       f"{y}년 경상수지 전망 입력값의 공표일이 비어 있음 — 대시보드 🌐 탭에서 출처·공표일 입력 필요")
        elif "한국은행" not in src and "한은 " not in src[:4]:
            out.append(f"{y}년 경상수지 전망은 한은 전망이 아님({src}) — 한은 전망이 나오면 교체")
    return out
