"""뉴스 칸 자동 갱신 — 기사 수집(네이버 뉴스 API 키가 있으면 네이버, 없으면 구글 뉴스 RSS) → 제목 단어 규칙으로
원화 약세/강세 분류 → 화면용 8건 · 1주/1개월 기울기 · 시장 예상 범위 → inputs/news.json.

LLM 이 아니라 규칙이다 (2026-11-19 사용자 결정: 무료 · 키 없이 먼저). 시황 제목("5.2원 내린 1,333.0원 마감",
"상승 압력", "상단 제한", "네고")은 잘 맞히지만 원인을 읽어 판단하지는 못한다 — 화면에도 '자동 분류'라고 적는다.
  · '~에도 · ~불구' 가 있으면 그 뒤(본론)만 본다:  "달러 강세에도 수급은 원활" → 방향 없음
  · '상승 제한 · 상단 제한 · 압력 완화 · 네고' 는 강세 쪽, '하락 제한 · 하단 지지 · 결제 수요' 는 약세 쪽
  · 환율(원/달러) + 오름 말 = 약세, + 내림 말 = 강세.  '원화 강세' 는 강세 (원화가 주어면 뜻이 반대)
수동으로 고친 news.json 을 지키려면 그 파일에 "lock": true 를 넣는다 → 자동 갱신이 덮어쓰지 않는다.

옛 기사 거르기 (2026-12-07): 구글 뉴스가 옛 기사(예: 이투데이 '[환율마감] 원·달러 급락 1470원 하')를 제목이 잘린 채
엉뚱한 날짜(아직 오지 않은 날 · 주말)로 다시 올린다. 실제 15:30 종가(ECOS)와 맞춰 본다 — check() 참고.
  · 기사 날짜가 지금보다 12시간 넘게 뒤 → 뺌 / 제목의 'N월 M일' 이 기사 날짜보다 4일 넘게 앞 → 뺌
  · 제목의 환율 수준(1,xxx원)이 그 무렵 실제 종가와 동떨어짐 → 뺌 (시황 ±2.5%, 단기 전망 ±7%, 내년 · 연간 ±20%)
  · 마감 기사는 ① 제목 숫자가 최근 실제 종가와 같거나 ② 장 마친 뒤(거래일 15:30~다음날 10:00) 나온 기사로 수준이 맞아야
    쓰고, 그날 실제 오르내림과 방향이 반대면 뺀다. 숫자 없는 마감 기사('6거래일째 하락')는 확인할 수 없어 뺀다.
"""
from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import pandas as pd

from .settings import INPUT_DIR, PROJECT_DIR, get_logger
from .sources import net

import requests  # noqa: E402  (net 먼저 — 윈도우 인증서 저장소)

log = get_logger(__name__)
KST = timezone(timedelta(hours=9))
NEWS_FILE = INPUT_DIR / "news.json"
NAVER_KEY_FILE = PROJECT_DIR / "naver_key.cfg"
QUERIES = ["원달러 환율", "원·달러 환율 마감", "환율 전망 이번주", "달러 원 환율 네고 상단"]
REFRESH_HOURS = 6
MIN_ITEMS = 3

FX = r"(?:환율|원/달러|원·달러|원-달러|달러/원|달러-원|원달러)"
RELEVANT = r"(?:환율|원/달러|원·달러|원-달러|달러/원|달러-원|원달러|원화)"
NOISE = r"(?:실적|목표가|영업이익|주가\s|포토|오늘의 환율|외국환시세|환전|면세|여행|해외직구)"
OTHER_CCY = r"(?:엔화|원/엔|엔/원|원·엔|위안화|유로화)"
# 먼저 바꿔 둘 문구 (순서 중요: 길고 구체적인 것 먼저). ⓤ = 원화 약세 쪽, ⓓ = 강세 쪽
NORMALIZE = [
    (r"(?:강달러|달러\s*강세|상승|약세)\s*압력\s*(?:완화|둔화|약화|진정)", " ⓓ "),
    (r"(?:하락|강세)\s*압력\s*(?:완화|둔화|약화)", " ⓤ "),
    (r"상승\s*(?:폭\s*)?(?:제한|억제|둔화|막혀|주춤)", " ⓓ "),
    (r"상단\s*(?:제한|제약|막혀|저항)", " ⓓ "),
    (r"하락\s*(?:폭\s*)?(?:제한|억제|둔화|막혀|주춤)", " ⓤ "),
    (r"하단\s*(?:지지|견고|막혀)", " ⓤ "),
    (r"원화\s*(?:가치\s*)?(?:약세|하락|급락|떨어)", " ⓤ "),
    (r"원화\s*(?:가치\s*)?(?:강세|상승|반등|올라|오름|강해)", " ⓓ "),
    (r"강달러|달러\s*(?:강세|독주|급등)", " ⓤ "),
    (r"약달러|달러\s*약세", " ⓓ "),
    (r"(?:상승|약세)\s*압력", " ⓤ "),
    (r"(?:하락|강세)\s*압력", " ⓓ "),
    (r"네고", " ⓓ "),
    (r"결제\s*수요|저가\s*매수", " ⓤ "),
]
UP_VERB = FX + r".{0,20}?(?:상승|오름|올라|오른|급등|뛰|치솟|반등|최고|돌파|넘어|↑)"
DOWN_VERB = FX + r".{0,20}?(?:하락|내림|내려|내린|급락|떨어|반락|최저|밀려|하회|↓)"
CLOSE = r"(?:마감|15:30|3시\s*30분|종가)"
OUTLOOK = r"(?:전망|리포트|이번\s*주|다음\s*주|주간|상단|하단|압력|네고|수급|변수|레인지|범위)"
RANGE = r"(1[,.]?\d{3})\s*(?:원)?\s*[~∼\-]\s*(1[,.]?\d{3})\s*원"
# 옛 기사 거르기 — 제목의 원/달러 수준 · 시황(그날 시세) · 먼 전망
LEVEL = r"(?<![\d.,])(1,?\d{3}(?:\.\d{1,2})?)\s*원"
SPOT = r"(?:마감|종가|장중|출발|개장|기준가|15:30|3시\s*30분)"
LONG_RUN = r"(?:내년|연말|연평균|연간|20\d\d년|상반기|하반기|분기|중장기|장기)"
TOL_SPOT, TOL_NEAR, TOL_LONG = 0.025, 0.07, 0.20
LOOKBACK_DAYS = 10                                          # 수준 비교: 기사 날짜 전 10일 실제 종가 범위
FUTURE_SLACK_H = 12        # 한국 시각을 GMT 로 적는 언론사가 있어 +9시간 밀린 기사도 있다 → 12시간 넘게 앞서야 '미래'


def _levels(title: str) -> list[str]:
    return re.findall(LEVEL, title)


def _band(closes: pd.Series, d: pd.Timestamp) -> tuple[float, float] | None:
    w = closes[(closes.index > d - pd.Timedelta(days=LOOKBACK_DAYS)) & (closes.index <= d)]
    if w.empty:
        w = closes[closes.index <= d].tail(5)
    return (float(w.min()), float(w.max())) if len(w) else None


def _close_day(t: pd.Timestamp, closes: pd.Series) -> pd.Timestamp | None:
    """장 마친 뒤 나온 마감 기사의 그 거래일 — 거래일 15:30 이후, 또는 거래일 다음날 10:00 전. 아니면 None.
    자료가 아직 없는 날(오늘)은 평일이면 거래일로 본다."""
    last = closes.index[-1]

    def trading(d):
        return d in closes.index or (d > last and d.weekday() < 5)
    day = t.normalize()
    if t.hour * 60 + t.minute >= 15 * 60 + 30 and trading(day):
        return day
    if t.hour < 10 and trading(day - pd.Timedelta(days=1)):
        return day - pd.Timedelta(days=1)
    return None


def check(title: str, t: pd.Timestamp, now: pd.Timestamp, closes: pd.Series | None) -> tuple[str, pd.Timestamp | None]:
    """옛 기사 · 확인 안 되는 마감 기사면 (이유, None). 쓰면 ('', 마감 기사의 거래일 또는 None)."""
    if t > now + pd.Timedelta(hours=FUTURE_SLACK_H):
        return "기사 날짜가 미래", None
    for mo, dd in re.findall(r"(?<!\d)(\d{1,2})월\s*(\d{1,2})일", title):
        try:
            y = t.year - (1 if int(mo) > t.month + 1 else 0)
            said = pd.Timestamp(year=y, month=int(mo), day=int(dd))
        except ValueError:
            continue
        if said < t.normalize() - pd.Timedelta(days=4):
            return f"제목 날짜 {mo}월 {dd}일", None
    if closes is None or closes.empty:
        return "", None
    lv = _levels(title)
    vals = [float(x.replace(",", "")) for x in lv]
    is_close = bool(re.search(CLOSE, title))
    if vals:
        band = _band(closes, t)
        tol = (TOL_LONG if re.search(LONG_RUN, title) else
               TOL_SPOT if re.search(SPOT, title) and not re.search(r"전망|예상", title) else TOL_NEAR)
        if band and not any(band[0] * (1 - tol) <= v <= band[1] * (1 + tol) for v in vals):
            return f"수준 {lv[0]}원 ≠ 그 무렵 실제 {band[0]:,.0f}~{band[1]:,.0f}원", None
    if not is_close:
        return "", None
    # 마감 기사: 실제 종가로 확인
    if not vals:
        return "마감 기사인데 수준 숫자 없음(확인 불가)", None
    ref = None
    near = closes[(closes.index > t - pd.Timedelta(days=6)) & (closes.index <= t)]
    for x in lv:
        if "." in x:
            hit = near[(near - float(x.replace(",", ""))).abs() < 0.051]              # 소수 첫째 자리까지 같아야
            if len(hit):
                ref = hit.index[-1]
                break
    if ref is None:
        ref = _close_day(t, closes)
        if ref is None:
            return "마감 기사인데 실제 종가와 안 맞고 장 마감 직후 기사도 아님", None
    if ref in closes.index:
        i = closes.index.get_loc(ref)
        chg = float(closes.iloc[i] - closes.iloc[i - 1]) if i > 0 else 0.0
        d = direction(title)
        if d and chg and d != (1 if chg > 0 else -1):
            return f"방향이 {ref:%m-%d} 실제({chg:+.1f}원)와 반대", None
    return "", ref


# ── 분류 ────────────────────────────────────────────────────────────────────
def direction(title: str) -> int:
    """+1 원화 약세(환율 오를 쪽) · −1 강세 · 0 판단 안 함."""
    t = title
    for word in ("에도", "불구"):
        if word in t:
            t = t[t.rfind(word) + len(word):]                    # 양보절 뒤가 본론
    for pat, tok in NORMALIZE:
        t = re.sub(pat, tok, t)
    u = t.count("ⓤ") + len(re.findall(UP_VERB, t))
    d = t.count("ⓓ") + len(re.findall(DOWN_VERB, t))
    return (u > d) - (u < d)


def relevant(title: str) -> bool:
    if not re.search(RELEVANT, title) or re.search(NOISE, title):
        return False
    return not (re.search(OTHER_CCY, title) and "달러" not in title)


# ── 수집 ────────────────────────────────────────────────────────────────────
def naver_keys() -> tuple[str, str] | None:
    if not NAVER_KEY_FILE.exists():
        return None
    try:
        lines = [x.strip() for x in NAVER_KEY_FILE.read_text(encoding="utf-8").splitlines() if x.strip()]
    except Exception:  # noqa: BLE001
        return None
    return (lines[0], lines[1]) if len(lines) >= 2 else None


def save_naver_keys(cid: str, secret: str) -> None:
    NAVER_KEY_FILE.write_text(cid.strip() + "\n" + secret.strip() + "\n", encoding="utf-8")


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def fetch_naver(keys: tuple[str, str], query: str) -> list[dict]:
    """네이버 검색 API(뉴스) — 최신순 100건."""
    url = "https://openapi.naver.com/v1/search/news.json"
    net.check(url)
    r = requests.get(url, params={"query": query, "display": 100, "sort": "date"},
                     headers={"X-Naver-Client-Id": keys[0], "X-Naver-Client-Secret": keys[1]}, timeout=(net.CONNECT_TIMEOUT, 20))
    r.raise_for_status()
    out = []
    for it in r.json().get("items", []):
        d = parsedate_to_datetime(it["pubDate"]).astimezone(KST).replace(tzinfo=None)
        link = it.get("originallink") or it.get("link")
        src = re.sub(r"^www\.|\.(co\.kr|com|kr|net)$", "", (re.findall(r"//([^/]+)", link or "") or [""])[0])
        out.append({"title": _clean(it.get("title")), "desc": _clean(it.get("description")), "src": src,
                    "date": pd.Timestamp(d), "url": link})
    return out


def fetch_google(query: str, days: int = 14) -> list[dict]:
    """구글 뉴스 RSS (키 없음) — 제목 끝 ' - 언론사' 는 떼어 src 로."""
    url = "https://news.google.com/rss/search"
    net.check(url)
    r = requests.get(url, params={"q": f"{query} when:{days}d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"},
                     timeout=(net.CONNECT_TIMEOUT, 20))
    r.raise_for_status()
    out = []
    for it in ET.fromstring(r.content).iter("item"):
        t = html.unescape(it.findtext("title") or "")
        src = it.findtext("source") or ""
        t = re.sub(r"\s+-\s+[^-]+$", "", t).strip()
        d = parsedate_to_datetime(it.findtext("pubDate")).astimezone(KST).replace(tzinfo=None)
        out.append({"title": t, "desc": "", "src": src, "date": pd.Timestamp(d), "url": it.findtext("link")})
    return out


def collect() -> tuple[pd.DataFrame, str]:
    keys = naver_keys()
    rows, source = [], "google"
    if keys:
        try:
            for q in QUERIES:
                rows += fetch_naver(keys, q)
            source = "naver"
        except Exception as e:  # noqa: BLE001
            log.warning("네이버 뉴스 API 실패 → 구글 뉴스로: %s", e)
            rows = []
    if not rows:
        for q in QUERIES:
            try:
                rows += fetch_google(q)
            except Exception as e:  # noqa: BLE001
                log.warning("구글 뉴스 '%s' 실패: %s", q, e)
    df = pd.DataFrame(rows, columns=["title", "desc", "src", "date", "url"])
    return df.drop_duplicates("title"), source


# ── 고르기 · 기울기 · 범위 ───────────────────────────────────────────────────
def _key(t: str) -> str:
    return re.sub(r"\W", "", t)[:15]


def build(df: pd.DataFrame, now: pd.Timestamp, ref_level: float | None = None, n_items: int = 8,
          closes: pd.Series | None = None) -> dict:
    """closes = 원/달러 15:30 종가(거래일). 주면 옛 기사 · 확인 안 되는 마감 기사를 뺀다(check). 없으면 예전처럼."""
    df = df[df["title"].map(relevant)].copy()
    df["dir"] = df["title"].map(direction)
    s = closes.dropna().sort_index() if closes is not None else None
    ck = [check(t, d, now, s) for t, d in zip(df["title"], df["date"])]
    df["why"] = [c[0] for c in ck]
    df["day"] = [c[1] if c[1] is not None else d.normalize() for c, d in zip(ck, df["date"])]   # 마감 기사는 그 거래일
    out = df[(df["why"] != "") & (df["date"] > now - pd.Timedelta(days=14))].sort_values("date", ascending=False)
    dropped = [{"text": f"{r.title} ({r.date:%Y-%m-%d})", "src": r.src, "why": r.why} for r in out.itertuples()]
    df = df[df["why"] == ""]
    wk = df[df["date"] > now - pd.Timedelta(days=7)]
    two = df[df["date"] > now - pd.Timedelta(days=14)]
    close = wk[wk["title"].str.contains(CLOSE) & (wk["dir"] != 0)].sort_values("date").groupby("day").tail(1)
    look = wk[wk["title"].str.contains(OUTLOOK) & (wk["dir"] != 0) & ~wk.index.isin(close.index)].copy()
    look["k"] = look["title"].map(_key)
    look = look.sort_values("date", ascending=False).drop_duplicates("k")
    shown = look.head(4)
    pick = pd.concat([shown, close.sort_values("date", ascending=False).head(n_items - len(shown))])
    pick = pick.sort_values(["dir", "date"], ascending=[False, False])
    w_raw = int(look["dir"].sum())
    lk2 = two[two["title"].str.contains(OUTLOOK) & (two["dir"] != 0)].copy()
    m_raw = int(lk2.assign(k=lk2["title"].map(_key)).drop_duplicates("k")["dir"].sum())
    rng = ""
    for r in df.sort_values("date", ascending=False).itertuples():
        m = re.search(RANGE, f"{r.title} {r.desc}")
        if not m:
            continue
        lo, hi = (float(x.replace(",", "").replace(".", "")) for x in m.groups())
        ok = lo < hi <= lo + 150 and (ref_level is None or 0.92 * ref_level <= lo <= 1.08 * ref_level)
        if ok:
            rng = f"시장 예상 범위: {lo:,.0f}~{hi:,.0f}원 ({r.src}, {r.date:%Y-%m-%d})"
            break
    items = [{"dir": "up" if r.dir > 0 else "down", "text": f"{r.title} ({r.date:%Y-%m-%d})", "url": r.url, "src": r.src}
             for r in pick.itertuples()]
    return {"items": items, "w": (w_raw >= 2) - (w_raw <= -2), "m": (m_raw >= 3) - (m_raw <= -3), "range": rng,
            "counts": {"week_articles": int(len(wk)), "outlook": int(len(look)), "closes": int(len(close)),
                       "w_raw": w_raw, "m_raw": m_raw, "dropped": len(dropped)},
            "dropped": dropped}


# ── 갱신 ────────────────────────────────────────────────────────────────────
def update(ref_level: float | None = None, refresh: bool = False, closes: pd.Series | None = None) -> str:
    """news.json 갱신. 돌려주는 값은 결과 한 줄 (실패해도 예외를 내지 않는다 — 대쉬보드는 직전 뉴스로 계속).
    closes(원/달러 종가)를 주면 옛 기사를 거른다 — 뺀 기사와 이유는 news.json 의 "dropped" 에 남긴다."""
    old = {}
    if NEWS_FILE.exists():
        try:
            old = json.loads(NEWS_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            old = {}
    if old.get("lock"):
        return "뉴스: news.json 이 잠겨 있어(lock) 자동 갱신 안 함"
    if not refresh and old.get("fetched_at") and (closes is None or old.get("checked")):   # 거르기 전 파일은 다시 받는다
        try:
            age = datetime.now(KST) - datetime.fromisoformat(old["fetched_at"])
            if age < timedelta(hours=REFRESH_HOURS):
                return f"뉴스: {REFRESH_HOURS}시간 안에 받은 것 사용 ({old.get('source')}, {len(old.get('items', []))}건)"
        except Exception:  # noqa: BLE001
            pass
    try:
        df, source = collect()
        if df.empty:                                   # 모든 검색이 접속 실패 (망 차단 · 일시 끊김)
            return "뉴스: 기사를 받지 못함(접속 실패) → 직전 것 유지"
        now = pd.Timestamp(datetime.now(KST).replace(tzinfo=None))
        res = build(df, now, ref_level, closes=closes)
    except Exception as e:  # noqa: BLE001
        log.warning("뉴스 자동 갱신 실패: %s", e)
        return f"뉴스: 자동 갱신 실패 → 직전 것 유지 ({type(e).__name__})"
    if len(res["items"]) < MIN_ITEMS:
        return f"뉴스: 분류된 기사가 {len(res['items'])}건뿐이라 직전 것 유지"
    out = {"date": f"{now:%Y-%m-%d}", "w": res["w"], "m": res["m"], "range": res["range"], "items": res["items"],
           "source": source, "auto": True, "fetched_at": datetime.now(KST).isoformat(timespec="seconds"),
           "checked": closes is not None, "counts": res["counts"], "dropped": res["dropped"][:30]}
    NEWS_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    ups = sum(1 for i in res["items"] if i["dir"] == "up")
    return (f"뉴스: {'네이버' if source == 'naver' else '구글'} 기사 {res['counts']['week_articles']}건 → {len(res['items'])}건 "
            f"(약세 {ups} : 강세 {len(res['items']) - ups}) · 기울기 1주 {res['w']:+d} · 1개월 {res['m']:+d}"
            + (f" · 옛 기사 · 확인 안 되는 기사 {res['counts']['dropped']}건 뺌" if res["counts"]["dropped"] else ""))
