"""한 번 갱신: 자료 → v11 적정환율(반감기 고르기 포함) · 검증 · 점수판 · 모멘텀 → HTML 한 파일.

2026-11-23 사용자 요청: 기존 모형 3 은 계산 · 화면에서 빼고, 두 HTML(최종 · 모멘텀)을
'환율 모니터링 대시보드_YYYYMMDD.html'(실행한 날짜) 한 파일의 1페이지 · 2페이지로 묶는다."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from . import data as D
from . import model as M
from . import news_auto
from . import pages
from . import signals as S
from .settings import OUTPUT_DIR, get_logger

log = get_logger(__name__)
WEIGHTS_CSV = OUTPUT_DIR / "가중치_v11.csv"


def out_path(day: date | None = None) -> Path:
    """outputs/환율 모니터링 대시보드_YYYYMMDD.html — 같은 날 다시 돌리면 그날 파일을 덮어쓴다."""
    return OUTPUT_DIR / f"{pages.DOC_PREFIX}_{(day or date.today()):%Y%m%d}.html"


@dataclass
class Result:
    panel: D.Panel
    half: float | None
    half_table: dict
    fit: M.Fit
    track: dict
    track_fixed: dict
    conv: dict
    conv_in: dict
    fc: dict
    score: dict
    mom: dict
    news: dict
    news_status: str = ""


def compute(refresh: bool = False, news: bool = True) -> Result:
    p = D.build(refresh)
    df = p.df
    news_status = news_auto.update(ref_level=float(df["s"].iloc[-1]), refresh=refresh, closes=p.weekly.get("usdkrw", df["s"])) if news else "뉴스: 자동 갱신 끔"
    half, table = M.pick_half(df, D.COLS)
    fit = M.fit_weekly(df, D.COLS, half=half, se=True)
    fixed = M.fixed_ols(df, D.COLS)
    s = df["s"]
    mom = {h: S.horizon(p.full if p.full is not None else df, h) for h in (5, 20)}   # 원본처럼 앞 구간(2005~)도 쓴다
    return Result(panel=p, half=half, half_table=table, fit=fit,
                  track=M.tracking(s, fit.fair),
                  track_fixed=M.tracking(s, fixed[fixed.index >= fit.fair.index[0]]),
                  conv=M.conv(s, fit.fair, oos=True), conv_in=M.conv(s, fit.fair, oos=False),
                  fc={h: M.forecast(s, fit.fair, h) for h in M.HS_FC}, score=S.scorecard(p), mom=mom,
                  news=S.load_news(df.index[-1]), news_status=news_status)


def _save_weights(R: Result) -> None:
    last = R.fit.last
    row = {"tau": last["tau"].date().isoformat(), "half": M.label(R.half), "alpha": round(last["alpha"], 4),
           "r2": round(last["r2"], 4), "neff": round(last["neff"], 1)}
    shr = M.shares(last)
    for c in D.COLS:
        row[f"b_{c}"] = round(float(last["beta"][c]), 6)
        row[f"t_{c}"] = round(float(last["t"][c]), 2)
        row[f"share_{c}"] = round(float(shr[c]), 4)
    new = pd.DataFrame([row])
    if WEIGHTS_CSV.exists():
        old = pd.read_csv(WEIGHTS_CSV, encoding="utf-8-sig")
        new = pd.concat([old[old["tau"] != row["tau"]], new])
    new.sort_values("tau").to_csv(WEIGHTS_CSV, index=False, encoding="utf-8-sig")


def summary(R: Result) -> dict:
    df, fit = R.panel.df, R.fit
    t = fit.fair.index[-1]
    w, c = R.mom[5], R.mom[20]
    return {"asof": t.date().isoformat(), "usdkrw": round(float(df["s"].iloc[-1]), 1),
            "fair": round(float(fit.fair.iloc[-1]), 1), "gap": round(float(df["s"].iloc[-1] - fit.fair.iloc[-1]), 1),
            "half": M.label(R.half), "r2": round(fit.last["r2"], 3),
            "score_total": R.score["total"], "mom_1w": round(float(w.A.iloc[-1]), 2), "mom_1m": round(float(c.C.iloc[-1]), 2),
            "conv_oos": {h: round(v["share"] * 100, 1) for h, v in R.conv.items()},
            "cw_t": {h: round(v["cw_t"], 2) for h, v in R.fc.items()}, "oos_rmse": round(R.track["out_rmse"], 1),
            "news_date": R.news["date"].date().isoformat() if R.news["date"] is not None else None,
            "news_stale": R.news["stale"], "news_status": R.news_status, "stale_sources": R.panel.stale}


def run(refresh: bool = False, news: bool = True) -> dict:
    """갱신해서 HTML 한 파일을 쓴다. 파일 이름에 실행 날짜가 들어가 날마다 따로 남는다(예전 '날짜별 보관' 이 필요 없다)."""
    R = compute(refresh, news=news)
    out = out_path()
    out.write_text(pages.dashboard(R, out.stem), encoding="utf-8")
    _save_weights(R)
    info = summary(R)
    info["output"] = str(out)
    (OUTPUT_DIR / "summary.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return info
