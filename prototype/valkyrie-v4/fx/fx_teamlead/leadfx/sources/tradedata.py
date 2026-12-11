"""관세청 수출입무역통계 (tradedata.go.kr) — 키 불필요 JSON.

* 10일 단위 잠정치 (retrieveTentativeValues.do): 월별 01~10 / 01~20 / 01~말일 수출·수입 합계, 2016-01~
  (1~10일은 11일, 1~20일은 21일, 1~말일은 익월 1일 공개. 과거 월은 최신 수정치로 갱신돼 있음)
* 월간 총괄 (retrieveTradeAll.do): 수리일 기준 월별 수출·수입 + 조업일수(fsopDcnt), 2000-01~ (확정치 ~15일)
단위: 천달러 → 백만달러로 변환해 반환.
"""
from __future__ import annotations

import time

import pandas as pd
import requests

from ..settings import TTL_HOURS_WEB, get_logger
from . import cache, net

log = get_logger(__name__)
BASE = "https://tradedata.go.kr"
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
       "Referer": BASE + "/cts/index.do", "X-Requested-With": "XMLHttpRequest", "isAjax": "true"}
NAMESPACE = "tradedata"
WINDOW = {"01~10": "d10", "01~20": "d20"}


class TradeDataError(RuntimeError):
    pass


def _post(path: str, data: dict) -> dict:
    url = BASE + path
    net.check(url)
    err = ""
    attempts = 3
    for attempt in range(attempts):
        try:
            r = requests.post(url, data=data, headers=HDR, timeout=(net.CONNECT_TIMEOUT, 60))
            if r.status_code == 200:
                js = r.json()
                if isinstance(js, dict) and "items" in js:
                    return js
                err = f"응답 형식 이상: {str(js)[:120]}"
            else:
                err = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001  (간헐적 TLS 타임아웃 → 1회 재시도, 접속 불가면 중단)
            err = f"{type(e).__name__}: {e}"
            if net.is_connection_error(e) and attempt >= 1:
                net.fail(url, e)
                break
        if attempt < attempts - 1:
            time.sleep(min(2 ** attempt, 4))
    raise TradeDataError(f"tradedata {path} 실패 — {err}")


def _num(s) -> float:
    try:
        return float(str(s).replace(",", "").strip())
    except ValueError:
        return float("nan")


def _paged(path: str, base: dict) -> list[dict]:
    rows, page = [], 1
    while True:
        js = _post(path, dict(base, selectPaging=page, showPagingLine=100, sortColumn="", sortOrder=""))
        items = js.get("items") or []
        rows += items
        if not items or len(rows) >= int(js.get("count", 0) or 0):
            break
        page += 1
    return rows


def tentative(fr: str = "201601", to: str | None = None) -> pd.DataFrame:
    """index 없는 표: month(월초), window('d10'|'d20'|'full'), exports, imports, semis(반도체 수출) (백만달러)."""
    to = to or pd.Timestamp.today().strftime("%Y%m")
    out = {}
    for imex, col in (("E", "exports"), ("I", "imports")):
        rows = _paged("/cts/hmpg/retrieveTentativeValues.do",
                      {"statsKind": "ETS_MNK_1050000A", "imexTpcd": imex, "priodKind": "MON", "priodFr": fr,
                       "priodTo": to, "priodDate": ""})
        for r in rows:
            m = pd.Timestamp(f"{r['priodMon'][:4]}-{r['priodMon'][4:6]}-01")
            win = WINDOW.get(str(r.get("priodDt", "")).strip(), "full")
            rec = out.setdefault((m, win), {})
            rec[col] = _num(r.get("itemUsdAmt00")) / 1000.0
            if imex == "E":
                rec["semis"] = _num(r.get("itemUsdAmt01")) / 1000.0        # 성질별 1순위 = 반도체
    df = pd.DataFrame([{"month": m, "window": w, **v} for (m, w), v in out.items()])
    if df.empty:
        raise TradeDataError("tradedata 잠정치 데이터 없음")
    return df.sort_values(["month", "window"]).reset_index(drop=True)


def monthly(fr: str = "200001", to: str | None = None) -> pd.DataFrame:
    """index=월: CX, CM (백만달러, 수리일 기준), workdays (관세청 조업일수)."""
    to = to or pd.Timestamp.today().strftime("%Y%m")
    rows = _paged("/cts/hmpg/retrieveTradeAll.do", {"priodKind": "MON", "priodFr": fr, "priodTo": to,
                                                    "statsBase": "acptDd", "ttwgTpcd": "1000"})
    recs = {}
    for r in rows:
        t = str(r.get("priodTitle", ""))
        if "." not in t:
            continue                                    # '총계' 행 제외
        y, mo = t.split(".")[:2]
        recs[pd.Timestamp(int(y), int(mo), 1)] = {"CX": _num(r.get("expUsdAmt")) / 1000.0,
                                                  "CM": _num(r.get("impUsdAmt")) / 1000.0,
                                                  "workdays": _num(r.get("fsopDcnt"))}
    df = pd.DataFrame.from_dict(recs, orient="index").sort_index()
    if df.empty:
        raise TradeDataError("tradedata 월간 데이터 없음")
    return df


def get_tentative(refresh: bool = False) -> pd.DataFrame:
    """캐시 이력 + 최근 3개월만 재조회해 병합 (이력 전체 재조회는 refresh 시)."""
    hist = cache.load(NAMESPACE, "tentative", None)
    fresh = None if refresh else cache.load(NAMESPACE, "tentative", TTL_HOURS_WEB)
    old_format = hist is not None and "semis" not in hist.columns      # 구버전 캐시 → 전체 재조회
    if fresh is not None and not old_format:
        return fresh
    try:
        if hist is None or refresh or old_format:
            df = tentative()
        else:
            fr = (pd.Timestamp.today() - pd.DateOffset(months=3)).strftime("%Y%m")
            new = tentative(fr)
            df = pd.concat([hist[~hist["month"].isin(new["month"].unique())], new]).sort_values(["month", "window"])
        df = df.reset_index(drop=True)
        cache.save(NAMESPACE, "tentative", df, {"source": "tradedata 10일 단위 잠정치", "rows": int(len(df))})
        return df
    except Exception as e:  # noqa: BLE001
        if hist is not None:
            log.warning("tradedata 잠정치 갱신 실패 → 캐시 사용: %s", e)
            net.note_stale("관세청 10일 잠정치(tradedata)", e, cache.read_meta(NAMESPACE, "tentative").get("saved_at_utc"))
            return hist
        raise


def get_monthly(refresh: bool = False) -> pd.DataFrame:
    df = None if refresh else cache.load(NAMESPACE, "monthly", TTL_HOURS_WEB)
    if df is not None:
        return df
    try:
        df = monthly()
        cache.save(NAMESPACE, "monthly", df, {"source": "tradedata 수출입 총괄(수리일)", "rows": int(len(df))})
        return df
    except Exception as e:  # noqa: BLE001
        stale = cache.load(NAMESPACE, "monthly", None)
        if stale is not None:
            log.warning("tradedata 월간 갱신 실패 → 캐시 사용: %s", e)
            net.note_stale("관세청 월간(tradedata)", e, cache.read_meta(NAMESPACE, "monthly").get("saved_at_utc"))
            return stale
        raise
