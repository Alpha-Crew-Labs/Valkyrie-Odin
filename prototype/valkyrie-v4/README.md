# VALKYRIE v4 — 질문으로 시작하는 운용역 의사결정 오토파일럿

`prototype/valkyrie-v4`는 v3(정적 프로토타입)를 기준으로 **실데이터 파이프라인 + 로컬 서버 + 담당자 모델 결합 + AI 어시스턴트**를 얹은 현재 활성 버전입니다.
해커톤 시연은 이 폴더를 로컬에서 실행합니다.

```text
질문 하나 → MACRO → RATES → EQUITY 체인 재계산 → 데스크별 액션 플랜 (무엇을 · 얼마나 · 왜)
```

## 실행

요구 사항: Python 3.11 이상. Windows는 `run.ps1`, 어느 OS든 `run_all.py` (회사 서버 이전은 저장소 루트 [`MIGRATION.md`](../../MIGRATION.md)).

```powershell
cd prototype/valkyrie-v4
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env        # 키를 채운다 (없어도 스냅샷으로 동작)

.\run.ps1                     # 수집 → 모델 → 스냅샷 → 검사 → 서버  http://127.0.0.1:4134/
.\run.ps1 -Offline            # 수집 생략 · 서버 자동 갱신 끔 (시연 당일 / 네트워크 없음)
.\run.ps1 -ServeOnly          # 서버만
.\run.ps1 -Team               # LAN 공개 (팀원이 http://<내부IP>:4134 로 접속)

python run_all.py                  # 어느 OS든: 같은 파이프라인 + 서버 + 담당자 앱(8501·8505·8511·8512·8765)
python run_all.py --host 0.0.0.0   # 서버로 쓸 때 (다른 PC가 http://<서버 이름>:4134 로 접속)
```

서버 없이 `web/index.html`을 직접 열면 `web/data/bundle.js` 오프라인 번들로 동작합니다.

## 온라인 (GitHub Pages)

정본 주소: **https://alpha-crew-labs.github.io/Valkyrie-Odin/** (소개 페이지 `/intro/`)

- `.github/workflows/pages.yml`이 `web/`을 사이트 루트로 배포합니다. 배포 때마다 GitHub Actions에서 `pipeline/collect_naver.py` → `collect_research.py` → `collect.py` → (평일 16시 이후 하루 한 번 `collect_fx.py`) → `model.py` → `snapshot.py` → `check.py`를 다시 돌려 `web/data/bundle.js`를 새로 만듭니다. 공개 화면은 최신 EOD 날짜로 열립니다 (D-019). 어느 단계든 실패하면 커밋된 번들을 그대로 배포합니다 (값을 지어내지 않음).
- 갱신 주기 (Pages 한도를 아끼는 구성): 한국 장중(평일 KST 09–16시) 30분마다 시장 타일만, 장마감 17:07 KST에 전체 갱신, 평일 저녁·밤 3시간마다 전체 갱신, 주말 하루 3회, 그리고 main 푸시 때.
- 일별 시계열은 키 없이도 움직입니다: FRED는 공개 CSV, 국고 3Y/10Y·회사채 AA-·기준금리는 공개 시장금리 최신값을 장마감 후 그날 종가로 이어붙이고, KOSPI/KOSDAQ 종가는 수집한 OHLCV에서 가져옵니다. 전체 갱신마다 이 CSV들을 (원/달러 모델이 돈 날은 `data/40_FX/fx_models.json`과 `web/fx/` 두 화면도) `[skip ci]` 커밋으로 main에 보존하므로, GitHub 예약 실행이 늦거나 빠져도 공개 체인이 끊기지 않습니다. 저장소 시크릿 `ECOS_API_KEY` / `FRED_API_KEY`를 넣으면 원천(ECOS·FRED API, KOSPI/KOSDAQ은 ECOS 802Y001)으로 대체되고 KR CPI·GDP(월·분기)도 갱신됩니다.
- 화면 상단 Mode가 `WEB · …`이면 웹 스냅샷, `LOCAL SERVER`면 로컬 서버입니다. Mode에 마우스를 올리면 번들 빌드 시각이 보입니다.
- 가볍게: 첫 로딩은 최신 날짜 번들만 받고(`web/data/bundle.js`), 과거 스냅샷 5개(`web/data/snap_<date>.js`)는 타임라인·REPLAY에서 필요할 때 또는 유휴 시간에 불러옵니다. `/v4/`는 리다이렉트, 웹에서는 외부 도구 상태 확인을 5분에 한 번만 합니다.
- 모바일(≤760px, `web/css/mobile.css`): 세로 레이아웃으로 홈 → 판단 시트가 바로 열리고, 체인은 옆으로 넘겨 보며(17개 노드를 축소하지 않음), 노드를 누르면 노드 인사이트, INSPECTOR는 전체 화면 시트로 열립니다. ODIN 바·리서치 레일·호버 툴팁은 폰에서 숨깁니다.

| 웹 스냅샷에서 되는 것 | 로컬 서버(run.ps1)에서만 |
|---|---|
| 인텔리전스 체인 · 노드 인사이트 · 수준 게이지 · 온도계 | 임의 충격 What-If (`/api/state`) |
| SHOCK 프리셋 What-If · 유사 국면 · 판단 로그 · 리플레이 5개 시점 | 판단 기록 · 보유 기록 · ODIN 발간 승인 |
| 준비 질문 3개 · 브리핑 플레이어 · 주목 섹터 · 시장 보드(마지막 수집) | 자연어 AI 어시스턴트(Claude) · 실시간 시세 폴링 · 자산별 뉴스 |
| 담당 모델 판정 (8501 · 8511 · 8512 · FX) · 원/달러 (1)·(2) 화면 (`fx/teamlead.html` · `fx/report.html`) | 담당자 Streamlit 앱 링크 · Weekly 보고서 |

담당자 모델(연구 스택)은 별도 Streamlit 앱입니다. v4는 이 앱들의 산출물을 **입력**으로 읽습니다.

| 포트 | 앱 | 담당 | 실행 |
|---|---|---|---|
| 8501 | QUANT MACRO TERMINAL (FRED) · Weekly Updates 보고서 | 정희강 | `.\macro\run_macro.ps1` |
| 8511 | 채권 위기 진단 · 액션 플랜 (Kim filter · 변동성 타깃) | 정훈 | `.\run_bond_app.ps1` |
| 8512 | 주식 시장 진단 · 액션 플랜 | 김유찬 | `.\.venv\Scripts\streamlit.exe run equity\explainer_app.py --server.port 8512` |
| 8505 | 원/달러 전망 대시보드 — 채권리서치 원달러 Quant 모델 (2) | 정희강 | `.\.venv\Scripts\streamlit.exe run fx\fx_forecast\app_fx.py --server.port 8505` (아래 FX) |

`python run_all.py`는 위 앱 4개와 v3 기준본(8765)을 함께 띄웁니다 (로그 `logs/<이름>.log`).

## FX — 원/달러 담당 모델 (D-018, D-019)

정희강의 FX 프로젝트 두 개를 **체인 밖 담당 모델**로 붙였다. 온톨로지(17 / 24)는 그대로이고, 숫자는 모두 원래 모델이 계산한 값이다.
두 프로젝트의 공개 사본이 `fx/`에 있다 (허용 목록 `fx/allowlist.json`, 자세한 내용은 [`fx/README.md`](./fx/README.md)).

| 모델 | 화면 이름 | 무엇을 | 검증 (표본외) |
|---|---|---|---|
| fx_forecast | 채권리서치 원달러 Quant 모델 (2) | 서울 15:30 종가의 1주·1개월·3개월 상승확률, 50%·80% 범위, 단기 적정가(STFV), 주된 동인 | 2010~ 1개월 판단일 적중 약 60% · 50% 범위 적중 약 52% |
| fx_teamlead | 채권리서치 원달러 Quant 모델 (1) | v11 적정환율(지수 가중 회귀 · 매주 재추정)과 괴리, 모멘텀 1주·1개월, 주간 점수판 | 2023~ 괴리 RMSE 약 27원 |

- 실행: `python pipeline/collect_fx.py` → `data/40_FX/fx_models.json`. `run.ps1` · `run_all.py`가 자동으로 돌리고, 서버는 평일 16시 이후 하루 한 번 다시 돌린다. GitHub 배포도 평일 16시 이후 하루 한 번 돌려 결과를 main에 보존한다.
- 코드 위치: `.env`의 `FX_FORECAST_DIR` · `FX_TEAMLEAD_DIR`가 비어 있으면 `fx/` 사본, 담당자 PC에서는 원본 폴더가 우선한다. 키는 `.env`의 `ECOS_API_KEY` · `FRED_API_KEY`를 환경변수로 넘긴다.
- 결과 파일에는 공개 자료로 계산한 숫자만 들어간다 (키·로컬 경로·벤더 원자료 없음 — `check.py`가 확인).
- 공개 화면 두 개: (1) `web/fx/teamlead.html` — `valkyrie/fx_page.py`가 결과 파일로 새로 그린 VALKYRIE 화면 (원본 디자인·로고 없음). (2) `web/fx/report.html` — fx_forecast 보고용 리포트의 공개판. `FX_PUBLIC_REPORT=1`(GitHub 배포가 켬)이면 서울외국환중개 스왑·CRS·IRS와 달러인덱스 참고 패널을 빼고 만든다. 두 패널은 모형 입력이 아니라 전망 숫자는 같다. 회사 서버는 이 값을 비워 두면 전체 리포트를 만든다. 둘 다 원/달러 모델이 돌 때 다시 만들어진다. 서버의 `/fx/teamlead` · `/fx/report`는 담당자 원본 출력물이 있으면 그것을, 없으면 이 두 화면을 보여 준다.
- 화면: 매크로 판단 근거 줄, 매크로 데스크 액션 플랜, 연준·한은 노드 인사이트(1개월 범위 막대), RESEARCH STACK, 리서치 레일 (1)·(2), 브리핑, AI 답변(`[FX 정희강]`). What-if 충격에는 반응하지 않는다고 화면과 AI가 표시한다.

## 구조

```text
valkyrie-v4/
├─ run.ps1                 원클릭 실행 (collect → model → snapshot → check → server)
├─ run_all.py              어느 OS든 한 번에: 같은 파이프라인 + 서버 + 담당자 앱 (회사 서버 진입점, MIGRATION.md)
├─ server.py               로컬 HTTP 서버 (표준 라이브러리) · /api/* · 1시간마다 EOD 재수집 · NAVER 하루 3번 · FX 하루 1번
├─ valkyrie/               엔진 (결정론적 계산)
│  ├─ ontology.py          17 객체 / 24 관계 · β와 근거(basis) · 의사결정 의미(meaning)
│  ├─ engine.py            체인 상태 · What-If 충격 전파 · 5개 시점 스냅샷
│  ├─ risk.py              노드 수준(1년 백분위, 전망 아님) · 스트레스 온도계
│  ├─ tools.py             8501 / 8511 / 8512 / FX 담당자 모델 읽기 → anchors (입력, 충돌 없음)
│  ├─ fx.py                원/달러 담당 모델 리더 (data/40_FX · 그날까지 값만 · 체인 밖, D-018)
│  ├─ fx_page.py           원/달러 (1) 공개 화면 web/fx/teamlead.html (결과 파일로 그림, D-019)
│  ├─ plan.py              데스크별 액션 플랜 (듀레이션 · 선물 계약 · 주식 비중 · CB/IPO 스탠스)
│  ├─ briefing.py          매시 브리핑 (템플릿 · 숫자는 엔진만)
│  ├─ live.py  news.py     NAVER 실시간 시세 · 수급 · 일정 / Google News RSS
│  ├─ watch.py             주목 섹터 · 테마 · 종목 자동 선정 (규칙 기반)
│  ├─ ai.py                AI 어시스턴트 (Claude) — 해석 · 시나리오 선택 · 설명만, 숫자는 도구 결과만
│  ├─ command.py           키워드 라우터 (API 키 없을 때 폴백)
│  ├─ decisions.py book.py 의사결정 로그 · 보유 기록
│  └─ paths.py             경로 · .env 로딩
├─ pipeline/
│  ├─ collect.py           ECOS · FRED → data/00_RAW
│  ├─ collect_naver.py     NAVER 증권 (시세 · 수급 · 업종 · 일정 · 뉴스)
│  ├─ collect_research.py  CB Zero Finder · 38커뮤니케이션 · NAVER 재무
│  ├─ collect_fx.py        원/달러 담당 모델 2개 실행(읽기 전용) → data/40_FX/fx_models.json + web/fx 두 화면
│  ├─ model.py             data/10_MODEL (daily · ipo · cb · macro_model)
│  ├─ snapshot.py          data/20_SNAPSHOT + web/data/bundle.js (오프라인 번들)
│  └─ check.py             수용 검사
├─ web/                    UI (순수 JS · SVG · CSS) — 홈(질문창) · 체인 · 판단 · 브리핑 · ODIN 레일 · SITREP
│  └─ fx/                  원/달러 (1)·(2) 공개 화면 (teamlead.html · report.html)
├─ macro/  bond/  equity/  담당자 모델 앱 (8501 · 8511 · 8512)
├─ fx/                     원/달러 담당 모델 2개 공개 사본 (fx_forecast :8505 · fx_teamlead) · allowlist.json · sync_from_owner.py
├─ data/
│  ├─ 00_RAW/              공개 원천 (ECOS · FRED · NAVER · DART CB · 38)
│  ├─ 10_MODEL/            모델 테이블
│  ├─ 20_SNAPSHOT/         리플레이 스냅샷 (고정 5개 + 최신 EOD) · 의사결정 로그 샘플
│  ├─ 30_BOND/             채권 파이프라인 산출물
│  ├─ 40_FX/               원/달러 담당 모델 산출물 (최신 + 2023-06~ 일별 PIT 기록)
│  └─ state/               (gitignore) 런타임 기록 — 의사결정 · 보유 · AI 질문 로그
├─ demo/                   시연 영상 파이프라인 (record → compose) · SCRIPT.md 발표 스크립트
├─ intro/                  소개 페이지 (단일 HTML)
└─ docs/DECISIONS.md       금융 로직 · 온톨로지 · 데이터 출처 변경 이력 (D-001 ~)
```

## 핵심 원칙 (CLAUDE.md 준수)

- **결정론적 계산.** 모든 숫자는 `valkyrie/*.py`가 만든다. LLM은 질문 해석 · 시나리오 선택 · 설명만 한다 (`docs/DECISIONS.md` D-008).
- **담당자 모델은 입력.** 8501 · 8511 · 8512의 판단은 `Tools.anchors()`로 엔진에 들어간다. 비교 대상이 아니므로 "충돌"이 없다 (D-011, D-013).
- **수준 ≠ 전망.** 노드 게이지는 최근 1년 백분위(현재 수준)이고, 대응은 액션 플랜이 말한다 (D-010).
- **β는 데이터 근거.** 관계마다 회귀 결과 또는 전문가 사전값을 `basis`로 표기한다 (D-012).
- **스냅샷 폴백.** 모든 외부 호출은 실패 시 디스크 스냅샷으로 떨어지고 LIVE / FILE / SNAPSHOT / STALE로 표시된다 (D-007).

## 데이터와 비밀값

- 이 폴더의 데이터는 공개된 곳에서 받습니다: 한국은행 ECOS, FRED, NAVER 증권, DART(CB Zero Finder), 38커뮤니케이션, 미 재무부, BIS. 공개돼 있어도 재배포 조건은 출처마다 다르므로, 회사 서버로 옮길 때 각 출처의 이용 조건을 확인합니다.
- `fx/` 아래는 허용 목록(`fx/allowlist.json`)에 있는 파일만 올라갑니다. 블룸버그 원자료, 원본 화면 디자인, 재배포가 안 되거나 조건이 불명확한 캐시(Yahoo · 서울외국환중개 · SEIBro · FreeSIS · 관세청 · 한국거래소가 작성한 ECOS 표 802Y001)는 빼고 실행할 때 받습니다. 이 제외 목록은 `scripts/public_repo_guard.py`의 `FX_DENY`에 고정돼 있어 허용 목록으로 넓힐 수 없습니다.
- 키는 `.env`에만 둡니다 (`.env.example` 참고). 서버만 읽고 브라우저에는 전달되지 않습니다.
- `data/state/`, `demo/_work/`, `demo/_vendor/`, `demo/out/`, `macro/reports/`, `logs/`는 로컬 전용이며 커밋하지 않습니다.
- 자세한 기준은 저장소 루트의 [`docs/DATA_POLICY.md`](../../docs/DATA_POLICY.md).

## 관련 문서

- [`docs/DECISIONS.md`](./docs/DECISIONS.md) — 금융 로직 변경 이력
- [`demo/SCRIPT.md`](./demo/SCRIPT.md) — 시연 영상 · 발표 스크립트
- [`bond/README.md`](./bond/README.md) — 채권 위기 진단 파이프라인
