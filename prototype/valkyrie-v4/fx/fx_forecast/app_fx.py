"""KOREA FX FORECAST TERMINAL — 달러/원 환율 방향·밴드 전망 대시보드.

실행: C:\\ProgramData\\anaconda3\\python.exe -m streamlit run app_fx.py --server.port 8505
규칙: 실데이터만 · 실패 결과는 캐시하지 않음 · 키는 화면에 표시하지 않음
"""
import dataclasses
import datetime
import hashlib
import sys
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def _code_version() -> str:
    """fxnow 코드 지문(파일 내용 md5) — fxnow/__init__._fingerprint 와 같은 계산. 서버가 떠 있는 동안 코드가 바뀌면
    옛 모듈과 캐시된 객체를 버린다. Streamlit 은 앱 파일만 매번 다시 읽는다 — `from fxnow import X` 는 패키지에 남은
    옛 모듈을 돌려받고, st.cache_resource 에 남은 옛 객체에는 새 필드·함수가 없다 (2026-10-23 fx 'funding'·'yahoo_anchor' 오류).
    내용 기준이라 파일 시각만 바뀐 재저장으로는 다시 계산하지 않는다."""
    h = hashlib.md5()
    for f in sorted((APP_DIR / "fxnow").rglob("*.py")):
        try:
            data = f.read_bytes()
        except OSError:
            continue
        h.update(str(f.relative_to(APP_DIR)).encode())
        h.update(data)
    return h.hexdigest()


# 핫리로드 가드 — 상태는 다시 실행되지 않는 sys 에 둔다 (Streamlit 파일 감시가 fxnow 모듈을 먼저 지워도 남도록).
# 판단·정리·import 를 한 잠금 안에서 → 여러 세션이 동시에 지우고 import 하다 KeyError 나지 않는다.
_GUARD = sys.__dict__.setdefault("_fxnow_hot_reload", {"lock": threading.Lock(), "cache_ver": None})
with _GUARD["lock"]:
    CODE_VER = _code_version()
    _pkg = sys.modules.get("fxnow")
    if _pkg is not None and getattr(_pkg, "_code_ver", None) != CODE_VER:   # 옛 모듈 (import 시점 지문과 다름)
        for _name in [m for m in list(sys.modules) if m == "fxnow" or m.startswith("fxnow.")]:
            sys.modules.pop(_name, None)
    if _GUARD["cache_ver"] != CODE_VER:          # 캐시가 다른 코드 버전에서 채워짐 (Streamlit 이 모듈을 먼저 지운 경우 포함)
        st.cache_resource.clear()
        st.cache_data.clear()
        _GUARD["cache_ver"] = CODE_VER
    from fxnow import backtest as BT  # noqa: E402
    from fxnow import charts as C  # noqa: E402
    from fxnow import dataset as D  # noqa: E402
    from fxnow import engine as E  # noqa: E402
    from fxnow import export  # noqa: E402
    from fxnow import features as Fe  # noqa: E402
    from fxnow import fundamentals as Fd  # noqa: E402
    from fxnow import funding as Fu  # noqa: E402
    from fxnow import howto as HT  # noqa: E402
    from fxnow import inputs as I  # noqa: E402
    from fxnow import narrative as N  # noqa: E402
    from fxnow.keys import key_status, redact  # noqa: E402

st.set_page_config(page_title="KOREA FX FORECAST", page_icon="💱", layout="wide", initial_sidebar_state="expanded")
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600;800&display=swap');
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css');
html, body, [class*="css"] { font-family: 'JetBrains Mono', monospace; }
.stApp { background: radial-gradient(circle at 50% 10%, #0d1322 0%, #020408 100%); color: #e2e8f0; }
.hud-card { background: rgba(15,23,42,.75); backdrop-filter: blur(12px); border: 1px solid rgba(255,255,255,.1);
            border-radius: 10px; padding: 12px 8px; text-align: center; min-height: 124px; transition: all .3s; }
.hud-card:hover { transform: scale(1.02) translateY(-2px); box-shadow: 0 0 18px rgba(6,182,212,.5); }
.hud-title { font-size: .66rem; color: #64748b; font-weight: 800; letter-spacing: 1px; }
.hud-value { font-size: 1.40rem; font-weight: 900; margin: 2px 0; color: #e2e8f0; }
.hud-sub { font-size: .68rem; font-weight: 700; color: #94a3b8; }
</style>""", unsafe_allow_html=True)


# ── 캐시 계층: 새로고침 버튼을 누른 그 한 번만 refresh=True (밑줄 인자는 캐시 키 제외) ──────────
@st.cache_resource(ttl=3600, show_spinner="ECOS·재무부·Yahoo 데이터 수집/로드 중 ...")
def _dataset(token: int, code_ver: str, _refresh: bool = False):
    return D.build(refresh=_refresh)


@st.cache_resource(ttl=6 * 3600, show_spinner="표본외 백테스트(2010~) 계산 중 … 처음 한 번 약 20초")
def _backtest(token: int, bt_token: int, code_ver: str, _force: bool = False):
    return BT.ensure(_dataset(token, code_ver), force=_force)


@st.cache_resource(ttl=3600, show_spinner="전망 계산 중 ...")
def _forecast(token: int, bt_token: int, asof: str | None, code_ver: str):
    return E.forecast(_dataset(token, code_ver), asof=asof, bt=_backtest(token, bt_token, code_ver))


@st.cache_resource(ttl=3600, show_spinner="서울외국환중개 스왑·CRS·IRS 로드 중 ...")
def _funding(token: int, code_ver: str, _refresh: bool = False):
    return Fu.build(_dataset(token, code_ver).daily["USDKRW"], refresh=_refresh)


@st.cache_resource(ttl=3600, show_spinner="국제수지 나우캐스트(bop_nowcast)·BIS 실효환율 로드 중 … 국제수지 계산이 오래됐으면 약 1분")
def _fundamentals(token: int, code_ver: str, asof: str | None, _refresh: bool = False):
    d = _dataset(token, code_ver).daily["USDKRW"]
    t = d.loc[:pd.Timestamp(asof)].dropna().index[-1] if asof else None
    return Fd.build(d, refresh=_refresh, asof=t)


@st.cache_resource(ttl=3600, show_spinner="엑셀·리포트 파일 준비 중 ...")
def _exports(token: int, bt_token: int, asof: str | None, code_ver: str, has_funding: bool, has_fund: bool, _fc):
    """다운로드 파일은 (데이터·백테스트·기준일·코드 버전·참고 패널 유무)가 같으면 다시 만들지 않는다 — 위젯 조작마다 약 4초 절약."""
    return export.to_excel_bytes(_fc), export.to_html(_fc).encode("utf-8")


def show(fig):
    """차트는 라이트 토큰으로 만들어지고 대시보드(다크)에서는 다크 토큰으로 바꿔 그린다. 아래에 '해석 방법'."""
    st.plotly_chart(C.themed(fig, "dark"), width="stretch", config={"displaylogo": False})
    lines = HT.for_title(C.split_title(fig)[0])
    if lines:
        with st.expander("해석 방법"):
            st.markdown("\n".join(f"- {esc(x)}" for x in lines))


def how(key: str):
    lines = HT.TEXT.get(key, [])
    if lines:
        with st.expander("해석 방법"):
            st.markdown("\n".join(f"- {esc(x)}" for x in lines))


def hud(col, title, value, sub):
    col.markdown(f'<div class="hud-card"><div class="hud-title">{title}</div><div class="hud-value">{value}</div>'
                 f'<div class="hud-sub">{sub}</div></div>', unsafe_allow_html=True)


def esc(text: str) -> str:
    return str(text).replace("~", r"\~").replace("$", r"\$")


ss = st.session_state
ss.setdefault("token", 0)
ss.setdefault("bt_token", 0)

# ── 사이드바 ─────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 💱 KOREA FX FORECAST")
    st.caption("달러/원 방향·밴드 전망 · 서울 15:30 종가 기준")
    refresh = st.button("🔄 데이터 새로고침", width="stretch")
    if refresh:
        ss.token += 1
    force_bt = st.button("🧪 백테스트 재계산", width="stretch")
    if force_bt:
        ss.bt_token += 1
    replay = st.checkbox("과거 시점 재현", help="그날 서울 종가까지의 자료만으로 전망 (백테스트 표는 전체 기간)")
    asof = None
    if replay:
        asof = str(st.date_input("기준일", value=datetime.date.today() - datetime.timedelta(days=90),
                                 min_value=datetime.date(2012, 1, 2), max_value=datetime.date.today()))
    ks = key_status()
    st.caption("API 키: " + " · ".join(f"{k} {'✔' if v else '✖'}" for k, v in ks.items()) + " (Yahoo·재무부는 키 불필요)")

try:
    _dataset(ss.token, CODE_VER, _refresh=refresh)
    if force_bt:
        _backtest(ss.token, ss.bt_token, CODE_VER, _force=True)
    fc = _forecast(ss.token, ss.bt_token, asof, CODE_VER)
except Exception as e:  # noqa: BLE001
    st.error(f"데이터/전망 실패: {redact(e)}")
    st.stop()
try:                                            # 참고 패널 — 실패해도 전망 화면은 그대로
    _fu = _funding(ss.token, CODE_VER, _refresh=refresh)
    fc = dataclasses.replace(fc, funding=_fu.upto(fc.asof) if asof else _fu)
except Exception as e:  # noqa: BLE001
    st.sidebar.warning(f"외화자금 패널 실패: {redact(e)}")
try:                                            # 국제수지·REER 참고 패널 — 실패해도 전망 화면은 그대로
    fc = dataclasses.replace(fc, fundamentals=_fundamentals(ss.token, CODE_VER, asof, _refresh=refresh))
except Exception as e:  # noqa: BLE001
    st.sidebar.warning(f"국제수지·REER 패널 실패: {redact(e)}")

with st.sidebar:
    st.divider()
    _xlsx, _html = _exports(ss.token, ss.bt_token, asof, CODE_VER, fc.funding is not None, fc.fundamentals is not None, fc)
    st.download_button("📊 엑셀 다운로드", _xlsx, f"usdkrw_forecast_{fc.asof:%Y%m%d}.xlsx",
                       width="stretch")
    st.download_button("📝 HTML 리포트 다운로드", _html,
                       f"usdkrw_forecast_report_{fc.asof:%Y%m%d}.html", mime="text/html", width="stretch")
    if fc.errors:
        st.warning("수집 실패: " + ", ".join(fc.errors))

# ── 헤더 + HUD ───────────────────────────────────────────────────────────────
st.markdown(f"### 💱 달러/원 환율 전망 — 기준 {fc.asof:%Y-%m-%d} 서울 종가"
            + (" · <span style='color:#fbbf24'>과거 재현</span>" if asof else ""), unsafe_allow_html=True)
px = fc.daily["USDKRW"].dropna()
cols = st.columns(6)
hud(cols[0], "원/달러 종가", f"{fc.spot:,.1f}", f"전일 {px.iloc[-1] - px.iloc[-2]:+.1f}원 · 52주 {fc.ctx['pos52']:.0%} 위치")
for col, h in zip(cols[1:4], (5, 20, 60)):
    r, c = fc.table.loc[h], fc.calibs[h]
    hud(col, f"{E.HORIZONS[h]} {N.arrow(r.prob_up, c.k)} 상승 {r.prob_up:.0%} · 50% 범위", f"{r['q0.25']:,.0f}~{r['q0.75']:,.0f}",
        f"80% {r['q0.1']:,.0f}~{r['q0.9']:,.0f} · 중앙 {r['q0.5']:,.0f}<br>{N.direction_word(r.prob_up, c.k)}")
sf = fc.sf
hud(cols[4], "단기 적정가(STFV)", f"{sf.fv.iloc[-1]:,.0f}", f"괴리 {sf.mis.iloc[-1] * 100:+.1f}% ({sf.mis_z.iloc[-1]:+.1f}σ)")
hud(cols[5], "변동성 (연율)", f"{np.sqrt(fc.hvar[20].iloc[-1] / 20 * 250):.1f}%",
    f"실현 1개월 {fc.ctx['vol20']:.1f}% · 1년 {fc.ctx['vol250']:.1f}%")

tabs = st.tabs(["🎯 전망 요약", "🧭 방향 신호", "⚖️ 적정가·요인", "🌐 국제수지·REER", "🧪 시나리오·확률", "✅ 백테스트",
                "💵 외화자금(달러 조달)", "🗂 데이터"])

with tabs[0]:
    st.markdown("\n".join(f"- {esc(x)}" for x in N.key_points(fc)))
    show(C.range_ladder(fc))
    st.dataframe(N.horizon_table(fc), hide_index=True, width="stretch")
    how("horizon")
    if fc.bt:
        st.markdown("#### 전망 근거")
        st.markdown("\n".join(f"- {esc(x)}" for x in N.basis_points(fc)))
        bt_ = N.basis_table(fc)
        st.dataframe(bt_.style.format({"신호 z": "{:+.2f}", "1개월 기여": "{:+.2f}", "3개월 기여": "{:+.2f}"}, na_rep="-"),
                     hide_index=True, width="stretch")
        how("basis")
    show(C.fan_chart(fc))
    c1, c2 = st.columns(2)
    with c1:
        show(C.candles(fc))
    with c2:
        show(C.vol_chart(fc))

with tabs[1]:
    c1, c2 = st.columns([1.1, 1])
    with c1:
        show(C.signal_chart(fc))
    with c2:
        st.markdown("**신호 · 시계별 가중치**")
        st.dataframe(N.signal_table(fc), hide_index=True, width="stretch")
        st.caption("부호는 경제적 사전 가정으로 고정(학습 안 함). 확률 변환만 최근 8년 표본외 보정 — 최근 8년에 신호가 "
                   "반대로 작동했으면 '판단 보류(50%)'.")
        cal = pd.DataFrame([{"시계": E.HORIZONS[h], "점수": f"{fc.table.loc[h, 'score']:+.2f}", "로지스틱 k": f"{c.k:.2f}",
                             "기대 z 기울기 b": f"{c.b:.2f}", "보정 표본": c.n} for h, c in fc.calibs.items()])
        st.dataframe(cal, hide_index=True, width="stretch")
    h_sel = st.radio("점수 이력 시계", [5, 20, 60], index=1, format_func=lambda h: E.HORIZONS[h], horizontal=True)
    c1, c2 = st.columns([1, 1.3])
    with c1:
        show(C.contrib_chart(fc, h_sel))
    with c2:
        show(C.score_history(fc, h_sel))

with tabs[2]:
    show(C.stfv_chart(fc))
    c1, c2 = st.columns([1.2, 1])
    with c1:
        days = st.select_slider("요인 분해 기간(영업일)", [5, 10, 20, 60, 120], value=20)
        show(C.attribution_chart(fc, days))
    with c2:
        b = sf.betas.dropna().iloc[-1]
        bt_tbl = pd.DataFrame({"드라이버": [Fe.STFV_DRIVERS[i] for i in range(len(Fe.STFV_DRIVERS))],
                               "계수": [f"{b[k]:+.2f}" for k in Fe.STFV_DRIVERS],
                               "해석": ["로그 탄력성 (DXY 1%↑ → 원/달러 β%)", "로그 탄력성", "로그 탄력성", "금리차 1%p → 원/달러 β×100%",
                                      "로그 탄력성"]})
        st.markdown("**현재 계수 (롤링 2년)**")
        st.dataframe(bt_tbl, hide_index=True, width="stretch")
        st.caption(f"R² {sf.r2.dropna().iloc[-1]:.2f} · 괴리 반감기 약 {sf.half_life:.0f}영업일. 계수는 다중공선성으로 "
                   "흔들릴 수 있어 개별 부호보다 합계(적정가)를 본다.")

with tabs[3]:
    fd = fc.fundamentals
    if fd is None:
        st.info("국제수지·REER 데이터를 불러오지 못했습니다 (BIS·ECOS·bop_nowcast).")
    else:
        cols = st.columns(4)
        if fd.ok_reer:
            n = fd.reer_now
            hud(cols[0], "실질실효환율 REER (BIS)", f"{n['level']:.1f}",
                f"{(n['neer_date'] if n.get('extended') else n['month']):%m-%d} 추정 · 10년 평균 {n['mean10']:.1f}")
            hud(cols[1], "REER 괴리 (10년)", f"{n['dev_pct']:+.1f}%",
                f"{n['gap']:+.1f}σ · 10년 중 하위 {n['pct10']:.0%}<br>평균 회귀 시 약 {n['neutral']:,.0f}원")
        w = fd.window(3) if fd.ok_bop else {}
        if w:
            hud(cols[2], "국제수지 편차 (3개월)", f"{w['GAP']:+,.0f}억$",
                f"경상 {w['CA']:+,.0f} − 주식 순유출 {w['EQ_NET']:,.0f}<br>2005년 이후 상위 {1 - w['gap_ratio_pct']:.0%}")
            m = fd.bop.index[-1]
            hud(cols[3], f"경상수지 {m:%Y-%m}", f"{fd.bop.loc[m, 'CA'] / 100:+,.0f}억$",
                f"{fd.bop.loc[m, 'status']} · {esc(fd.bop_meta.get('note', ''))[:40]}")
        st.markdown("\n".join(f"- {esc(x)}" for x in N.fundamentals_points(fd)))
        c1, c2 = st.columns(2)
        with c1:
            show(C.reer_chart(fd))
        with c2:
            show(C.bop_flow_chart(fd, 36))
        if fd.ok_bop:
            b = fd.bop.iloc[-24:].copy()
            num = [c for c in ("CA", "GOODS", "SERV", "PRIM", "SEC", "EQA", "EQL", "EQ_NET", "GAP", "CA_lo", "CA_hi") if c in b]
            b[num] = b[num].astype(float) / 100
            b.index = b.index.strftime("%Y-%m")
            st.markdown("**월별 국제수지 (억$, 최근 24개월 — 공표 + 나우캐스트)**")
            st.dataframe(b[["status"] + num].rename(columns={k: v for k, v in Fd.LABEL.items()} | {"status": "상태"})
                         .style.format({c: "{:+,.1f}" for c in [Fd.LABEL.get(k, k) for k in num]}, na_rep="-"),
                         width="stretch")
        if fd.ok_supply:
            st.markdown("#### 연간 달러 순공급(환헤지 반영)과 원화가치 변화")
            for w in (fd.supply_meta or {}).get("warnings", []):
                st.warning(esc(w))          # '억$ … 억$' 가 짝을 이루면 Streamlit 이 수식으로 렌더링해 글자가 깨진다
            st.markdown("\n".join(f"- {esc(x)}" for x in N.supply_points(fc)))
            show(C.usd_supply_chart(fd, fc))
            st.caption(esc(N.supply_assumptions(fd)))
            if not fd.supply_m.empty:
                show(C.usd_supply_monthly_chart(fd))
            sc = fd.supply_meta.get("scenarios")
            if sc is not None and len(sc):
                st.markdown(f"**{fd.supply_meta['next_year']}F 시나리오** (한 가지 가정씩 바꿔 본 값, 억$)")
                st.dataframe(sc.style.format({"순공급": "{:+,.0f}", "기본 대비": "{:+,.0f}"}), hide_index=True, width="stretch")
            stab = export.supply_frame(fd)
            st.dataframe(stab.style.format({c: "{:+,.0f}" for c in stab.columns if c not in ("구분", "연말 원/달러")
                                            and not c.startswith("원화가치")}
                                           | {"연말 원/달러": "{:,.1f}", "원화가치 변화(전년 말 대비 %)": "{:+.1f}%",
                                              "원화가치 변화(연평균 %)": "{:+.1f}%"}, na_rep="-"), width="stretch")
            with st.expander("✍️ 연간 수급 가정값 수정 (경상수지 전망·환헤지 비율·연율화 기준월)"):
                cfg = I.load()
                us = cfg["usd_supply"]
                cy, ny = fd.supply_meta["cur_year"], fd.supply_meta["next_year"]
                c1, c2 = st.columns(2)
                new_fc = {}
                for col, y in ((c1, cy), (c2, ny)):
                    rec = (us.get("ca_forecast") or {}).get(str(y), {})
                    v = col.number_input(f"{y}년 경상수지 전망(억$)", value=float(rec.get("value") or 0.0), step=50.0,
                                         format="%.0f", key=f"ca_{y}", help="0 = 전망 없음 → 실적 연율화(올해) · 올해 추정치 유지(다음 해)")
                    src = col.text_input(f"{y}년 출처", value=str(rec.get("source", "")), key=f"src_{y}")
                    dt = col.text_input(f"{y}년 전망 공표일 (YYYY-MM-DD)", value=str(rec.get("date", "")), key=f"dt_{y}",
                                        help="과거 시점 재현 때 이 날짜 이전에는 쓰지 않는다")
                    new_fc[str(y)] = {"value": v if v else None, "source": src, "date": dt}
                h = us.get("hedge", {})
                hc = st.columns(5)
                hed = {}
                for i, (k, lab) in enumerate((("DEBTA", "해외채권"), ("EQL", "외국인 국내주식"), ("DEBTL", "외국인 국내채권"),
                                              ("EQA", "해외주식"), ("DIA", "직접투자(자산·부채)"))):
                    hed[k] = hc[i].number_input(f"{lab} 헤지비율", 0.0, 1.0, float(h.get(k, 0.0)), 0.05, key=f"h_{k}")
                hed["DIL"] = hed["DIA"]
                c3, c4, c5 = st.columns(3)
                pin = c3.text_input("연율화 기준월 (YYYY-MM, 비우면 최신 공표월)", value=str(us.get("ytd_through", "")), key="ytd_pin")
                eqa = c4.checkbox("외국인 국내주식도 연율화", value=bool(us.get("eql_annualize", False)), key="eql_ann")
                modes = {"scale": "경상흑자에 비례(올해 환류율 유지)", "flat": "올해 금액 유지"}
                nmode = c5.selectbox("다음 해 내국인 해외투자 가정", list(modes), format_func=modes.get,
                                     index=0 if us.get("next_outflow", "scale") == "scale" else 1, key="next_out")
                if st.button("💾 가정값 저장", disabled=bool(asof)):
                    us["ca_forecast"] = (us.get("ca_forecast") or {}) | new_fc
                    us["hedge"] = (us.get("hedge") or {}) | hed
                    us["ytd_through"], us["eql_annualize"], us["next_outflow"] = pin.strip(), eqa, nmode
                    I.save(cfg)
                    _fundamentals.clear()
                    _exports.clear()
                    st.success("저장했습니다 — 다시 계산합니다.")
                    st.rerun()
                st.caption("저장 위치: inputs/manual_inputs.json (CLI·HTML 리포트도 같은 값을 읽는다). 한은 경제전망(2·5·8·11월)이 나오면 "
                           "경상수지 전망을 바꿔 주세요.")
        st.caption("방향 확률에는 넣지 않는 맥락 지표 — research/T4(2026-11-16): bop_nowcast 의사-실시간 나우캐스트로 만든 경상수지 비율·"
                   "편차(경상−주식 순유출)·주식 순유출과 BIS REER 10년/5년 괴리(월·일 연장·비선형) 8개 변형 모두 2010~2022 선택 구간에서 "
                   "보정 확률(AUC)을 개선하지 못함. REER = BIS broad(64개국, CPI 기준, 2020=100, ↑ 원화 강세), 최근 월을 일별 NEER 로 연장. "
                   "평균 회귀 원/달러 = 원화가 모든 통화에 고르게 움직인다는 단순 가정. 국제수지 나우캐스트 = ../bop_nowcast(포트 8504) "
                   "결과를 별도 프로세스로 받아 3시간 캐시.")

with tabs[4]:
    if fc.dxy is None:
        try:
            from fxnow import dxy as Dx
            fc = dataclasses.replace(fc, dxy=Dx.build(fc))
        except Exception as e:  # noqa: BLE001
            st.caption(f"달러인덱스 패널 실패: {redact(e)}")
    if fc.dxy is not None:
        st.markdown("#### 달러인덱스(DXY) 범위 전망 → 원/달러 영향 (참고)")
        c1, c2 = st.columns([1.4, 1])
        with c1:
            show(C.dxy_chart(fc.dxy))
        with c2:
            t = fc.dxy.table
            st.dataframe(pd.DataFrame({
                "시계": t["label"], "DXY 50%": [f"{a:.1f}~{b:.1f}" for a, b in zip(t["q0.25"], t["q0.75"])],
                "DXY 80%": [f"{a:.1f}~{b:.1f}" for a, b in zip(t["q0.1"], t["q0.9"])],
                "원/달러(DXY 하단)": (t["krw_lo"] - t["krw_base"]).round(0), "원/달러(DXY 상단)": (t["krw_hi"] - t["krw_base"]).round(0),
                "표본외 적중 50%/80%": [f"{a:.0%}/{b:.0%}" for a, b in zip(fc.dxy.coverage["50%"], fc.dxy.coverage["80%"])]}),
                hide_index=True, width="stretch")
            st.caption("원/달러 열 = DXY 가 80% 범위 하단·상단일 때 기준(드라이버 불변) 대비 변화(원), 현재 STFV 계수 사용. "
                       "방향 확률에는 넣지 않는 참고 패널.")
        st.divider()
    st.markdown("#### 표준 시나리오 → 1개월 조건부 원/달러")
    sct = N.scenario_table(fc)
    st.dataframe(sct.style.format({"조건부 원/달러": "{:,.1f}", "현재 대비": "{:+,.1f}", "드라이버 효과": "{:+,.1f}",
                                   "80% 하단": "{:,.0f}", "80% 상단": "{:,.0f}"}), hide_index=True, width="stretch")
    st.caption("드라이버 효과 = 시나리오 − 기준(드라이버 그대로, 괴리만 감쇠). KOSPI·한미 금리차는 롤링 2년 계수 부호가 해마다 바뀌어 "
               "표준 시나리오에서 제외 — 아래 입력란에서 직접 넣을 수 있다.")
    st.markdown("#### 드라이버 시나리오 → 원/달러 (조건부 전망)")
    last = sf.X.dropna().iloc[-1]
    cur = {"DXY": float(np.exp(last["DXY"])), "CNY": float(np.exp(last["CNY"])), "KOSPI": float(np.exp(last["KOSPI"])),
           "SPREAD": float(last["SPREAD"]), "VIX": float(np.exp(last["VIX"]))}
    c = st.columns(6)
    tg = {
        "DXY": c[0].number_input("DXY", value=round(cur["DXY"], 2), step=0.5, format="%.2f"),
        "CNY": c[1].number_input("달러/위안", value=round(cur["CNY"], 2), step=0.01, format="%.2f"),
        "KOSPI": c[2].number_input("KOSPI", value=round(cur["KOSPI"], 0), step=50.0, format="%.0f"),
        "SPREAD": c[3].number_input("한미 금리차 %p (미2Y−국3Y)", value=round(cur["SPREAD"], 2), step=0.05, format="%.2f"),
        "VIX": c[4].number_input("VIX", value=round(cur["VIX"], 1), step=1.0, format="%.1f"),
    }
    hs = c[5].selectbox("시계", [5, 20, 60], index=1, format_func=lambda h: E.HORIZONS[h])
    sc = E.scenario(fc, tg, hs)
    m = st.columns(4)
    hud(m[0], "시나리오 원/달러", f"{sc['level']:,.1f}", f"현재 대비 {sc['level'] - fc.spot:+.1f}원")
    hud(m[1], "시나리오 적정가", f"{sc['fv']:,.1f}", f"괴리 {sc['mis_now_pct']:+.1f}% → {sc['mis_h_pct']:+.1f}% (반감기 감쇠)")
    hud(m[2], "80% 범위 (드라이버 확정 시)", f"{sc['band80'][0]:,.0f}~{sc['band80'][1]:,.0f}",
        f"남는 괴리 변동 σ {sc['resid_sd_pct']:.1f}%")
    contrib = " · ".join(f"{k} {v:+.2f}%" for k, v in sc["contrib_pct"].items() if abs(v) > 1e-9) or "변화 없음"
    hud(m[3], "드라이버 기여", "", esc(contrib))
    st.caption("조건부 전망 = 드라이버 가정이 맞을 때의 원/달러. 현재 롤링 2년 계수 × 드라이버 변화 + 현재 괴리의 AR(1) 감쇠.")
    st.divider()
    st.markdown(f"#### 장중 재앵커 — {fc.fan_dates[1]:%m-%d} 종가 밴드 (시가·현재가 기준)")
    ya = E.yahoo_anchor(fc)                      # 기준일 다음 영업일까지의 Yahoo 시세만 (과거 재현 시 미래 값 차단)
    rem_default = 1.0 if asof else max(0.05, round(E.session_remaining(pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None)), 2))
    # 위젯 값은 기준일이 바뀔 때만 다시 채운다 (시계 기반 기본값이 사용자의 입력을 덮어쓰지 않게)
    if ss.get("ia_asof") != str(fc.asof):
        ss["ia_asof"] = str(fc.asof)
        ss["ia_anchor"] = round(ya[0], 1) if ya else None
        ss["ia_rem"] = rem_default
    c1, c2, c3 = st.columns([1, 1, 2])
    anchor = c1.number_input("기준가 (시가 또는 현재가, 원)", min_value=1.0, step=0.5, format="%.1f", key="ia_anchor",
                             help="09:00 서울 시가를 넣었을 때만 검증됨. 기본값 = Yahoo 참고 시세(최대 약 2시간 지연 가능)")
    rem = c2.slider("남은 장중 비율", 0.05, 1.0, step=0.05, key="ia_rem",
                    help="09:00 시가 = 1.0 (검증된 지점). 장중 값은 '분산 ∝ 남은 시간' 근사 — 검증 안 됨")
    if c2.button("현재 시각으로", disabled=bool(asof)):
        ss["ia_rem"] = rem_default
        st.rerun()
    nb = fc.table.loc[1]
    if anchor is None:
        c3.info("기준가가 없습니다 — 서울 시가나 현재가를 입력하면 오늘 종가 밴드를 다시 계산합니다. "
                f"(전일 종가 기준 80%: {nb['q0.1']:,.1f} ~ {nb['q0.9']:,.1f})")
    else:
        ib = E.intraday_band(fc, anchor, rem)
        with c3:
            st.dataframe(pd.DataFrame({
                "기준": [f"재앵커 ({anchor:,.1f})", f"전일 종가 ({fc.spot:,.1f})"],
                "50%": [f"{ib[0.25]:,.1f} ~ {ib[0.75]:,.1f}", f"{nb['q0.25']:,.1f} ~ {nb['q0.75']:,.1f}"],
                "80%": [f"{ib[0.10]:,.1f} ~ {ib[0.90]:,.1f}", f"{nb['q0.1']:,.1f} ~ {nb['q0.9']:,.1f}"],
                "95%": [f"{ib[0.025]:,.1f} ~ {ib[0.975]:,.1f}", f"{nb['q0.025']:,.1f} ~ {nb['q0.975']:,.1f}"]}),
                hide_index=True, width="stretch")
        st.caption(f"검증은 09:00 서울 시가를 기준가로, 남은 비율 1.0 일 때만 — 2023~ 홀드아웃 80% 폭 19.8→13.5원(−32%), "
                   f"기준가 오차 −28%, 80% 적중 78%(전일 종가 기준 81%), 95% 적중 95%. 장중 현재가·남은 비율 1 미만은 근사(검증 안 됨). "
                   f"Yahoo 참고 시세를 기준가로 쓰면 80% 적중이 약 75%로 낮다. 지금 80% 폭 {ib[0.9] - ib[0.1]:.1f}원 vs 전일 종가 기준 "
                   f"{nb['q0.9'] - nb['q0.1']:.1f}원 (시가→종가 분산 = 하루의 {fc.oc_ratio:.0%}). "
                   "중심 = 기준가: 시가 이후 방향 신호는 연구에서 시험했지만 예측력이 없었다.")
    st.divider()
    st.markdown("#### 레벨 확률 계산기")
    c1, c2 = st.columns([1, 2])
    with c1:
        hp = st.selectbox("시계 ", list(E.HORIZONS), index=2, format_func=lambda h: E.HORIZONS[h])
        lv = st.number_input("레벨 (원)", value=float(round(fc.spot / 10) * 10 + 30), step=10.0, format="%.1f")
        pa = E.prob_above(fc, hp, lv)
        st.metric(f"{E.HORIZONS[hp]} 뒤 종가 > {lv:,.0f}원", f"{pa:.1%}", help="종가 기준(장중 터치 확률은 이보다 높다)")
    with c2:
        grid = np.arange(round(fc.spot / 10) * 10 - 100, round(fc.spot / 10) * 10 + 110, 10)
        tbl = pd.DataFrame({"레벨": [f"{g:,.0f}" for g in grid]}
                           | {E.HORIZONS[h]: [f"{E.prob_above(fc, h, g):.0%}" for g in grid] for h in (5, 20, 60)})
        st.markdown("**레벨 상회 확률표 (종가 기준)**")
        st.dataframe(tbl, hide_index=True, width="stretch", height=420)

with tabs[5]:
    if fc.bt:
        s = fc.bt["summary"]
        st.markdown("**표본외 성과 (2010~, 매월 그때까지 자료로만 보정)**")
        st.dataframe(s.style.format({c: "{:.1%}" for c in s.columns if "적중" in c or "비중" in c}
                                    | {c: "{:.2f}" for c in ("AUC", "IC", "Brier", "Brier(50%)")}
                                    | {c: "{:,.1f}" for c in s.columns if "원" in c}), width="stretch")
        st.caption("적중률은 판단 보류(50%) 날 제외 · 확신 = 확률이 50%에서 ±5%p 이상 · MAE 랜덤워크 = '현재값 유지' 예측. "
                   "밴드 적중은 실제가 구간 안에 든 비율(80%·95%면 잘 보정된 것).")
        rt = N.recent_track(fc, 20)
        if not rt.empty:
            st.markdown("**최근 1개월 전망 성적표** (매월 첫 영업일에 냈을 전망 — 현재 모형 표본외 재현)")
            st.dataframe(rt.drop(columns=["완료"]).style.format({"당시 종가": "{:,.1f}", "상승확률": "{:.0%}", "중앙": "{:,.0f}",
                                                               "80% 하단": "{:,.0f}", "80% 상단": "{:,.0f}", "실제": "{:,.1f}",
                                                               "작성일": "{:%Y-%m-%d}", "실현일": "{:%Y-%m-%d}"}, na_rep="보류"),
                         hide_index=True, width="stretch")
        hb = st.radio("밴드 검증 시계", [1, 5, 20, 60], index=2, format_func=lambda h: E.HORIZONS[h], horizontal=True)
        show(C.bt_band_chart(fc, hb))
        show(C.bt_rolling_hit(fc))
        show(C.calib_drift(fc))
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**연도별**")
            st.dataframe(fc.bt["by_year"].style.format("{:.0%}", na_rep="보류"), width="stretch")
        with c2:
            st.markdown("**신호별 예측력 (IC · 연도별 같은 부호 비율)**")
            st.dataframe(fc.bt["signal_ic"].style.format({c: ("{:+.2f}" if c.startswith("IC") else "{:.0%}")
                                                          for c in fc.bt["signal_ic"].columns[1:]}),
                         hide_index=True, width="stretch")
    else:
        st.info("백테스트 없음")

with tabs[6]:
    fu = fc.funding
    if fu is None or not fu.ok:
        st.info("외화자금 데이터를 불러오지 못했습니다 (서울외국환중개 웹 엔드포인트).")
    else:
        st.markdown(f"**{Fu.status_line(fu)}** — 참고 지표(환율 예측에는 미사용)")
        cols = st.columns(5)
        for col, key, title, unit, d in ((cols[0], "swap3m_pts", "3개월 스왑포인트", "원", 2),
                                         (cols[1], "swap3m_rate", "3개월 스왑레이트", "%", 2),
                                         (cols[2], "arb3m", "차익거래 유인", "%p", 2),
                                         (cols[3], "basis1y", "CRS−IRS 베이시스 1년", "bp", 0),
                                         (cols[4], "basis5y", "CRS−IRS 베이시스 5년", "bp", 0)):
            v = fu.last(key)
            if v:
                pct = fu.pct_rank(key)
                hud(col, title, f"{v[0]:+.{d}f}{unit}", f"{v[1]:%m-%d} · 3년 중 {pct:.0%} 위치 · {Fu.judge(key, pct)}")
        c1, c2 = st.columns(2)
        with c1:
            show(C.funding_rates(fu))
        with c2:
            show(C.funding_basis(fu))
        st.dataframe(pd.DataFrame(Fu.summary_rows(fu)), hide_index=True, width="stretch")
        how("funding_table")
        st.caption("읽는 법 — 스왑포인트 = 선물환 − 현물환 · 스왑레이트 = 스왑포인트를 현물환 대비 연율로 환산한 달러 차입 비용(더 음수 = 달러가 귀함) · "
                   "내외금리차 = CD91 − 미 달러 3개월 · 차익거래 유인 = 내외금리차 − 스왑레이트(오를수록 달러 부족, 2008·2020 경색 때 급등) · "
                   "CRS−IRS 베이시스 = 통화스왑 − 금리스왑(더 음수 = 장기 달러 조달이 어려움) · 최근 3년 중 위치 100% = 3년 최고, "
                   "현재 판단 = 그 위치를 달러 조달 여건(여유·보통·빠듯)으로 바꾼 것. "
                   f"출처: 서울외국환중개 장 마감 호가, CD91(ECOS), 미 달러 3개월 = {esc(fu.usd_label)}. 환율 방향 예측력은 검증에서 확인되지 않아 "
                   "여건 점검용으로만 본다. '급변' = 마지막 날 호가가 평소의 8배 넘게 움직임(호가 오류 가능, 다음 날 확인).")

with tabs[7]:
    show(C.drivers_grid(fc))
    st.markdown("**데이터 상태**")
    st.dataframe(pd.DataFrame(list(fc.status) + (list(fc.funding.status) if fc.funding is not None else [])
                              + (list(fc.fundamentals.status) if fc.fundamentals is not None else [])),
                 hide_index=True, width="stretch")
    with st.expander("방법론 · 한계"):
        st.markdown(esc(export.METHOD).replace("\n", "  \n"))
    with st.expander("고도화 연구 기록 (2026-10-22 · 2026-11-16)"):
        st.markdown(esc(export.RESEARCH).replace("\n", "  \n"))
