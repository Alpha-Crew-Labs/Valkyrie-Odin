"""오프라인 테스트 (합성 데이터 — 네트워크 없음).  실행: python -m pytest tests -q"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fxnow import backtest as BT  # noqa: E402
from fxnow import dataset as D  # noqa: E402
from fxnow import engine as E  # noqa: E402
from fxnow import export  # noqa: E402
from fxnow import features as Fe  # noqa: E402
from fxnow import narrative as N  # noqa: E402
from fxnow import vol as V  # noqa: E402


def _synthetic(n=3200, seed=1) -> D.Dataset:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2008-01-01", periods=n)

    def rw(s0, sd):
        return s0 * np.exp(np.cumsum(rng.normal(0, sd, n)))
    dxy, cny, kospi, vix = rw(95, 0.004), rw(6.8, 0.002), rw(2000, 0.01), np.clip(rw(18, 0.05), 9, 80)
    spread = np.cumsum(rng.normal(0, 0.02, n))
    krw = 1100 * (dxy / 95) ** 0.7 * (cny / 6.8) ** 1.5 * np.exp(rng.normal(0, 0.004, n).cumsum() * 0.3)
    daily = pd.DataFrame({"USDKRW": krw, "KRW_OPEN": krw * (1 + rng.normal(0, 0.001, n)),
                          "KRW_HIGH": krw * 1.004, "KRW_LOW": krw * 0.996, "DXY": dxy, "CNY": cny, "KOSPI": kospi,
                          "SPX": rw(1500, 0.01), "SOX": rw(500, 0.015), "VIX": vix, "SPREAD": spread,
                          "US2Y": 2 + spread, "KR3Y": 2.0 + 0 * spread, "FNB": rng.normal(0, 5, n),
                          "KRW_OFF": krw}, index=idx)
    raw = {"KRW_OFF": daily["KRW_OFF"]}
    return D.Dataset(daily=daily, raw=raw)


@pytest.fixture(scope="module")
def ds():
    return _synthetic()


@pytest.fixture(scope="module")
def fc(ds):
    bt = BT._pack(BT.run(ds.daily, start="2014-01-01"), ds)
    return E.forecast(ds, bt=bt)


def test_garch_filter_matches_loop():
    x = np.random.default_rng(0).standard_normal(400)
    w, a, b = 0.02, 0.08, 0.9
    s = [x.var()]
    for v in x:
        s.append(w + a * v * v + b * s[-1])
    assert np.allclose(V._garch_var(x, w, a, b, x.var()), s)


def test_garch_fit_recovers_persistence():
    rng = np.random.default_rng(3)
    w, a, b = 0.02, 0.07, 0.9
    s2, x = w / (1 - a - b), []
    for _ in range(6000):
        e = rng.standard_normal() * np.sqrt(s2)
        x.append(e)
        s2 = w + a * e * e + b * s2
    fw, fa, fb = V.fit_garch(np.array(x))
    assert abs((fa + fb) - 0.97) < 0.03


def test_horizon_var_scales():
    row = pd.DataFrame([{"garch": 0.3, "w": 0.01, "a": 0.05, "b": 0.93, "ewm_fast": 0.3, "ewm_slow": 0.3}])
    v1, v20 = V.horizon_var(row, 1).iloc[0], V.horizon_var(row, 20).iloc[0]
    assert 15 < v20 / v1 < 25


def test_align_global_uses_previous_day():
    idx = pd.bdate_range("2024-01-01", periods=5)
    raw = {"USDKRW": pd.Series(1300.0, index=idx), "DXY": pd.Series(np.arange(5.0), index=idx)}
    out = D.align(raw)
    assert np.isnan(out["DXY"].iloc[0])                 # 첫날: 전일 값 없음
    assert out["DXY"].iloc[3] == 2.0                    # t 일엔 t-1 값


def test_align_kr_same_day():
    idx = pd.bdate_range("2024-01-01", periods=3)
    raw = {"USDKRW": pd.Series([1, 2, 3.0], index=idx), "KOSPI": pd.Series([10, 20, 30.0], index=idx)}
    assert D.align(raw)["KOSPI"].tolist() == [10, 20, 30]


def test_calibrate_no_lookahead(ds):
    sf, S, r, params, osv = E.model_inputs(ds.daily)
    p = np.log(ds.daily["USDKRW"]) * 100
    sc = Fe.composite(S, 20)
    sig = np.sqrt(V.horizon_var(osv, 20))
    fwd = p.shift(-20) - p
    upto = ds.daily.index[2500]
    c1 = E.calibrate(sc, fwd, sig, 20, upto=upto)
    fwd2 = fwd.copy()
    fwd2.loc[upto - pd.Timedelta(days=10):] = 99.0      # upto 직전 h 일 이후 결과를 바꿔도
    c2 = E.calibrate(sc, fwd2, sig, 20, upto=upto)
    assert c1.k == c2.k and c1.b == c2.b


def test_calibration_floor(ds):
    idx = ds.daily.index
    s = pd.Series(np.random.default_rng(0).standard_normal(len(idx)), index=idx)
    fwd = -s * 2 + 0.01                                 # 점수와 반대 → 하한 0
    c = E.calibrate(s, fwd, pd.Series(1.0, index=idx), 5)
    assert c.k == 0 and c.b == 0


def test_composite_weights_sum_to_one():
    for w in Fe.WEIGHTS.values():
        assert abs(sum(w.values()) - 1) < 1e-9
        assert set(w) <= set(Fe.SIGNALS)


def test_stfv_recovers_exact_relation(ds):
    sf = Fe.stfv(ds.daily)
    assert sf.r2.dropna().iloc[-1] > 0.5
    b = sf.betas.dropna().iloc[-1]
    assert 0.3 < b["DXY"] < 1.1 and 1.0 < b["CNY"] < 2.0


def test_forecast_quantiles_monotone(fc):
    for h, r in fc.table.iterrows():
        q = [r[f"q{x}"] for x in E.QLEVELS]
        assert all(np.diff(q) > 0)
        assert 0 <= r.prob_up <= 1
    assert fc.table.loc[60, "sigma_pct"] > fc.table.loc[1, "sigma_pct"]


def test_fan_starts_at_spot(fc):
    assert np.allclose(fc.fan.loc[0].to_numpy(), fc.spot)
    assert (fc.fan[0.9] >= fc.fan[0.1]).all()


def test_prob_above_consistent(fc):
    lo, hi = fc.table.loc[20, "q0.1"], fc.table.loc[20, "q0.9"]
    assert abs(E.prob_above(fc, 20, lo) - 0.9) < 0.03
    assert abs(E.prob_above(fc, 20, hi) - 0.1) < 0.03
    assert E.prob_above(fc, 20, fc.spot * 0.5) == 1.0


def test_scenario_no_change_is_fv_plus_decayed_mis(fc):
    sc = E.scenario(fc, {}, 20)
    assert abs(sc["fv"] - fc.sf.fv.dropna().iloc[-1]) < 1e-6
    assert sc["band80"][0] < sc["level"] < sc["band80"][1]


def test_scenario_dxy_up_raises_level(fc):
    dxy = float(np.exp(fc.sf.X["DXY"].dropna().iloc[-1]))
    assert E.scenario(fc, {"DXY": dxy * 1.05})["level"] > E.scenario(fc, {})["level"]


def test_backtest_summary_shapes(fc):
    s = fc.bt["summary"]
    assert set(s.index) == set(E.HORIZONS)
    assert ((s["80% 적중"] > 0.6) & (s["80% 적중"] < 0.95)).all()


def test_replay_asof_truncates(ds):
    asof = ds.daily.index[2800]
    f = E.forecast(ds, asof=asof)
    assert f.asof == asof and f.daily.index[-1] == asof


def test_narrative_and_report(fc):
    assert len(N.key_points(fc)) >= 6
    html = export.to_html(fc)
    assert "<html" in html
    for sec in ("핵심 요약", "전망", "무엇이 움직이나", "밸류에이션", "시나리오·리스크", "모형 성적", "부록"):
        assert f">{sec}</h2>" in html, sec
    assert "달러 수급</h2>" not in html                       # 펀더멘털 없으면 수급 섹션·목차 생략
    assert html.count('class="toc"') == 1 and 'href="#s-outlook"' in html
    assert html.count("data-fig=") >= 7
    assert len(export.to_excel_bytes(fc)) > 1000


def test_weights_for_mapping():
    assert [E.weights_for(h) for h in (1, 5, 20, 60)] == [5, 5, 20, 60]


def test_intraday_band(fc):
    ib = E.intraday_band(fc, 1000.0, 1.0)
    q = [ib[x] for x in E.QLEVELS]
    assert all(np.diff(q) > 0)
    full = fc.table.loc[1]
    # 시가 기준 밴드는 전일 종가 기준(같은 기준가로 환산)보다 좁다
    assert (ib[0.9] - ib[0.1]) / 1000 < (full["q0.9"] - full["q0.1"]) / fc.spot
    half = E.intraday_band(fc, 1000.0, 0.25)
    assert half[0.9] - half[0.1] < ib[0.9] - ib[0.1]
    assert abs(E.intraday_prob_above(fc, 1000.0, ib[0.9]) - 0.1) < 0.03


def test_session_remaining():
    d = pd.Timestamp("2026-10-22")
    assert E.session_remaining(d + pd.Timedelta(hours=8)) == 1.0
    assert E.session_remaining(d + pd.Timedelta(hours=16)) == 1.0          # 장 후 → 다음 시가부터
    assert E.session_remaining(pd.Timestamp("2026-10-24 11:00")) == 1.0   # 토요일
    assert 0.4 < E.session_remaining(d + pd.Timedelta(hours=12, minutes=15)) < 0.6


def test_yahoo_anchor_never_after_next_session(fc):
    off = pd.Series([1.0, 2.0, 3.0], index=[fc.asof, fc.asof + pd.offsets.BDay(1), fc.asof + pd.offsets.BDay(2)])
    fc.raw["KRW_OFF"] = off
    px, dt = E.yahoo_anchor(fc)
    assert px == 2.0 and dt == fc.asof + pd.offsets.BDay(1)
    fc.raw["KRW_OFF"] = off.iloc[:1]
    assert E.yahoo_anchor(fc) is None


def test_tail_text_matches_band(fc):
    r = fc.table.loc[60]
    up, dn = r["q0.975"] - r["q0.5"], r["q0.5"] - r["q0.025"]
    line = [x for x in N.key_points(fc) if x.startswith("**3개월**")][0]
    if up > 1.1 * dn:
        assert "위쪽 꼬리" in line
    elif dn > 1.1 * up:
        assert "아래쪽 꼬리" in line


def test_smbs_parse_fusion():
    from fxnow.sources import smbs
    xml = ("<chart><categories><category label='2026.10.20'/><category label='26.10.21'/></categories>"
           "<dataset seriesName='Bid'><set value='-605'/><set value='-635'/></dataset>"
           "<dataset seriesName='Offer'><set value='-105'/><set value='-135'/></dataset></chart>")
    df = smbs.parse_fusion(xml)
    assert list(df.index) == [pd.Timestamp("2026-10-20"), pd.Timestamp("2026-10-21")]
    assert df.loc["2026-10-21", "Bid"] == -635 and df.loc["2026-10-21", "Offer"] == -135


def _funding_inputs(monkeypatch, cp_fails=False):
    from fxnow.sources import ecos, fred, smbs, treasury
    idx = pd.bdate_range("2024-01-01", periods=300)
    rng = np.random.default_rng(5)
    sw = pd.DataFrame({"Bid": -600.0, "Offer": -100.0}, index=idx)       # Mid −3.5원
    sw.iloc[50] = 0.0                                                      # 빈 호가 (Bid = Offer = 0)
    crs = pd.DataFrame({"1Y_Mid": 3.0, "3Y_Mid": 3.1, "5Y_Mid": 3.2}, index=idx) + rng.normal(0, 0.01, (300, 3))
    irs = crs + 0.25
    crs.iloc[150, 0] += 0.6                                                # CRS 1Y 하루 튐(+60bp) 뒤 복귀
    data = {"fxswap_1M": sw, "fxswap_3M": sw, "crs": crs, "irs": irs}
    monkeypatch.setattr(smbs, "get", lambda name, refresh=False: data[name])
    monkeypatch.setattr(ecos, "get_series", lambda *a, **k: pd.Series(3.5, index=idx))
    monkeypatch.setattr(treasury, "get", lambda *a, **k: pd.Series(5.0, index=idx))

    def cp(*a, **k):
        if cp_fails:
            raise RuntimeError("FRED maintenance")
        return pd.Series(4.5, index=idx)
    monkeypatch.setattr(fred, "get", cp)
    return idx


def test_funding_definitions(monkeypatch):
    from fxnow import funding as Fu
    idx = _funding_inputs(monkeypatch)
    fu = Fu.build(pd.Series(1400.0, index=idx))
    assert fu.usd_src == "cp"
    last = fu.df.iloc[-1]
    assert abs(last["swap3m_pts"] + 3.5) < 1e-9
    assert abs(last["swap3m_rate"] - (-3.5 / 1400 * 365 / 91 * 100)) < 1e-9
    assert abs(last["diff3m"] + 1.0) < 1e-9                                # CD91 3.5 − CP 4.5
    assert abs(last["arb3m"] - (-1.0 - last["swap3m_rate"])) < 1e-9
    assert abs(last["basis1y"] + 25) < 2
    assert np.isnan(fu.df.loc[idx[50], "swap3m_pts"])                     # 빈 호가 제외
    assert np.isnan(fu.df.loc[idx[150], "basis1y"])                       # 튀었다 되돌아온 점 제거
    rows = Fu.summary_rows(fu)
    assert len(rows) == 8 and all("읽는 법" in r and r["현재 판단"] in ("여유", "보통", "빠듯", "-") for r in rows)
    assert all(not r["상태"].startswith(("✖", "⚠")) for r in fu.status)


def test_funding_replay_matches_live(monkeypatch):
    from fxnow import funding as Fu
    idx = _funding_inputs(monkeypatch)
    fu = Fu.build(pd.Series(1400.0, index=idx))
    rp = fu.upto(idx[150])                      # 그날 라이브에서는 다음 날 값을 몰랐다 → 튐이 그대로 보이고 '급변' 표시
    assert rp.df.index[-1] == idx[150]
    assert rp.df["basis1y"].iloc[-1] > -25 + 40
    b1 = [r for r in Fu.summary_rows(rp) if r["지표"].startswith("CRS−IRS 베이시스 1년")][0]
    assert b1["비고"].startswith("⚠ 급변")


def test_funding_tbill_fallback(monkeypatch):
    from fxnow import funding as Fu
    idx = _funding_inputs(monkeypatch, cp_fails=True)
    fu = Fu.build(pd.Series(1400.0, index=idx))
    assert fu.usd_src == "tbill" and "usd3m_cp" in fu.errors
    assert abs(fu.df["diff3m"].iloc[-1] + 1.5) < 1e-9                    # CD91 3.5 − T-bill 5.0
    assert any(r["상태"].startswith("⚠ FRED CP 실패") for r in fu.status)


def test_smbs_empty_refresh_falls_back_and_flags(monkeypatch):
    from fxnow.sources import cache, net, smbs
    have = pd.DataFrame({"Bid": [-600.0], "Offer": [-100.0]}, index=[pd.Timestamp("2026-10-20")])
    monkeypatch.setattr(cache, "load", lambda ns, key, max_age_hours=None: None if max_age_hours is not None else have)
    monkeypatch.setattr(cache, "read_meta", lambda ns, key: {"saved_at_utc": "2026-10-21T00:00:00+00:00"})
    monkeypatch.setattr(cache, "save", lambda *a, **k: pytest.fail("빈 응답으로 캐시를 덮어쓰면 안 된다"))
    monkeypatch.setattr(smbs, "_range", lambda *a, **k: pd.DataFrame())   # 점검 페이지 등 → 빈 표
    net.reset()
    smbs.STALE.clear()
    out = smbs.get("fxswap_3M")
    assert out is have and "fxswap_3M" in smbs.STALE and "빈 응답" in smbs.STALE["fxswap_3M"]
    smbs.STALE.clear()


def test_hot_reload_guard_matches_package_fingerprint():
    """앱의 핫리로드 가드 지문 == 패키지가 import 시점에 남긴 지문 (다르면 매 실행마다 모듈·캐시를 버린다)."""
    import ast
    import hashlib
    from pathlib import Path as _P

    import fxnow

    root = _P(__file__).resolve().parents[1]
    tree_ = ast.parse((root / "app_fx.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree_.body if isinstance(n, ast.FunctionDef) and n.name == "_code_version")
    ns = {"APP_DIR": root, "hashlib": hashlib}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "app_guard", "exec"), ns)
    assert ns["_code_version"]() == fxnow._fingerprint() == fxnow._code_ver


# ── 2026-11 고도화: 펀더멘털(REER·국제수지) · 리포트 · 테마 ──────────────────────────
import json  # noqa: E402
import re  # noqa: E402

from fxnow import charts as C  # noqa: E402
from fxnow import fundamentals as Fd  # noqa: E402
from fxnow.sources import bopfeed  # noqa: E402


def _reer_series(n=200, seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2008-01-01", periods=n, freq="MS")
    reer = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))), index=idx)
    neer = reer * (1 + rng.normal(0, 0.002, n))
    return reer, neer


def _bop_frames():
    idx = pd.date_range("2003-01-01", "2026-09-01", freq="MS")
    rng = np.random.default_rng(5)
    act = pd.DataFrame({"CA": rng.normal(5000, 3000, len(idx)), "GOODS": rng.normal(4000, 2000, len(idx)),
                        "SERV": rng.normal(-1000, 500, len(idx)), "PRIM": rng.normal(1000, 500, len(idx)),
                        "SEC": rng.normal(-300, 100, len(idx)), "GX": rng.normal(50000, 5000, len(idx)),
                        "GM": rng.normal(45000, 5000, len(idx)), "EQA": rng.normal(3000, 2000, len(idx)),
                        "EQL": rng.normal(500, 3000, len(idx))}, index=idx)
    live = {"asof": "2026-11-16", "months": [
        {"month": "2026-09-01", "values": {"CA": 1.0}, "band80": {}, "release": "", "known": False},   # 공표월 → 무시
        {"month": "2026-10-01", "values": {"CA": 57800.0, "GOODS": 56900.0, "SERV": -2260.0, "PRIM": 3780.0, "SEC": -620.0,
                                           "GX": 124500.0, "GM": 67600.0, "EQA": 12800.0, "EQL": -14600.0},
         "band80": {"CA": [55600.0, 60000.0], "GAP_CA": [24500.0, 36300.0]}, "release": "2026-12-08", "known": True,
         "states": {"customs": "full"}}]}
    return act, live


def test_reer_gap_and_neutral():
    reer, neer = _reer_series()
    tab = Fd.reer_table(reer, neer)
    lr = np.log(reer)
    last = tab.index[-1]
    w = lr.iloc[-120:]
    assert np.isclose(tab.loc[last, "gap"], (lr.iloc[-1] - w.mean()) / w.std())
    assert np.isclose(tab.loc[last, "dev_pct"], (np.exp(lr.iloc[-1] - w.mean()) - 1) * 100)
    # 일별 NEER 로 연장: 그 달 평균 NEER 대비 2% 높은 일별 NEER → REER 추정도 2% 높다
    nd = pd.Series([tab.loc[last, "NEER"] * 1.02], index=[last + pd.Timedelta(days=40)])
    px = pd.Series(1300.0, index=pd.bdate_range(last, periods=60))
    now = Fd.reer_now(tab, nd, px)
    assert now["extended"] and np.isclose(now["level"], reer.iloc[-1] * 1.02)
    # 평균 회귀 원/달러 = 기준 원/달러 × exp(ln REER − 10년 평균): 저평가(괴리<0)면 원/달러가 더 낮다
    assert np.isclose(now["neutral"], 1300.0 * np.exp(np.log(now["level"]) - w.mean()))
    assert (now["neutral"] < 1300.0) == (now["gap"] < 0)
    # 일별 NEER 이 그 달보다 오래됐으면 연장하지 않는다
    old = pd.Series([1.0], index=[last - pd.Timedelta(days=40)])
    assert not Fd.reer_now(tab, old, px)["extended"]


def test_bop_live_merge_and_window():
    act, live = _bop_frames()
    b = Fd.bop_live(act, live)
    assert b.index[-1] == pd.Timestamp("2026-10-01") and b.loc["2026-10-01", "status"] == "나우캐스트"
    assert b.loc["2026-09-01", "status"] == "공표" and b.loc["2026-09-01", "CA"] != 1.0     # 공표월은 나우캐스트로 덮지 않는다
    r = b.loc["2026-10-01"]
    assert np.isclose(r["GAP"], r["CA"] - (r["EQA"] - r["EQL"])) and r["CA_lo"] == 55600.0
    fd = Fd.Fundamentals(bop=b)
    w = fd.window(3)
    assert np.isclose(w["GAP"], b["GAP"].iloc[-3:].sum() / 100) and 0 <= w["gap_ratio_pct"] <= 1
    assert fd.nowcast_months == [pd.Timestamp("2026-10-01")]


def test_bop_replay_uses_only_known_information():
    act, _ = _bop_frames()
    rec = []
    for m in pd.date_range("2025-01-01", "2026-09-01", freq="MS"):
        for cp, d in (("A", m), ("C", m + pd.DateOffset(months=1) + pd.Timedelta(days=1)),
                      ("D", m + pd.DateOffset(months=2) + pd.Timedelta(days=5))):
            for it in Fd.ITEMS:
                rec.append({"month": m, "cp": cp, "asof": d, "item": it, "pred": 111.0 if cp == "D" else 7.0})
    rec = pd.DataFrame(rec)
    t = pd.Timestamp("2026-04-20")
    b = Fd.bop_replay(act, rec, t)
    rel = Fd._release_dates(rec, act.index)
    pub = b[b["status"] == "공표"]
    assert (rel.reindex(pub.index) <= t).all()                 # 공표월은 기준일까지 공표된 것만
    nc = b[b["status"] == "나우캐스트"]
    assert len(nc) and nc.index.min() > pub.index.max()
    for m in nc.index:                                          # 기준일 뒤에 나온 시점 기록은 쓰지 않는다
        used = rec[(rec["month"] == m) & (rec["asof"] <= t) & (rec["item"] == "CA")]
        assert len(used)
        assert nc.loc[m, "CA"] == used.sort_values("asof")["pred"].iloc[-1]


def test_bopfeed_hub_fallback(tmp_path, monkeypatch):
    snap = {"ok": True, "asof": "2026-11-06", "finished": "2026-11-06 14:42",
            "table": {"columns": ["항목", "2026-10"], "rows": [["경상수지", "576.8"], ["주식(자산)", "128.1"], ["주식(부채)", "-145.9"]]},
            "releases": [{"date": "2026-12-08", "label": "한국 10월 국제수지", "known": True}]}
    p = tmp_path / "bop.json"
    p.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(bopfeed, "HUB_SNAPSHOT", p)
    monkeypatch.setattr(bopfeed, "LIVE_JSON", tmp_path / "none.json")

    def boom():
        raise bopfeed.BopFeedError("offline")
    monkeypatch.setattr(bopfeed, "_run_live", boom)
    out, src, note = bopfeed.live(refresh=True)
    assert src == "hub" and note.startswith("⚠")
    m = out["months"][0]
    assert m["month"] == "2026-10-01" and np.isclose(m["values"]["CA"], 57680.0) and m["release"] == "2026-12-08"


def test_dark_theme_mapping_is_single_pass():
    import plotly.graph_objects as go
    fig = go.Figure(go.Scatter(x=[1, 2], y=[1, 2], line=dict(color=C.INK2), fill="tozeroy", fillcolor=C.rgba(C.BLUE, 0.2)))
    fig.update_layout(xaxis=dict(gridcolor=C.AXIS))
    d = C.themed(fig, "dark")
    assert d.data[0].line.color == "#c3c2b7"                   # INK2 → 다크 INK2 (AXIS 로 연쇄 치환되지 않음)
    assert d.layout.xaxis.gridcolor == "#383835"               # AXIS → 다크 AXIS
    assert d.data[0].fillcolor == C.rgba(C.SLOT_DARK[0], 0.2)
    assert C.themed(fig, "light") is fig


def test_report_with_fundamentals(fc):
    import dataclasses
    act, live = _bop_frames()
    reer, neer = _reer_series(260)
    tab = Fd.reer_table(reer, neer)
    fd = Fd.Fundamentals(reer=tab, reer_now=Fd.reer_now(tab, None, fc.daily["USDKRW"]), bop=Fd.bop_live(act, live),
                         bop_meta={"src": "live", "note": "test"})
    f2 = dataclasses.replace(fc, fundamentals=fd)
    html = export.to_html(f2)
    assert "실질실효환율 (REER)" in html and "국제수지 수급 (3개월)" in html and "표로 보기" in html
    assert ">달러 수급</h2>" in html and 'href="#s-flow"' in html
    assert any("실질실효환율" in x for x in N.key_points(f2))
    blocks = re.findall(r'<script type="application/json" data-fig="(fig\d+)">(.*?)</script>', html, flags=re.S)
    assert len(blocks) >= 8
    for _, js in blocks:                                        # 그림 JSON 은 모두 파싱되고 제목은 HTML 로 빠졌다
        f = json.loads(js)
        assert "data" in f and "layout" in f
        assert not (f["layout"].get("title") or {}).get("text")
    assert len(export.to_excel_bytes(f2)) > 1000


def test_scenario_and_level_tables(fc):
    t = N.scenario_table(fc)
    base = E.scenario(fc, {}, 20)["level"]
    assert np.isclose(t.iloc[0]["조건부 원/달러"], base)
    b_dxy = fc.sf.betas.dropna().iloc[-1]["DXY"]
    up = t[t["시나리오"] == "달러 강세"].iloc[0]["조건부 원/달러"]
    assert (up > base) == (b_dxy > 0)
    lv = N.level_table(fc)
    for h in ("1주", "1개월", "3개월"):
        assert (np.diff(lv[h].to_numpy()) >= -1e-12).all()      # 레벨이 내려갈수록(행 아래) 상회 확률 증가
    ye = N.year_end(fc)
    assert ye is None or (0 < ye[1] <= E.FAN_DAYS)


# ── 연간 달러 순공급 (2026-11-16) ──────────────────────────────────────────────
def _supply_inputs():
    idx = pd.date_range("2014-01-01", "2026-09-01", freq="MS")
    base = {"CA": 1000.0, "DIA": 300.0, "DIL": 100.0, "EQA": 200.0, "DEBTA": 50.0, "EQL": 80.0, "DEBTL": 60.0}   # 백만$/월
    act = pd.DataFrame({k: v for k, v in base.items()}, index=idx)
    act.loc["2026-01-01":, "EQL"] = [-900.0] * 9                       # 올해 외국인 주식 대량 매도
    px = pd.Series(1200.0, index=pd.bdate_range("2013-12-02", "2026-11-13"))
    px.loc["2025-12-31"] = 1500.0
    px.loc["2026-11-13"] = 1400.0
    return act, px


def test_annual_supply_formula_and_rules():
    act, px = _supply_inputs()
    cfg = {"hedge": {"DIA": 0, "DIL": 0, "EQA": 0, "DEBTA": 0.8, "EQL": 0.1, "DEBTL": 0.9},
           "ca_forecast": {"2026": {"value": 4500.0, "date": "2026-08-27"}, "2027": {"value": 5630.0, "date": "2026-11-10"}},
           "ytd_through": "", "eql_annualize": False}
    d, meta = Fd.annual_supply(act, px, cfg, asof="2026-11-16")
    # 완결 연도: 사용자 수식 그대로 (억$ = 백만$/100, 12개월)
    r = d.loc[2024]
    exp = 12 * (1000 - 300 + 100 - 200 - 50 * 0.2 + 80 * 0.9 + 60 * 0.1) / 100
    assert r["kind"] == "실적" and np.isclose(r["total"], exp)
    # 진행 중인 해: 경상 = 전망치, 금융계정 ×12/9, 외국인 국내주식은 연율화 없이 9개월 실적
    r = d.loc[2026]
    assert r["kind"] == "추정" and r["months"] == 9 and r["CA"] == 4500.0
    assert np.isclose(r["DIA"], 300 * 12 / 100) and np.isclose(r["EQL"], -900 * 9 / 100)
    exp26 = 4500 - 36 + 12 - 24 - 6 * 0.2 + (-81) * 0.9 + 7.2 * 0.1
    assert np.isclose(r["total"], exp26)
    # 다음 해(기본 'scale'): 경상 = 전망치, 내국인 해외투자는 경상흑자 비례(올해 환류율 유지), 외국인직접·채권 = 올해 페이스,
    # 외국인 국내주식 = 직전 10년 평균
    r = d.loc[2027]
    ratio = 5630.0 / 4500.0
    assert r["kind"] == "전망" and r["CA"] == 5630.0 and np.isclose(r["EQL"], 9.6)
    assert np.isclose(r["DIA"], 36 * ratio) and np.isclose(r["EQA"], 24 * ratio) and np.isclose(r["DEBTA"], 6 * ratio)
    assert np.isclose(r["DIL"], 12) and np.isclose(r["DEBTL"], 7.2)
    assert np.isclose(d.loc[2027, "recycle"], d.loc[2026, "recycle"])
    assert meta["notes"][2027]["eql_years"] == (2016, 2025)
    # 'flat' 옵션: 올해 금액 유지 → 순공급이 더 크다 (흑자 증가분이 전부 순공급으로)
    df_, _ = Fd.annual_supply(act, px, cfg | {"next_outflow": "flat"}, asof="2026-11-16")
    assert np.isclose(df_.loc[2027, "DIA"], 36) and df_.loc[2027, "total"] > d.loc[2027, "total"]
    # 브리지 합계 = 다음 해 − 올해, 시나리오 범위는 기본값을 포함
    assert np.isclose(sum(meta["bridge"].values()), d.loc[2027, "total"] - d.loc[2026, "total"])
    lo, hi = meta["range"]
    sc = meta["scenarios"]
    assert lo <= d.loc[2027, "total"] <= hi and sc.iloc[0]["시나리오"] == "기본" and np.isclose(sc.iloc[0]["순공급"], d.loc[2027, "total"])
    # 원화가치: 전년 말 1500 → 현재 1400 = +7.14% (원화 강세 +)
    assert np.isclose(d.loc[2026, "krw_chg"], (1500 / 1400 - 1) * 100) and pd.isna(d.loc[2027, "krw_chg"])
    # 기준월 지정(1~8월) · 외국인 주식 연율화 옵션
    d8, _ = Fd.annual_supply(act, px, cfg | {"ytd_through": "2026-08"}, asof="2026-11-16")
    assert d8.loc[2026, "months"] == 8 and np.isclose(d8.loc[2026, "EQL"], -900 * 8 / 100)
    da, _ = Fd.annual_supply(act, px, cfg | {"eql_annualize": True}, asof="2026-11-16")
    assert np.isclose(da.loc[2026, "EQL"], -900 * 12 / 100)
    # 헤지 비율을 바꾸면 그 항목 기여만 바뀐다
    dh, _ = Fd.annual_supply(act, px, cfg | {"hedge": cfg["hedge"] | {"EQA": 0.5}}, asof="2026-11-16")
    assert np.isclose(dh.loc[2024, "total"] - d.loc[2024, "total"], 0.5 * 12 * 200 / 100)


def test_annual_supply_forecast_not_used_before_publication():
    act, px = _supply_inputs()
    cfg = {"hedge": {}, "ca_forecast": {"2026": {"value": 4500.0, "date": "2026-08-27"}}, "ytd_through": "", "eql_annualize": False}
    d, meta = Fd.annual_supply(act.loc[:"2026-06-01"], px.loc[:"2026-08-20"], cfg, asof="2026-08-20")
    assert np.isclose(d.loc[2026, "CA"], 1000 * 12 / 100)                 # 전망 공표(08-27) 전 → 실적 연율화
    assert "연율화" in meta["notes"][2026]["ca_src"]
    d2, _ = Fd.annual_supply(act.loc[:"2026-06-01"], px.loc[:"2026-08-31"], cfg, asof="2026-08-31")
    assert d2.loc[2026, "CA"] == 4500.0


def test_inputs_roundtrip(tmp_path):
    from fxnow import inputs as I
    p = tmp_path / "manual_inputs.json"
    cfg = I.load(p)
    assert cfg["usd_supply"]["hedge"]["DEBTA"] == 0.8 and cfg["usd_supply"]["ca_forecast"]["2026"]["value"] == 4500.0
    cfg["usd_supply"]["hedge"]["DEBTA"] = 0.5
    I.save(cfg, p)
    assert I.usd_supply(p)["hedge"]["DEBTA"] == 0.5 and I.usd_supply(p)["hedge"]["EQL"] == 0.1   # 기본값과 병합
    p.write_text("{broken", encoding="utf-8")
    assert I.load(p)["usd_supply"]["hedge"]["DEBTA"] == 0.8                                       # 깨진 파일 → 기본값


def test_supply_chart_and_report(fc):
    import dataclasses
    act, px = _supply_inputs()
    cfg = {"hedge": {"DEBTA": 0.8, "EQL": 0.1, "DEBTL": 0.9}, "ca_forecast": {}, "ytd_through": "", "eql_annualize": False}
    d, meta = Fd.annual_supply(act, px, cfg, asof="2026-11-16")
    fd = Fd.Fundamentals(supply=d, supply_meta=meta)
    f2 = dataclasses.replace(fc, fundamentals=fd)
    fig = C.usd_supply_chart(fd, f2)
    names = [t.name for t in fig.data]
    assert "달러 순공급(합계)" in names and fig.layout.barmode == "relative"
    pts = N.supply_points(f2)
    assert pts and "2026E" in pts[0] and "2027F" in pts[0]
    html = export.to_html(f2)
    assert "연간 달러 순공급과 원화가치 변화" in html and "표로 보기 (억$" in html
    t = export.supply_frame(fd)
    assert list(t.index[-2:]) == ["2026E", "2027F"]


def test_recent_track_scorecard(fc):
    t = N.recent_track(fc, 20, n=7)
    assert len(t) == 7 and t["작성일"].is_monotonic_increasing
    days = fc.daily["USDKRW"].dropna().index
    for _, r in t.iterrows():
        pos = days.searchsorted(r["작성일"])
        if r["완료"]:                                            # 실현값 = h 영업일 뒤 종가, 결과 판정 일관
            assert r["실현일"] == days[pos + 20] and np.isclose(r["실제"], fc.daily["USDKRW"].loc[days[pos + 20]])
            inside = r["80% 하단"] <= r["실제"] <= r["80% 상단"]
            assert (r["결과"] == "구간 안") == inside
        else:                                                    # 아직 실현 전 → 현재가 기준 '진행 중'
            assert pos + 20 >= len(days) and r["결과"].startswith("진행 중") and r["방향"] == "-"
    html = export.to_html(fc)
    assert "최근 1개월 전망 성적표" in html


def test_monthly_supply_matches_formula():
    act, px = _supply_inputs()
    h = {"DIA": 0, "DIL": 0, "EQA": 0, "DEBTA": 0.8, "EQL": 0.1, "DEBTL": 0.9}
    m = Fd.monthly_supply(act, px, h)
    r = m.loc["2024-05-01"]
    assert np.isclose(r["total"], (1000 - 300 + 100 - 200 - 50 * 0.2 + 80 * 0.9 + 60 * 0.1) / 100)
    y = m.loc["2024"]["total"].sum()
    d, _ = Fd.annual_supply(act, px, {"hedge": h, "ca_forecast": {}}, asof="2026-11-16")
    assert np.isclose(y, d.loc[2024, "total"])                        # 월 합계 = 연간(실적 연도)
    fd = Fd.Fundamentals(supply_m=m)
    fig = C.usd_supply_monthly_chart(fd)
    assert "달러 순공급(합계)" in [t.name for t in fig.data]


def test_dxy_outlook(fc):
    import dataclasses
    from fxnow import dxy as Dx
    o = Dx.build(fc)
    assert o is not None
    for h, r in o.table.iterrows():
        assert r["q0.1"] < r["q0.25"] < r["q0.5"] < r["q0.75"] < r["q0.9"]
        assert (r["krw_hi"] > r["krw_lo"]) == (o.beta > 0)           # DXY 상단 → 원/달러 상승(계수 양수일 때)
    assert o.fan.iloc[0].nunique() == 1 and len(o.coverage) == 3
    html = export.to_html(dataclasses.replace(fc, dxy=o))
    assert "DXY 범위 → 원/달러 영향" in html


def test_every_chart_has_howto(fc):
    import re as _re
    from fxnow import howto as HT
    html = export.to_html(fc)
    figs = _re.findall(r'<figure class="card[^"]*"><figcaption><h3>(.*?)</h3>', html)
    for t in figs:
        if "데이터 없음" in t or not t:
            continue
        assert HT.for_title(t), f"해석 방법 없음: {t}"
    assert html.count("<summary>해석 방법</summary>") >= len(figs)


def test_forecast_basis(fc):
    t = N.basis_table(fc)
    assert len(t) == len(Fe.SIGNALS)
    s = fc.table.loc[20, "score"]
    assert np.isclose(t["1개월 기여"].sum(skipna=True), s, atol=1e-6) or abs(s) < 1e-9   # 기여 합 = 1개월 점수
    pts = N.basis_points(fc)
    assert any(x.startswith("**범위 폭") for x in pts) and any(x.startswith("**방향") for x in pts)
    assert ">전망 근거</h2>" in export.to_html(fc)
