"""금융투자협회 FreeSIS — 채권 장외 투자자별 거래(외국인 순매수) · 만기 일정 (키 불필요).

웹 화면이 쓰는 JSON POST(getMetaDataList.do)를 그대로 호출한다.
* 투자자별 거래현황(장외) STATBND0100000270 — 조회 기간 합계를 돌려준다(하루 = 시작일 = 종료일).
  행: 매매유형(총거래·매도·매수·순매수) × 채권종류(국채·지방채·특수채·통안증권·은행채·기타금융채·회사채·ABS·합계)
  열: TMPV3 전체 … TMPV11 외국인 … (단위: tmpV40=1억 → 억원)
  잔존기간 조건 tmpV76·tmpV92(시작 년·월) ~ tmpV77·tmpV93(끝 년·월): 잔존 개월(올림) L 에 대해 양 끝 포함.
  '00' 은 '없음' — 시작 월이 00 이면 +1개월로 읽힌다(1년0월 ~ = 13개월 ~). 네 칸 모두 00 = 조건 없음.
* 만기통계 STATBND0100000240 — 일자별 채권종류별 만기 금액(억원). 미래 일정도 나온다.
"""
from __future__ import annotations

import json
import threading
import time

import pandas as pd
import requests

from ..settings import get_logger
from . import net

log = get_logger(__name__)
URL = "https://freesis.kofia.or.kr/meta/getMetaDataList.do"
HDR = {"Content-Type": "application/json; charset=UTF-8", "User-Agent": "Mozilla/5.0",
       "Referer": "https://freesis.kofia.or.kr/stat/FreeSIS.do"}
OTC_OBJ = "STATBND0100000270BO"
MAT_OBJ = "STATBND0100000240BO"
BONDS = ("국채", "지방채", "특수채", "통안증권", "은행채", "기타금융채", "회사채", "ABS", "합계")
INVESTORS = {3: "전체", 4: "증권사간", 5: "은행", 6: "자산운용(공모)", 7: "자산운용(사모)", 8: "보험", 9: "종금·상호",
             10: "기금·공제", 11: "외국인", 12: "국가·지자체", 13: "기타법인", 14: "개인"}
MAT_COLS = {2: "국채", 3: "지방채", 4: "특수채", 5: "통안증권", 6: "은행채", 7: "기타금융채", 8: "회사채", 9: "ABS", 10: "합계"}
_lock = threading.Lock()
_last = [0.0]
GAP = 0.12                                         # 요청 간격(초) — 공개 화면 수준의 부하


class FreesisError(RuntimeError):
    pass


def _post(obj: str, cond: dict) -> list[dict]:
    net.check(URL)
    body = json.dumps({"dmSearch": {"tmpV40": "100000000", "tmpV41": "1", "OBJ_NM": obj, **cond}})
    err = ""
    for attempt in range(4):
        with _lock:
            wait = _last[0] + GAP - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.monotonic()
        try:
            r = requests.post(URL, data=body, headers=HDR, timeout=(net.CONNECT_TIMEOUT, 60))
            if r.status_code != 200:
                err = f"HTTP {r.status_code}"
            else:
                js = r.json()
                rows = js.get("ds1")
                if rows is None:
                    err = "응답에 ds1 없음"
                else:
                    return rows
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            if net.is_connection_error(e):
                net.fail(URL, e)
                break
        time.sleep(min(2 * (attempt + 1), 6))
    raise FreesisError(f"FreeSIS {obj} {cond.get('tmpV45', '')}~{cond.get('tmpV46', '')} 실패 — {err}"[:300])


def _num(v) -> float:
    try:
        return float(str(v).replace(",", "")) if v not in (None, "") else 0.0
    except ValueError:
        return 0.0


def maturity_code(lo: int | None, hi: int | None) -> dict:
    """잔존 개월 [lo, hi] (양 끝 포함, 올림 개월) → 조회 조건. lo 가 12의 배수면 서버가 lo+1 로 읽는다(그 개월은 빠짐)."""
    if lo is None and hi is None:
        return {}
    lo, hi = max(int(lo or 1), 1), int(hi if hi is not None else 1188)
    return {"tmpV76": f"{lo // 12:02d}", "tmpV92": f"{lo % 12:02d}", "tmpV77": f"{min(hi // 12, 99):02d}",
            "tmpV93": f"{hi % 12:02d}" if hi // 12 <= 99 else "00"}


def otc(start, end, lo: int | None = None, hi: int | None = None) -> pd.DataFrame:
    """[start, end] 장외 거래 합계(억원): index=(매매유형, 채권종류), columns=투자자."""
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    cond = {"tmpV1": "D", "tmpV45": f"{s:%Y%m%d}", "tmpV46": f"{e:%Y%m%d}", "tmpV67": "1", **maturity_code(lo, hi)}
    rows = _post(OTC_OBJ, cond)
    recs = [{"type": r.get("TMPV1"), "bond": r.get("TMPV2"), **{nm: _num(r.get(f"TMPV{k}")) for k, nm in INVESTORS.items()}}
            for r in rows if r.get("TMPV1")]
    if not recs:
        return pd.DataFrame(columns=list(INVESTORS.values()), index=pd.MultiIndex.from_tuples([], names=["type", "bond"]))
    return pd.DataFrame(recs).set_index(["type", "bond"])


def foreign_net(start, end, lo: int | None = None, hi: int | None = None) -> dict[str, float]:
    """외국인 순매수(억원) — 채권종류별. 거래가 없으면 빈 dict(휴장일)."""
    df = otc(start, end, lo, hi)
    if df.empty or "순매수" not in df.index.get_level_values(0):
        return {}
    return {b: float(v) for b, v in df.loc["순매수", "외국인"].items()}


def maturity(start, end) -> pd.DataFrame:
    """[start, end] 일자별 만기 금액(억원) — 채권종류별."""
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    rows = _post(MAT_OBJ, {"tmpV1": "D", "tmpV45": f"{s:%Y%m%d}", "tmpV46": f"{e:%Y%m%d}"})
    recs = []
    for r in rows:
        d = str(r.get("TMPV1") or "")
        if len(d) != 10 or not d[:4].isdigit():
            continue                                   # '합계금액' 행 제외
        recs.append({"date": pd.Timestamp(d), **{nm: _num(r.get(f"TMPV{k}")) for k, nm in MAT_COLS.items()}})
    if not recs:
        return pd.DataFrame(columns=list(MAT_COLS.values()))
    return pd.DataFrame(recs).set_index("date").sort_index()
