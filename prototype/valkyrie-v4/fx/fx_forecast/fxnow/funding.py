"""외화자금·스왑 참고 패널 — 예측 모형에는 쓰지 않는다 (2라운드 연구 T1: 방향 예측력 없음, 홀드아웃 기각).

정의 (일별, SMBS 장 마감 호가 날짜 기준)
  스왑포인트(원)       = (Bid + Offer)/2 / 100      — 선물환 − 현물환 (0.01원 단위 호가; Bid=Offer=0 은 빈 호가로 제외)
  스왑레이트(%)        = 스왑포인트 / 원/달러 종가 × 365/일수 × 100   (ACT/365, 1M 30일·3M 91일 근사)
  내외금리차(%p)       = CD91 − 미 달러 3M 금리   (FRED 90일 AA 금융 CP = LIBOR 3M 대용; 실패 시 미 국채 3M —
                         T-bill 은 위기 때 안전자산 수요로 급락해 금리차·재정거래유인을 1.5~2%p 과대 표시)
  재정거래유인(%p)     = 내외금리차 − 3M 스왑레이트
                         (+ 클수록 스왑레이트가 금리차보다 낮음 = 달러 부족 → 외국인의 스왑 연계 원화채 투자 유인 ↑.
                          2008·2020-03 같은 자금 경색 때 급등한다)
  CRS−IRS 베이시스(bp) = (CRS − IRS) × 100, 1/3/5년   (− 클수록 달러 조달 수요·경색)
원자료(raw)를 보관하고 파생값은 _derive 로 계산 → 과거 재현(upto)은 그날까지의 원자료만으로 다시 계산해 그날 라이브 화면과 같다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .keys import redact
from .settings import get_logger
from .sources import ecos, fred, smbs, treasury

log = get_logger(__name__)
DAYS = {"1M": 30, "3M": 91}
USD3M = {"cp": ("FRED RIFSPPFAAD90NB", "미 달러 3M 금융CP(AA 90일)", "금융CP 90일"),
         "tbill": ("US Treasury 3 Mo", "미 국채 3M(T-bill, CP 대체)", "T-bill 3M(대체)")}
LABEL = {
    "swap3m_pts": "3개월 스왑포인트(원)", "swap1m_pts": "1개월 스왑포인트(원)",
    "swap3m_rate": "3개월 스왑레이트(%, 연율)", "swap1m_rate": "1개월 스왑레이트(%, 연율)",
    "diff3m": "내외금리차(%p): CD91 − 미 달러 3개월", "arb3m": "차익거래 유인(%p): 내외금리차 − 스왑레이트",
    "basis1y": "CRS−IRS 베이시스 1년(bp)", "basis3y": "CRS−IRS 베이시스 3년(bp)", "basis5y": "CRS−IRS 베이시스 5년(bp)",
    "crs1y": "CRS 1Y(%)", "irs1y": "IRS 1Y(%)", "crs3y": "CRS 3Y(%)", "irs3y": "IRS 3Y(%)",
    "crs5y": "CRS 5Y(%)", "irs5y": "IRS 5Y(%)", "cd91": "CD 91일(%)", "usd3m": "미 달러 3M(%)",
}
# 지표별 '읽는 법' (값이 오를 때의 뜻)과 '높을수록 달러 조달 여건이 좋은가'
_EASE = "오를수록(덜 음수) 달러를 빌리기 쉬움"
MEANING = {
    "swap3m_pts": _EASE, "swap3m_rate": _EASE, "swap1m_rate": _EASE,
    "diff3m": "오를수록 원화 금리가 달러보다 상대적으로 높음",
    "arb3m": "오를수록 달러가 귀함 — 외국인이 달러를 빌려주고 원화채를 사는 유인이 커짐",
    "basis1y": _EASE, "basis3y": _EASE, "basis5y": _EASE,
}
HIGH_IS_EASY = {"swap3m_pts": True, "swap3m_rate": True, "swap1m_rate": True, "arb3m": False,
                "basis1y": True, "basis3y": True, "basis5y": True}


def judge(col: str, pct: float) -> str:
    """최근 3년 중 위치(백분위) → 달러 조달 여건 판단 (내외금리차는 여건 지표가 아니라 '-')."""
    if col not in HIGH_IS_EASY or not np.isfinite(pct):
        return "-"
    ease = pct if HIGH_IS_EASY[col] else 1 - pct
    return "여유" if ease >= 2 / 3 else "빠듯" if ease <= 1 / 3 else "보통"


def status_line(fu: "Funding") -> str:
    """한 줄 요약: 핵심 3개(3개월 스왑레이트·차익거래 유인·CRS 베이시스 1년)의 판단을 모아 전체 여건."""
    keys = [k for k in ("swap3m_rate", "arb3m", "basis1y") if k in fu.df and fu.df[k].notna().any()]
    if not keys:
        return ""
    js = {k: judge(k, fu.pct_rank(k)) for k in keys}
    score = sum({"여유": 1, "보통": 0, "빠듯": -1}[v] for v in js.values())
    overall = "여유" if score >= 2 else "빠듯" if score <= -2 else "보통"
    parts = " · ".join(f"{LABEL[k].split('(')[0]} {js[k]}" for k in keys)
    return f"달러 조달 여건: {overall} ({parts}, 최근 3년 중 위치 기준)"


SUMMARY_COLS = ("swap3m_pts", "swap3m_rate", "swap1m_rate", "diff3m", "arb3m", "basis1y", "basis3y", "basis5y")


@dataclass
class Funding:
    df: pd.DataFrame
    raw: dict = field(default_factory=dict)          # 원자료: SMBS 4계열 · cd91 · usd3m · spot (upto 재계산용)
    errors: dict = field(default_factory=dict)
    status: list = field(default_factory=list)
    usd_src: str = ""                                # 'cp' | 'tbill' | ''

    @property
    def ok(self) -> bool:
        return not self.df.empty

    @property
    def usd_label(self) -> str:
        return USD3M[self.usd_src][1] if self.usd_src in USD3M else "미 달러 3M(없음)"

    @property
    def usd_short(self) -> str:
        """차트 부제용 짧은 이름 (반폭 차트에서 잘리지 않게)."""
        return USD3M[self.usd_src][2] if self.usd_src in USD3M else "없음"

    def last(self, col: str) -> tuple[float, pd.Timestamp] | None:
        s = self.df[col].dropna() if col in self.df else pd.Series(dtype=float)
        return (float(s.iloc[-1]), s.index[-1]) if len(s) else None

    def upto(self, asof) -> "Funding":
        """과거 재현 — asof 까지의 원자료만으로 다시 계산 (양방향 튐 제거가 asof 이후 값을 보지 않게)."""
        t = pd.Timestamp(asof)
        raw = {k: (v.loc[:t] if v is not None else None) for k, v in self.raw.items()}
        return Funding(_derive(raw), raw, self.errors, self.status, self.usd_src)

    def pct_rank(self, col: str, years: int = 3) -> float:
        """최근 years 년 중 현재 값의 백분위 (0~1, 1 = 기간 최고)."""
        s = self.df[col].dropna() if col in self.df else pd.Series(dtype=float)
        if s.empty:
            return np.nan
        w = s.loc[s.index[-1] - pd.DateOffset(years=years):]
        return float((w < w.iloc[-1]).mean())


def _despike(s: pd.Series, floor: float = 0.3) -> pd.Series:
    """전후 이틀과 모두 크게 다른데 전후끼리는 비슷한 '튀었다 되돌아온' 점 제거 (실제 급변은 되돌아오지 않아 남는다).
    다음 날 값을 보므로 마지막 날은 판단하지 않는다 → summary_rows 가 '급변' 표시."""
    v = s.dropna()
    prev, nxt = v.shift(1), v.shift(-1)
    thr = (8 * v.diff().abs().rolling(250, min_periods=20).median()).clip(lower=floor)
    spike = ((v - prev).abs() > thr) & ((v - nxt).abs() > thr) & ((prev - nxt).abs() < thr / 3)
    return s.where(~spike.reindex(s.index, fill_value=False))


def _clean(s: pd.Series) -> pd.Series:
    """IRS 입력 오류(IRS 1Y = 0 등) 제거: 0 값 + 단발 튐. (스왑포인트·CRS 의 0·음수는 실제 값 — 2005·2008·2020)"""
    return _despike(s.where(s != 0))


def _jump(s: pd.Series, floor: float) -> bool:
    """마지막 날 변화가 평소(직전 250일 |Δ| 중앙값의 8배)보다 큰가 — 다음 날 되돌아오면 호가 오류였을 수 있다."""
    d = s.diff().abs().dropna()
    if len(d) < 21:
        return False
    return bool(d.iloc[-1] > max(8 * float(d.iloc[-251:-1].median()), floor))


def _derive(raw: dict) -> pd.DataFrame:
    parts = {k: raw[k] for k in smbs.SERIES if raw.get(k) is not None and len(raw[k])}
    if not parts:
        return pd.DataFrame()
    idx = pd.DatetimeIndex(sorted(set().union(*(p.index for p in parts.values()))))
    df = pd.DataFrame(index=idx)
    spot = raw.get("spot")
    spot = spot.dropna().reindex(idx, method="ffill", limit=3) if spot is not None and len(spot) else None
    for t in ("1M", "3M"):
        p = parts.get(f"fxswap_{t}")
        if p is not None and {"Bid", "Offer"} <= set(p.columns):
            blank = (p["Bid"] == 0) & (p["Offer"] == 0)             # 빈 호가 (진짜 0 은 Bid < 0 < Offer)
            pts = ((p["Bid"] + p["Offer"]) / 2 / 100).where(~blank).reindex(idx)
            df[f"swap{t.lower()}_pts"] = pts
            if spot is not None:
                df[f"swap{t.lower()}_rate"] = pts / spot * 365 / DAYS[t] * 100
    for k in ("cd91", "usd3m"):
        s = raw.get(k)
        if s is not None and len(s):
            df[k] = s.dropna().reindex(idx, method="ffill", limit=5)   # 표시용 — 같은 날짜 값(미국은 뉴욕 날짜)
    if {"cd91", "usd3m"} <= set(df):
        df["diff3m"] = df["cd91"] - df["usd3m"]
        if "swap3m_rate" in df:
            df["arb3m"] = df["diff3m"] - df["swap3m_rate"]
    c, i = parts.get("crs"), parts.get("irs")
    if c is not None and i is not None:
        for tenor in ("1Y", "3Y", "5Y"):
            col = f"{tenor}_Mid"
            if col in c and col in i:
                cc, ii = c[col].reindex(idx), _clean(i[col].reindex(idx))
                df[f"crs{tenor.lower()}"], df[f"irs{tenor.lower()}"] = cc, ii
                df[f"basis{tenor.lower()}"] = _despike((cc - ii) * 100, floor=15.0)   # CRS 단발 오류 → 베이시스에서 제거
    return df.dropna(how="all")


def build(usdkrw: pd.Series, refresh: bool = False) -> Funding:
    errors, raw = {}, {"spot": usdkrw}
    for name in smbs.SERIES:
        try:
            raw[name] = smbs.get(name, refresh=refresh)
        except Exception as e:  # noqa: BLE001
            errors[name] = redact(e)
    try:
        raw["cd91"] = ecos.get_series("817Y002", "010502000", "D", "20040101", refresh=refresh)
    except Exception as e:  # noqa: BLE001
        errors["cd91"] = redact(e)
    usd_src = ""
    try:
        raw["usd3m"] = fred.get("RIFSPPFAAD90NB", "2004-01-01", refresh=refresh)
        usd_src = "cp"
    except Exception as e:  # noqa: BLE001
        errors["usd3m_cp"] = redact(e)
        try:
            raw["usd3m"] = treasury.get("US3M", "2004-01-01", refresh=refresh)
            usd_src = "tbill"
        except Exception as e2:  # noqa: BLE001
            errors["usd3m"] = redact(e2)
    return Funding(_derive(raw), raw, errors, _status(raw, errors, usd_src), usd_src)


def summary_rows(fu: Funding) -> list[dict]:
    """대시보드·리포트 공용 요약표: 최근값 · 1주/1개월 변화 · 최근 3년 백분위와 그 뜻 · 마지막 날 급변 표시."""
    rows = []
    for col in SUMMARY_COLS:
        if col not in fu.df:
            continue
        s = fu.df[col].dropna()
        if s.empty:
            continue
        basis = col.startswith("basis")
        unit, d = ("bp", 0) if basis else ("", 2)

        def chg(n, s=s, d=d):
            return f"{s.iloc[-1] - s.iloc[-1 - n]:+.{d}f}" if len(s) > n else "-"
        pct = fu.pct_rank(col)
        rows.append({"지표": LABEL[col], "최근": f"{s.iloc[-1]:+.{d}f}{unit}", "기준일": f"{s.index[-1]:%Y-%m-%d}",
                     "1주 변화": chg(5), "1개월 변화": chg(21), "최근 3년 중 위치": f"{pct:.0%}",
                     "현재 판단": judge(col, pct), "읽는 법": MEANING[col],
                     "비고": "⚠ 급변(평소 변동의 8배↑) — 실제 급변 또는 호가 오류, 익일 확인"
                     if _jump(s, 15.0 if basis else 0.3) else ""})
    return rows


def _status(raw: dict, errors: dict, usd_src: str) -> list[dict]:
    """데이터 상태 표 — 실패(✖)·캐시 대체·갱신 지연(⚠)을 그대로 보여 준다."""
    smbs_last = [raw[n].index[-1] for n in smbs.SERIES if raw.get(n) is not None and len(raw[n])]
    ref = max(smbs_last) if smbs_last else pd.Timestamp.today().normalize()

    def row(name: str, src: str, s, err_key: str) -> dict:
        if s is None or not len(s):
            return {"계열": name, "출처": src, "최근": "-", "최근값": "", "상태": "✖ " + errors.get(err_key, "수집 실패")[:120]}
        st = "✔ 정상"
        lag = (ref - s.index[-1]).days
        if lag > 7:
            st = f"⚠ 최근 자료가 SMBS 보다 {lag}일 이전 — 갱신 지연"
        val = "" if isinstance(s, pd.DataFrame) else f"{float(s.iloc[-1]):,.2f}"   # SMBS 원호가(0.01원 Bid/Offer 등)는 생략
        return {"계열": name, "출처": src, "최근": f"{s.index[-1]:%Y-%m-%d}", "최근값": val, "상태": st}

    rows = []
    for n in smbs.SERIES:
        r = row(f"SMBS {n}", f"smbs.biz {smbs.SERIES[n][0]}", raw.get(n), n)
        if n in smbs.STALE and raw.get(n) is not None:
            r["상태"] = "⚠ " + smbs.STALE[n]
        rows.append(r)
    rows.append(row("CD 91일", "ECOS 817Y002/010502000", raw.get("cd91"), "cd91"))
    r = row(USD3M[usd_src][1] if usd_src in USD3M else "미 달러 3M",
            USD3M[usd_src][0] if usd_src in USD3M else "FRED RIFSPPFAAD90NB / US Treasury 3 Mo", raw.get("usd3m"), "usd3m")
    if usd_src == "tbill" and r["상태"].startswith("✔"):
        r["상태"] = "⚠ FRED CP 실패 → T-bill 대체 (위기 때 금리차·재정거래유인 과대)"
    rows.append(r)
    return rows
