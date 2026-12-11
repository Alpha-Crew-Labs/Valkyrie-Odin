"""서울외국환중개(SMBS) 공개 차트 XML (키 없음) — 외환스왑 포인트 1M/3M, KRW CRS·IRS 1/3/5년.

URL: http://www.smbs.biz/Exchange/{FxSwap|CRS|IRS}_xml.jsp?arr_value=[1M_|3M_]YYYY-MM-DD_YYYY-MM-DD  (FusionCharts XML, EUC-KR)
* 서울 영업일 기준 장 마감 호가 (다음 날 아침 무렵 반영). 스왑 포인트는 0.01원 단위 Bid/Offer → 원 단위 Mid 로 변환.
* 캐시(namespace 'smbs'): 처음엔 5년 단위로 전 이력(2004~/2008~), 이후엔 최근 30일만 받아 이어 붙인다.
* 공식 API 가 아닌 웹 화면용 엔드포인트 — 실패하면 캐시로 폴백하고 '데이터 상태'에 표시 (예측 모형에는 쓰지 않는다).
"""
from __future__ import annotations

import re
import time

import pandas as pd
import requests

from ..settings import get_logger
from . import cache, net

log = get_logger(__name__)
NAMESPACE = "smbs"
BASE = "http://www.smbs.biz/Exchange/"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0 Safari/537.36"}
TTL_HOURS = 6
PAUSE = 1.5
# name: (page, referer, prefix, 첫 해)
SERIES = {
    "fxswap_1M": ("FxSwap_xml.jsp", "FxSwap.jsp", "1M_", 2004),
    "fxswap_3M": ("FxSwap_xml.jsp", "FxSwap.jsp", "3M_", 2004),
    "crs": ("CRS_xml.jsp", "CRS.jsp", "", 2008),
    "irs": ("IRS_xml.jsp", "IRS.jsp", "", 2008),
}


STALE: dict[str, str] = {}          # 갱신 실패로 캐시를 쓴 계열 → 메시지 ('데이터 상태' 표시용, 성공하면 지움)


class SmbsError(RuntimeError):
    pass


def parse_fusion(xml: str) -> pd.DataFrame:
    """FusionCharts XML → DataFrame (index 날짜, 열 = seriesName)."""
    labels = re.findall(r"<category\s+label='([^']*)'", xml)
    if not labels:
        return pd.DataFrame()
    out = {}
    for m in re.finditer(r"<dataset[^>]*seriesName='([^']*)'[^>]*>(.*?)</dataset>", xml, flags=re.S):
        vals = re.findall(r"<set\s+value='([^']*)'", m.group(2))
        if len(vals) != len(labels):
            raise SmbsError(f"{m.group(1)}: 값 {len(vals)}개 vs 날짜 {len(labels)}개")
        out[m.group(1)] = pd.to_numeric(pd.Series(vals), errors="coerce").to_numpy()
    idx = []
    for lab in labels:
        p = lab.split(".")
        idx.append(pd.Timestamp(int(p[0]) + (2000 if len(p[0]) == 2 else 0), int(p[1]), int(p[2])))
    df = pd.DataFrame(out, index=pd.DatetimeIndex(idx, name="date"))
    return df[~df.index.duplicated(keep="last")].sort_index()


def _range(name: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    page, referer, prefix, _ = SERIES[name]
    url = f"{BASE}{page}?arr_value={prefix}{start:%Y-%m-%d}_{end:%Y-%m-%d}"
    net.check(url)
    try:
        r = requests.get(url, headers=UA | {"Referer": BASE + referer}, timeout=(net.CONNECT_TIMEOUT, 60))
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        net.fail(url, e)
        raise SmbsError(f"SMBS {name} 실패 — {type(e).__name__}: {e}") from None
    return parse_fusion(r.content.decode("euc-kr", errors="ignore"))


def fetch(name: str, have: pd.DataFrame | None = None) -> pd.DataFrame:
    today = pd.Timestamp.today().normalize()
    if have is not None and len(have):
        new = _range(name, have.index[-1] - pd.Timedelta(days=30), today)
        if new.empty:          # 30일 겹침 창엔 이미 아는 날이 있다 → 빈 응답 = 실패(점검 페이지·차단 등). 캐시 TTL 을 늘리지 않는다
            raise SmbsError(f"SMBS {name} 최근 30일 빈 응답 (점검·차단 가능)")
        df = pd.concat([have, new])
    else:
        parts = []
        for y0 in range(SERIES[name][3], today.year + 1, 5):
            parts.append(_range(name, pd.Timestamp(y0, 1, 1), min(pd.Timestamp(y0 + 4, 12, 31), today)))
            time.sleep(PAUSE)
        df = pd.concat(parts)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    if df.empty:
        raise SmbsError(f"SMBS {name} 빈 응답")
    return df


def get(name: str, refresh: bool = False) -> pd.DataFrame:
    if not refresh:
        df = cache.load(NAMESPACE, name, TTL_HOURS)
        if df is not None:
            return df
    have = cache.load(NAMESPACE, name, None)
    try:
        df = fetch(name, have)
        cache.save(NAMESPACE, name, df, {"source": "SMBS", "series": name})
        STALE.pop(name, None)
        return df
    except Exception as e:  # noqa: BLE001
        if have is not None:
            log.warning("SMBS %s 갱신 실패 → 캐시 사용: %s", name, e)
            saved = cache.read_meta(NAMESPACE, name).get("saved_at_utc")
            net.note_stale("SMBS", e, saved)
            STALE[name] = f"갱신 실패 → 캐시 사용 (저장 {(saved or '?')[:16].replace('T', ' ')} UTC) — {str(e)[:100]}"
            return have
        raise SmbsError(str(e)) from None
