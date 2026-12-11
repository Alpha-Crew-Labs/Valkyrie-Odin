"""데이터 카탈로그 — 어떤 계열을 어디서 받고, 서울 15:30 종가 시점에 언제 알려지는가.

timing
  'kr'     : 서울 장중 확정 (같은 날 t 사용) — 원/달러 종가, KOSPI, 국고채, 외국인 순매수
  'global' : 뉴욕/런던 마감 (서울 종가 이후) → t 일에는 전일(t-1) 값까지만 안다
"""
from __future__ import annotations

# key: (source, code, timing, 한글 이름)
SERIES: dict[str, tuple[str, str, str, str]] = {
    "USDKRW": ("ecos", "731Y003/0000003", "kr", "원/달러 종가(15:30)"),
    "KRW_OPEN": ("ecos", "731Y003/0000002", "kr", "원/달러 시가"),
    "KRW_HIGH": ("ecos", "731Y003/0000005", "kr", "원/달러 고가"),
    "KRW_LOW": ("ecos", "731Y003/0000004", "kr", "원/달러 저가"),
    "KR3Y": ("ecos", "817Y002/010200000", "kr", "국고채 3년"),
    "KR10Y": ("ecos", "817Y002/010210000", "kr", "국고채 10년"),
    "KOSPI": ("ecos", "802Y001/0001000", "kr", "KOSPI"),
    "FNB_KOSPI": ("ecos", "802Y001/0030000", "kr", "외국인 순매수 KOSPI(억원)"),
    "FNB_KOSDAQ": ("ecos", "802Y001/0113000", "kr", "외국인 순매수 KOSDAQ(억원)"),
    "DXY": ("yahoo", "DX-Y.NYB", "global", "달러인덱스(DXY)"),
    "CNY": ("yahoo", "CNY=X", "global", "달러/위안"),
    "JPY": ("yahoo", "JPY=X", "global", "달러/엔"),
    "TWD": ("yahoo", "TWD=X", "global", "달러/대만달러"),
    "SOX": ("yahoo", "^SOX", "global", "필라델피아 반도체"),
    "SPX": ("yahoo", "^GSPC", "global", "S&P500"),
    "VIX": ("yahoo", "^VIX", "global", "VIX"),
    "BRENT": ("yahoo", "BZ=F", "global", "브렌트유"),
    "KRW_OFF": ("yahoo", "KRW=X", "global", "원/달러 Yahoo 시세(참고)"),   # 과거 막대 ≈ 그날 서울 시가 무렵 — 역외 야간 호가 아님, 모형 미사용
    "US2Y": ("treasury", "DGS2", "global", "미 국채 2년"),      # 재무부 CSV, 실패 시 FRED DGS2
    "US10Y": ("treasury", "DGS10", "global", "미 국채 10년"),
}

LABEL = {k: v[3] for k, v in SERIES.items()} | {
    "SPREAD": "한미 금리차(미2Y−국3Y)", "FNB": "외국인 순매수(억$)", "FNB20": "외국인 20일 누적(억$)",
    "STFV": "적정가(STFV)", "MIS": "괴리(실제−적정)",
}
UNIT = {"USDKRW": "원", "DXY": "pt", "CNY": "위안", "JPY": "엔", "TWD": "TWD", "KOSPI": "pt", "SOX": "pt",
        "VIX": "pt", "BRENT": "$", "SPREAD": "%p", "US2Y": "%", "KR3Y": "%"}
