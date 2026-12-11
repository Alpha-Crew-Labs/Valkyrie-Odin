"""한국예탁결제원 SEIBro — 국내 투자자 외화주식 결제(매수·매도) 금액 (USD).

국제수지 '주식(자산) · 비금융기업등(가계 포함)' 과 r≈0.98 (2015~, 회귀 기울기≈0.97) → 서학개미 흐름의 T+1 지표.
웹 화면(BIP_CNTS10012V)이 쓰는 websquare XML POST 를 그대로 호출 (키 불필요).
  GIGAN 1=일별 2=월별 · S_TYPE 1=결제 · S_TYPE2 1=주식  → AA2 매수금액, AA4 매도금액 (USD)
"""
from __future__ import annotations

import re

import pandas as pd
import requests

from ..settings import TTL_HOURS_WEB, get_logger
from . import cache, net

log = get_logger(__name__)
URL = "https://seibro.or.kr/websquare/engine/proworks/callServletService.jsp"
TASK = "ksd.safe.bip.cnts.OvsSec.process.OvsSecIsinPTask"
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/130.0 Safari/537.36",
       "Referer": "https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/ovsSec/BIP_CNTS10012V.xml",
       "Content-Type": 'application/xml; charset="UTF-8"'}
MARKETS = ("US CA BR MX AR E1 C1 CN JP HK IN SG TW TH VN ID PH AU NZ "
           "DE GB FR NL ES IT CH PT BE AT SE DK GR NO FI IE RU HU EE ZA AE IL")
NAMESPACE = "seibro"


class SeibroError(RuntimeError):
    pass


def _query(start: str, end: str, gigan: int, page: int = 2000, markets: str = MARKETS) -> pd.DataFrame:
    rows, p0, s = [], 1, requests.Session()
    while True:
        prm = dict(PG_START=p0, PG_END=p0 + page - 1, ic_start=start, ic_end=end, S_TYPE=1, S_TYPE2=1,
                   GIGAN=gigan, S_COUNTRY=markets)
        body = f'<reqParam action="getNationsSettlementList" task="{TASK}">' + "".join(
            f'<{k} value="{v}"/>' for k, v in prm.items()) + "</reqParam>"
        r = net.call(s.post, URL, data=body.encode("utf-8"), headers=HDR, timeout=(net.CONNECT_TIMEOUT, 120))
        if r.status_code != 200:
            raise SeibroError(f"SEIBro HTTP {r.status_code}")
        chunk = [dict(re.findall(r'<(\w+) value="([^"]*)"/>', m)) for m in re.findall(r"<result>(.*?)</result>", r.text, re.S)]
        rows += chunk
        if len(chunk) < page:
            break
        p0 += page
    df = pd.DataFrame(rows)
    if df.empty or "GIGAN" not in df:
        raise SeibroError("SEIBro 응답에 데이터 없음")
    for c in ("AA2", "AA4"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)
    return df


def monthly_net(start: str = "20110101", end: str | None = None) -> pd.DataFrame:
    """월별 외화주식 순매수(백만$): 컬럼 BUY, SELL, NET."""
    end = end or pd.Timestamp.today().strftime("%Y%m%d")
    df = _query(start, end, gigan=2)
    g = df.groupby("GIGAN")[["AA2", "AA4"]].sum() / 1e6
    g.index = pd.to_datetime(g.index.astype(str), format="%Y%m")
    out = pd.DataFrame({"BUY": g["AA2"], "SELL": g["AA4"]})
    out["NET"] = out["BUY"] - out["SELL"]
    return out.sort_index()


def daily_net(start: str, end: str, markets: str = MARKETS) -> pd.Series:
    """일별 외화주식 순매수(백만$, 결제일 기준). markets="US" 면 미국 주식만."""
    df = _query(start, end, gigan=1, markets=markets)
    g = df.groupby("GIGAN")[["AA2", "AA4"]].sum() / 1e6
    g.index = pd.to_datetime(g.index.astype(str), format="%Y%m%d")
    return (g["AA2"] - g["AA4"]).sort_index().rename("NET")


def retail_frame(refresh: bool = False, today=None) -> pd.DataFrame:
    """엔진 입력: index=월, NET(백만$), complete(bool), days(경과 결제일), days_total(월 영업일)."""
    today = pd.Timestamp(today or pd.Timestamp.today()).normalize()
    df = None if refresh else cache.load(NAMESPACE, "retail_frame", TTL_HOURS_WEB)
    if df is not None:
        return df
    try:
        m = monthly_net()
        cur = today.to_period("M").to_timestamp()
        m["complete"] = (m.index + pd.offsets.MonthEnd(0)) < today
        m["days"] = float("nan")
        m["days_total"] = float("nan")
        if cur in m.index:
            try:
                d = daily_net(cur.strftime("%Y%m%d"), today.strftime("%Y%m%d"))
                d = d[d.index < today]                          # 오늘 결제분은 미완성일 수 있음
                m.loc[cur, "NET"] = float(d.sum())
                # 해외주식 결제는 한국 공휴일에도 발생 → 경과·전체 모두 '평일' 수로 계산
                last = d.index.max() if len(d) else cur - pd.Timedelta(days=1)
                m.loc[cur, "days"] = float(len(pd.bdate_range(cur, last))) if len(d) else 0.0
                m.loc[cur, "days_total"] = float(len(pd.bdate_range(cur, cur + pd.offsets.MonthEnd(0))))
            except Exception as e:  # noqa: BLE001
                log.warning("SEIBro 일별 조회 실패 — 당월은 제외: %s", e)
                m = m.drop(index=cur)
        cache.save(NAMESPACE, "retail_frame", m, {"source": "SEIBro 외화주식 결제", "rows": int(len(m))})
        return m
    except Exception as e:  # noqa: BLE001
        stale = cache.load(NAMESPACE, "retail_frame", None)
        if stale is not None:
            log.warning("SEIBro 갱신 실패 → 캐시 사용: %s", e)
            net.note_stale("예탁원 외화주식 결제(SEIBro)", e, cache.read_meta(NAMESPACE, "retail_frame").get("saved_at_utc"))
            return stale
        raise SeibroError(str(e)) from None
