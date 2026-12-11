"""한국은행 ECOS Open API 클라이언트 (서울 외환시장 종가·고저가, 국고채, 외국인 순매수).

URL: https://ecos.bok.or.kr/api/StatisticSearch/{KEY}/json/kr/{시작행}/{끝행}/{통계표}/{주기}/{시작}/{끝}/{항목1}
* 디스크 캐시(namespace 'ecos') + 실패 시 오래된 캐시 폴백, 키는 모든 메시지에서 마스킹.
"""
from __future__ import annotations

import threading
import time

import pandas as pd
import requests

from ..keys import ecos_key, redact
from ..settings import TTL_HOURS_DEFAULT, get_logger
from . import cache, net

log = get_logger(__name__)
BASE = "https://ecos.bok.or.kr/api"
NAMESPACE = "ecos"
_lock = threading.Lock()
_last = [0.0]


class EcosError(RuntimeError):
    pass


def _get(svc: str, *args) -> dict:
    key = ecos_key()
    if not key:
        raise EcosError("ECOS API 키가 없습니다 — 프로그램 폴더에 'ECOS API.txt' 를 만들고 키를 한 줄로 넣으세요 "
                        "(발급: ecos.bok.or.kr 개발자센터 > 인증키 신청, 무료) 또는 환경변수 ECOS_API_KEY.")
    url = f"{BASE}/{svc}/{key}/json/kr/" + "/".join(str(a) for a in args)
    net.check(url)                                    # 이번 갱신에서 이미 접속 실패 → 즉시 캐시로
    err = ""
    attempts = 3
    for attempt in range(attempts):
        with _lock:
            wait = _last[0] + 0.25 - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.monotonic()
        try:
            r = requests.get(url, timeout=(net.CONNECT_TIMEOUT, 45), headers={"User-Agent": "Mozilla/5.0"})
            js = r.json()
            body = js.get(svc) or js.get(list(js)[0])
            if isinstance(body, dict) and "row" in body:
                return body
            res = js.get("RESULT") or (body if isinstance(body, dict) else {})
            code = str(res.get("CODE", ""))
            if code in ("INFO-200",):                  # 해당 데이터 없음
                return {"row": [], "list_total_count": 0}
            err = f"{code} {res.get('MESSAGE', '')}"
            if code.startswith("ERROR-1") or code in ("INFO-100",):   # 인증키 문제 등 → 재시도 무의미
                break
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            if net.is_connection_error(e):            # 접속 불가·시간 초과 → 재시도하지 않고 호스트 차단
                net.fail(url, e)
                break
        if attempt < attempts - 1:
            time.sleep(min(2 ** attempt, 4))
    raise EcosError(redact(f"ECOS {svc} {args[2:]} 실패 — {err}"))


def _period_to_ts(p: str, cycle: str) -> pd.Timestamp:
    if cycle == "M":
        return pd.Timestamp(int(p[:4]), int(p[4:6]), 1)
    if cycle == "D":
        return pd.Timestamp(int(p[:4]), int(p[4:6]), int(p[6:8]))
    if cycle == "Q":
        return pd.Timestamp(int(p[:4]), 3 * int(p[-1]) - 2, 1)
    return pd.Timestamp(int(p[:4]), 1, 1)


def fetch(stat: str, item: str, cycle: str = "M", start: str = "199001", end: str | None = None,
          item2: str | None = None) -> pd.Series:
    end = end or pd.Timestamp.today().strftime("%Y%m" if cycle == "M" else "%Y%m%d" if cycle == "D" else "%Y")
    args = [1, 100000, stat, cycle, start, end, item] + ([item2] if item2 else [])
    body = _get("StatisticSearch", *args)
    rows = body.get("row", [])
    vals = {}
    for r in rows:
        try:
            vals[_period_to_ts(r["TIME"], cycle)] = float(str(r["DATA_VALUE"]).replace(",", ""))
        except (ValueError, KeyError, TypeError):
            continue
    s = pd.Series(vals, dtype="float64").sort_index()
    s.name = f"{stat}:{item}"
    return s


def get_series(stat: str, item: str, cycle: str = "M", start: str = "199001", refresh: bool = False,
               max_age_hours: float = TTL_HOURS_DEFAULT, item2: str | None = None) -> pd.Series:
    key = f"{stat}_{item}_{item2 or ''}_{cycle}"
    if not refresh:
        s = cache.load_series(NAMESPACE, key, max_age_hours)
        if s is not None:
            return s
    try:
        s = fetch(stat, item, cycle, start, item2=item2)
        if s.empty:
            raise EcosError(f"ECOS {stat}/{item} 데이터 없음")
        cache.save_series(NAMESPACE, key, s, {"source": "ECOS", "stat": stat, "item": item})
        return s.rename(key)
    except Exception as e:  # noqa: BLE001
        stale = cache.load_series(NAMESPACE, key, None)
        if stale is not None:
            log.warning("ECOS %s/%s 갱신 실패 → 캐시 사용: %s", stat, item, redact(e))
            net.note_stale("ECOS", redact(e), cache.read_meta(NAMESPACE, key).get("saved_at_utc"))
            return stale
        raise EcosError(redact(e)) from None


def item_list(stat: str, refresh: bool = False) -> pd.DataFrame:
    df = None if refresh else cache.load(NAMESPACE, f"items_{stat}", 24 * 7)
    if df is None:
        body = _get("StatisticItemList", 1, 10000, stat)
        df = pd.DataFrame(body.get("row", []))
        cache.save(NAMESPACE, f"items_{stat}", df.astype(str), {"source": "ECOS item list", "stat": stat})
    return df
