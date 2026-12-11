"""두 화면 — 원본 대쉬보드_최종_v11 · 대쉬보드_모멘텀_v11 과 같은 마크업(타일 · 패널 · 표 · SVG)에 새 숫자를 채운다.

2026-11-23: 두 화면을 한 파일(환율 모니터링 대시보드_YYYYMMDD.html)의 1페이지 · 2페이지로 묶고(dashboard),
1페이지에서 기존 모형 3(타일 · 그래프 선 · 검증 문구)을 뺐다."""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from . import data as D
from . import model as M
from . import shell
from . import signals as S
from . import svg as V
from .svg import esc

TITLE_FINAL = "원/달러 적정환율 모니터 — 최종 v11"
TITLE_MOM = "원/달러 방향 시그널 v11 — 모멘텀 + LLM 뉴스"
WD = "월화수목금토일"
SPARK = 63          # 타일 스파크라인: 최근 3개월
YEAR = 252          # 차트: 최근 1년


def _tile(label: str, value: str, note: str, spark: str = "") -> str:
    return f'<div class="kt"><div class="kl">{esc(label)}</div><div class="kv">{esc(value)}</div>{spark}<div class="kn">{esc(note)}</div></div>'


def _meta(asof: pd.Timestamp, desc: str, page: str = "") -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    pg = f'<span class="box"><b>{esc(page)}</b> 페이지</span>' if page else ""
    return (f'<div class="meta">{pg}<span class="box">기준일 <b>{asof:%Y-%m-%d}</b></span><span class="box">갱신 <b>{now}</b></span>'
            f'<span class="box">{esc(desc)}</span></div>')


def _md(d: pd.Timestamp) -> str:
    return f"{d:%m/%d}({WD[d.weekday()]})"


# ── 한 파일 (1페이지 적정환율 · 2페이지 방향 시그널) ─────────────────────────
DOC_PREFIX = "환율 모니터링 대시보드"


def dashboard(R, title: str) -> str:
    mom = momentum_part(R)
    return shell.document(title, [
        {"id": "p1", "nav": "적정환율 모니터", "bar": TITLE_FINAL, "body": final_body(R)},
        {"id": "p2", "nav": "방향 시그널", "bar": mom["bar"], "body": mom["body"]},
    ])


# ── 1페이지: 적정환율 화면 ──────────────────────────────────────────────────
def final_body(R) -> str:
    df, fit = R.panel.df, R.fit
    s, f = df["s"], fit.fair
    gap = (s - f).dropna()
    t = gap.index[-1]
    sv, fv, gv = float(s.loc[t]), float(f.loc[t]), float(gap.loc[t])
    sig = float(gap.std())
    pct = float((gap < gv).mean() * 100)
    last = fit.last
    cv = R.conv
    sc = R.score
    shr = M.shares(last)

    tiles = [
        _tile("현재 USD/KRW", f"{sv:,.1f}", f"1주 전 {float(s.iloc[-6]):,.1f}", V.spark(s.iloc[-SPARK:])),
        _tile("모형 적정환율", f"{fv:,.1f}", "11개 변수 · 주간 베타", V.spark(f.iloc[-SPARK:])),
        _tile("괴리 (실제−적정)", f"{gv:+.1f}", f"{gv / fv * 100:+.2f}% · 1주 전 {float(gap.iloc[-6]):+.1f}", V.spark(gap.iloc[-SPARK:])),
        _tile("괴리 / σ", f"{gv / sig:+.2f}", f"괴리가 이보다 낮았던 날 {pct:.0f}%"),
        _tile("점수판 합계", f"{sc['total']:+d}", f"{sc['label'][1]} · 금융 {sc['fin']:+d}"),
        _tile("가중치 R²", f"{last['r2']:.2f}", f"{_md(last['tau'])} · 반감기 {M.label(R.half)} · 2007~"),
        _tile("실제가 따라온 몫", f"{cv[60]['share'] * 100:.0f}%" if 60 in cv else "–",
              "표본 외 3개월" + (f" · 1개월 {cv[20]['share'] * 100:.0f}%" if 20 in cv else "")
              + (f" · 6개월 {cv[120]['share'] * 100:.0f}%" if 120 in cv else "")),
    ]
    if gv >= 0:
        say = (f"오늘 실제 환율은 적정환율보다 <b>{gv:.1f}원 높다</b> — 원화가 지표가 설명하는 것보다 <b>약하게</b> 거래되고 있다.")
    else:
        say = (f"오늘 실제 환율은 적정환율보다 <b>{-gv:.1f}원 낮다</b> — 원화가 지표가 설명하는 것보다 <b>강하게</b> 거래되고 있다.")
    if 60 in cv:
        say += f" 표본 외에서 괴리가 생긴 뒤 3개월 동안 실제 환율이 메운 몫 {cv[60]['share'] * 100:.0f}% — 괴리는 1~3개월 시계의 되돌림 기준이다."

    # 1행: 적정 vs 실제 (최근 1년) · 가중치 비중
    yr = s.index[-YEAR:]
    lg = V.legend([("실제 (서울 15:30)", V.INK), ("적정 (v11)", V.OR)])
    ch1 = V.lines(760, 260, yr, [
        {"vals": s.reindex(yr).to_numpy(), "color": V.INK, "width": 2},
        {"vals": f.reindex(yr).to_numpy(), "color": V.OR, "width": 2, "dash": "6 4"}], target=3)
    cols = V.DONUT[:len(shr)]
    top = shr.index[0]
    dn = V.donut(list(zip(shr.to_numpy(), cols)), f"{shr.iloc[0] * 100:.0f}%", f"{D.SHORT[top]} 비중")
    dl = V.legend([(f"{D.SHORT[c]} {v * 100:.1f}%", col) for (c, v), col in zip(shr.items(), cols)])
    row1 = (f'<div class="grid"><section class="pn c8"><h3>적정환율과 실제환율 — 최근 1년</h3>{lg}{ch1}</section>'
            f'<section class="pn c4"><h3>가중치 비중 — {_md(last["tau"])} 추정</h3>{dn}{dl}</section></div>')

    # 2행: 괴리 추이 · 1주 기여
    ch2 = V.area(760, 240, gap.index, gap.to_numpy(), sig, xkind="year", width=1.2, target=5)
    parts, tot = M.week_contrib(df, fit)
    rows = [("가중치 변경" if k == "_w" else D.SHORT[k], float(v), f"{v:+.1f}") for k, v in parts.items()]
    row2 = ('<div class="grid"><section class="pn c8"><h3>괴리 추이 (2010~, 원) — 주황 = 원화가 지표보다 약함, 파랑 = 강함, 점선 ±1σ</h3>'
            f'{ch2}</section><section class="pn c4"><h3>1주간 적정환율 변화의 기여 (원)</h3>{V.hbars(rows)}'
            f'<div class="note">합계 = 적정환율 1주 변화 {tot:+.1f}원. 가중치 변경 = 금요일 베타 교체 효과.</div></section></div>')

    # 3행: 점수판 · 표본 외 검증
    trs = []
    for i, (lab, val, chg, sg) in enumerate(sc["items"], 1):
        cls, txt = S.sig_cell(sg)
        trs.append(f'<tr><td class="c">{i}</td><td>{esc(lab)}</td><td class="n">{esc(val)}</td><td class="n">{esc(chg)}</td>'
                   f'<td class="c {cls}">{txt}</td></tr>')
    tcls, ttxt = sc["label"]
    trs.append(f'<tr class="sum"><td></td><td colspan="3">합계 (6개)</td><td class="c {tcls}">{sc["total"]:+d} {ttxt}</td></tr>')
    table = ('<table><thead><tr><th>#</th><th>지표</th><th>현재값</th><th>변동</th><th>신호</th></tr></thead><tbody>'
             + "".join(trs) + "</tbody></table>")
    sc_note = ('+1 원화 약세 · −1 강세. 합계 ≥ +2 약세 우위, ≤ −2 강세 우위. 신호 = 변동이 최근 1년 주간 변동 표준편차의 '
               '0.5배를 넘을 때 그 방향(순수출은 직전 발표 대비 증가분 부호).')
    T, FC, Tf = R.track, R.fc, R.track_fixed
    bars = [(lab, FC[h]["ratio"], f"{FC[h]['ratio']:.2f}") for lab, h in (("1주 뒤", 5), ("1개월 뒤", 20), ("3개월 뒤", 60)) if h in FC]
    below = [lab.replace(" 뒤", "") for lab, v, _ in bars if v < 1]
    if len(below) == len(bars):
        verdict = "세 기간 모두 1 미만"
    elif below:
        verdict = "1 미만: " + "·".join(below)
    else:
        verdict = "세 기간 모두 1 이상이면 괴리는 위치 기준으로만 쓴다"
    cw = " · ".join(f"{lab} {FC[h]['cw_t']:+.2f}" for lab, h in (("1주", 5), ("1개월", 20), ("3개월", 60)) if h in FC)
    oos_note = (f"방향: 괴리로 예측한 오차 ÷ ‘변화 없음’ 오차. 1 미만이어야 쓸모 — {verdict}. Clark-West t {cw} (1.65 넘으면 5% 유의). "
                f"2022년까지 계수를 고정하면 평균 괴리 {Tf['out_mean']:+.0f}원.")
    row3 = (f'<div class="grid"><section class="pn c7"><h3>선행지표 점수판</h3>{table}<div class="note">{esc(sc_note)}</div></section>'
            f'<section class="pn c5"><h3>표본 외 검증 (2023~, {T["n_out"]}일)</h3>'
            f'<div class="note" style="margin:0 0 4px;text-align:center">위치: 괴리 RMSE {T["in_rmse"]:.0f}원 → {T["out_rmse"]:.0f}원 · '
            f'20일 변화 상관 {T["chg_corr"]:.2f}</div>'
            + V.ref_bars(bars, 440, 128, 76.0, 70, 1.0, 218.6, "1.0 = 변화 없음과 같음")
            + f'<div class="note">{oos_note}</div></section></div>')

    foot = ('<div class="note">적정환율 = 11개 변수(한-미 2년 금리차·달러인덱스·외국인 채권·개인 미국주식·외국인 주식·'
            '<b>코스피/S&amp;P500 12주 수익률 스프레드(최근 20영업일 평균)</b>·<b>관세청 순수출 12개월 합의 직전 발표 대비 증가분(10일 속보 포함)</b>·'
            '<b>외국인 채권·개인 미국주식·외국인 주식 순매수의 3개월 대비 증가율</b>·<b>누적 해외투자(직접+증권) − 누적 경상수지'
            f'(2000~, 국제수지 그달 말+40일)</b>) × 매주 금요일 2007년부터 전 기간을 반감기 {esc(M.label(R.half))} 지수가중으로 다시 추정한 베타. '
            '순수출은 매월 1일 확정·11일·21일 10일 속보로 갱신. 모형 추정치이며 방향 전망이 아니다. '
            '원본 설계 데일리정리팀 · 공개 자료로 매주 자동 갱신.</div>')
    return (_meta(t, "최종_v11 · v9 + 누적 해외투자 − 누적 경상수지 · 2007년~ 표본 · 표본 외 2023~ · 반감기 가중 · 자동 갱신판", "1 / 2")
            + '<div class="tiles">' + "".join(tiles) + "</div>" + f'<div class="say">{say}</div>' + row1 + row2 + row3 + foot)


# ── 2페이지: 방향 시그널(모멘텀) 화면 ───────────────────────────────────────
def momentum_part(R) -> dict:
    """2페이지의 머리 막대 제목(bar)과 본문(body)."""
    df = R.panel.df
    w, c = R.mom[5], R.mom[20]
    nw = R.news
    a_now, c_now = float(w.A.iloc[-1]), float(c.C.iloc[-1])
    g1, g2 = S.grade(a_now, w.thr["A"]), S.grade(c_now, c.thr["C"])
    cls1, txt1 = S.combined(g1 + nw["w"])
    cls2, txt2 = S.combined(g2 + nw["m"])
    gap = float(df["s"].iloc[-1] - R.fit.fair.iloc[-1])

    def alt(label, cls, txt, note):
        return (f'<div class="kt alt"><div class="kl" style="color:var(--sub)">{esc(label)}</div><div class="kv sig {cls}">{esc(txt)}</div>'
                f'<div class="kn" style="color:var(--sub)">{esc(note)}</div></div>')

    auto = bool(nw.get("auto"))                         # 자동 분류(규칙)면 'LLM' 이라 부르지 않는다
    lab = "뉴스" if auto else "LLM 뉴스"
    src_name = {"google": "구글 뉴스", "naver": "네이버 뉴스"}.get(nw.get("source"), "")
    if nw["missing"]:
        news_note = "입력 없음 · 0 으로 계산"
    elif nw["stale"]:
        news_note = f"{nw['date']:%Y-%m-%d} · 오래돼 0 으로 계산"
    else:
        news_note = f"1주 / 1개월 · {nw['date']:%Y-%m-%d}"
    tiles = [
        alt("향후 1주", cls1, txt1, f"정량 {S.grade_text(g1)} + 뉴스 {S.news_text(nw['w'])}"),
        alt("향후 1개월", cls2, txt2, f"정량 {S.grade_text(g2)} + 뉴스 {S.news_text(nw['m'])}"),
        _tile("1주 정량 점수", f"{a_now:+.2f}", f"6개 지표 모멘텀 · {w.pct['A']:.0f} 백분위", V.spark(w.A.iloc[-SPARK:])),
        _tile("1개월 정량 점수", f"{c_now:+.2f}", f"환율 자기 모멘텀 · {c.pct['C']:.0f} 백분위", V.spark(c.C.iloc[-SPARK:])),
        _tile(f"{lab} 기울기", f"{nw['w']:+d} / {nw['m']:+d}", news_note),
        _tile("v11 괴리 (위치)", f"{gap:+.1f}", f"적정 {float(R.fit.fair.iloc[-1]):,.1f}원 · 참고"),
    ]
    say = (f"▲ 원화약세 = 환율이 오를 쪽, ▼ 원화강세 = 내릴 쪽. 종합 = 정량(−2~+2) + {lab}(−1~+1). "
           f"표본 외(2023~) 방향 적중률은 1주 약 <b>{w.hit['A']:.0f}%</b>, 1개월 약 <b>{c.hit['C']:.0f}%</b> — 참고 신호다.")

    yr = df.index[-YEAR:]
    fx = V.lines(760, 190, yr, [{"vals": df["s"].reindex(yr).to_numpy(), "color": V.INK, "width": 2}], target=2)
    sc1 = V.area(760, 170, yr, w.A.reindex(yr).to_numpy(), w.thr["A"][0], fmt=V.fmt_signed1, width=1.3)
    names = {"x1": "금리차", "x2": "달러인덱스", "x3": "외국인채권", "x4": "개인 미국주식", "x5": "외국인주식", "nx12": "순수출"}
    rows = [(names[k], float(v), f"{v:+.2f}") for k, v in w.contrib.items()]
    row1 = ('<div class="grid"><section class="pn c8"><h3>원/달러와 1주 정량 점수 — 최근 1년</h3>' + fx
            + '<div class="note" style="text-align:center">1주 점수 — 주황(위) 원화약세 쪽, 파랑(아래) 강세 쪽, 점선 = ‘강’ 기준</div>'
            + sc1 + '</section><section class="pn c4"><h3>1주 점수의 팩터별 기여</h3>'
            + V.hbars(rows, step=30, bar_h=18)
            + f'<div class="note">기여 = 최근 5일 변화 z × 표본 안 부호 ÷ 6. 합 {a_now:+.2f} = 1주 점수. 주황 약세 쪽, 파랑 강세 쪽.</div></section></div>')

    sc2 = V.area(580, 230, yr, c.C.reindex(yr).to_numpy(), c.thr["C"][0], fmt=V.fmt_signed1, width=1.3)
    hits = [("1주 6개 지표", w.hit["A"]), ("1주 환율 모멘텀", w.hit["C"]), ("1개월 6개 지표", c.hit["A"]), ("1개월 환율 모멘텀", c.hit["C"])]
    hb = V.ref_bars([(n, v, f"{v:.1f}") for n, v in hits], 560, 162, 124.0, 118, 50.0, 270.0, "50% = 동전 던지기")
    beat = [n for (n, v), up in zip(hits, (w.hit["up"], w.hit["up"], c.hit["up"], c.hit["up"])) if v > up]
    hit_note = (f"‘늘 상승’이라 찍을 때 1주 {w.hit['up']:.1f}% · 1개월 {c.hit['up']:.1f}%. 이를 넘은 것: "
                + ("·".join(beat) if beat else "없음") + ". 시그널은 원본대로 1주 = 6개 지표, 1개월 = 환율 모멘텀.")
    row2 = ('<div class="grid"><section class="pn c6"><h3>1개월 정량 점수 — 환율 자기 모멘텀</h3>' + sc2 + "</section>"
            '<section class="pn c6"><h3>표본 외 방향 적중률 (%, 2023~)</h3>' + hb + f'<div class="note">{esc(hit_note)}</div></section></div>')

    items = nw["items"]
    ups = sum(1 for it in items if it.get("dir") == "up")
    downs = sum(1 for it in items if it.get("dir") == "down")
    trs = []
    for it in items:
        up = it.get("dir") == "up"
        link = f'<a href="{esc(it["url"])}">출처</a>' if it.get("url") else ""
        trs.append(f'<tr><td class="c {"up" if up else "down"}">{"▲ 약세" if up else "▼ 강세"}</td><td>{esc(it.get("text", ""))}</td>'
                   f'<td class="c">{link}</td></tr>')
    if nw["missing"]:
        head = f"{lab} — 입력 없음 (기울기 0 으로 계산)"
    else:
        head = (f"{lab} — {nw['date']:%Y-%m-%d} 정리" + (f" ({src_name} · 자동 분류)" if auto else "")
                + (" (오래됨 · 기울기 0 으로 계산)" if nw["stale"] else ""))
    table = ('<table><thead><tr><th>방향</th><th>내용</th><th>출처</th></tr></thead><tbody>' + "".join(trs) + "</tbody></table>") if trs else ""
    rng = f'<div class="note">{esc(nw["range"])}</div>' if nw["range"] else '<div class="note">inputs/news.json 을 고치면 다음 갱신 때 반영된다.</div>'
    dn = V.donut([(ups, V.OR), (downs, V.BLUE)] if ups + downs else [(1, "#B0B0B0")], f"{ups} : {downs}", "약세 : 강세 건수")
    row3 = (f'<div class="grid"><section class="pn c8"><h3>{esc(head)}</h3>{table}{rng}</section>'
            f'<section class="pn c4"><h3>뉴스 근거의 방향</h3>{dn}'
            + V.legend([("▲ 원화약세 근거", V.OR), ("▼ 원화강세 근거", V.BLUE)])
            + f'<div class="note" style="text-align:center">{lab} 기울기: 1주 {S.news_text(nw["w"])} · 1개월 {S.news_text(nw["m"])}</div></section></div>')
    if auto:
        news_rule = (f"뉴스 = {src_name} 기사 제목을 단어 규칙으로 약세/강세 분류(LLM 판단 아님). "
                     "기울기 1주 = 최근 7일 전망·수급 기사 합이 ±2 이상, 1개월 = 최근 14일 합이 ±3 이상일 때 그 방향.")
    else:
        news_rule = "뉴스 기울기는 LLM 판단(inputs/news.json)."
    foot = ('<div class="note">정량 = 6개 지표(1주)·환율(1개월)의 최근 변화 ÷ 최근 1년 같은 변화의 표준편차. 방향은 2022년까지의 상관 부호로만 정했다. '
            f'‘강’ 기준 = 2022년까지 |점수| 상위 20%, ‘약’ = 상위 50%. {esc(news_rule)} '
            '원본 설계 데일리정리팀 · 공개 자료로 매주 자동 갱신.</div>')
    body = (_meta(df.index[-1], f"최종_v11 · 6개 지표(관세청 순수출, 코스피/S&P 제외) 모멘텀 + {lab} · 자동 갱신판", "2 / 2")
            + '<div class="tiles">' + "".join(tiles) + "</div>" + f'<div class="say">{say}</div>' + row1 + row2 + row3 + foot)
    return {"bar": TITLE_MOM if not auto else TITLE_MOM.replace("LLM 뉴스", "뉴스"), "body": body}
