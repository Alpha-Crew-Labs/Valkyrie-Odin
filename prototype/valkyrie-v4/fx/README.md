# fx — 원/달러 담당 모델 2개 (MACRO · 정희강)

VALKYRIE의 원/달러 숫자는 이 폴더의 두 프로젝트가 계산한다. VALKYRIE는 결과 파일(`data/40_FX/fx_models.json`)만 읽는다 (D-018, D-019).

| 폴더 | 화면 이름 | 하는 일 |
|---|---|---|
| `fx_forecast/` | 채권리서치 원달러 Quant 모델 (2) · :8505 앱 | 서울 15:30 종가의 1일·1주·1개월·3개월 방향 확률과 50·80·95% 범위 (2010~ 표본외 보정), 단기 적정가, 펀더멘털 패널 |
| `fx_teamlead/` | 채권리서치 원달러 Quant 모델 (1) | v11 적정환율 (지수 가중 최소제곱, 매주 재추정) · 괴리 · 1주/1개월 모멘텀 · 주간 점수판 |

공개 화면:
- (1) `web/fx/teamlead.html` — `valkyrie/fx_page.py`가 `fx_models.json`으로 새로 그린 VALKYRIE 화면. `collect_fx.py`와 `snapshot.py`가 돌 때마다(배포 포함) 다시 만든다.
- (2) `web/fx/report.html` — `fx_forecast`의 보고용 리포트. 이 폴더의 사본으로 `collect_fx.py`가 만든다 (GitHub 배포는 평일 하루 한 번, 회사 서버는 서버가 돌 때 하루 한 번). 키 · 벤더 · 회사명 · 로컬 경로 검사를 거친다.
  - 공개용(`FX_PUBLIC_REPORT=1`, GitHub 배포가 켠다): 외화자금·스왑(서울외국환중개 호가)과 달러인덱스(Yahoo) 참고 패널을 빼고 만든다. 원자료 재배포 조건 때문이며, 두 패널은 모형 입력이 아니라 전망 숫자는 같다. 이 출처 이름이 남은 페이지는 `collect_fx.py` · `pipeline/check.py` · 저장소 검사가 막는다.
  - 회사 서버는 이 값을 비워 두면 담당자 PC와 같은 전체 리포트가 나온다 (서버 안에서만 보이고 git에 올리지 않는다).
  - 담당자 PC의 원본 리포트는 옮기지 않는다 (`sync_from_owner.py`는 코드와 캐시만 복사).

## 실행

키는 `prototype/valkyrie-v4/.env`에만 둔다 (`ECOS_API_KEY` 필수 — 원/달러 종가와 실행할 때 받는 한국거래소 작성 표(802Y001: KOSPI · 외국인 순매수), `FRED_API_KEY` 선택 — 미 국채 폴백과 외화자금 패널). `collect_fx.py`가 두 프로젝트에 환경변수로 넘긴다.
이 폴더에 `ECOS API.txt` 같은 키 메모를 만들지 않는다 (두 프로젝트가 상위 폴더 = 이 폴더에서 키 메모를 찾는다. `.gitignore`와 저장소 검사가 막는다).

```bash
cd prototype/valkyrie-v4
python -m pip install -r requirements.txt          # fx/requirements.txt 포함
python pipeline/collect_fx.py --refresh     # 두 모델 실행 → data/40_FX/fx_models.json (처음 받은 뒤에는 --refresh: 캐시 시각이 체크아웃 시각이라)
python -m streamlit run fx/fx_forecast/app_fx.py --server.port 8505   # (선택) 대시보드
python fx/fx_forecast/run_fx.py --report --no-excel                   # (선택) 리포트 → fx/fx_forecast/outputs/ (collect_fx.py는 web/fx/report.html로 바로 만든다)
FX_PUBLIC_REPORT=1 python pipeline/collect_fx.py --repo                # 공개용 (2) 페이지를 손으로 다시 만들 때 (PowerShell: $env:FX_PUBLIC_REPORT="1")
```

`.env`의 `FX_FORECAST_DIR` · `FX_TEAMLEAD_DIR`가 비어 있으면 이 폴더의 사본을 쓴다. 담당자 PC에서는 원본 프로젝트 폴더를 넣어 원본이 우선한다.

인터넷 접속: ecos.bok.or.kr, home.treasury.gov, api.stlouisfed.org, fred.stlouisfed.org, stats.bis.org, query1.finance.yahoo.com (예비 query2), www.smbs.biz (HTTP 80, 키 없음, 공개용 리포트를 만들 때는 접속하지 않는다),
fx_teamlead는 추가로 seibro.or.kr, tradedata.go.kr, freesis.kofia.or.kr (키 없음, 실행할 때 받는다).
국제수지 나우캐스트(리포트 참고 패널)는 담당자 PC의 별도 프로젝트(`bop_nowcast`)라 이 폴더에는 마지막 저장본(`data_cache/bop/live.json`)만 있다. 리포트 '데이터 상태'에 저장본 사용으로 표시된다.

## 저장소에 있는 것 / 없는 것

`allowlist.json`이 공개 목록이다 (패턴의 `*`는 한 폴더 안만). 그 밖의 파일은 `scripts/public_repo_guard.py`가 막는다. fx/ 아래는 기본 차단이고, 가드 안의 고정 금지 목록(`FX_DENY`)은 `allowlist.json`을 넓혀도 풀리지 않는다.

| 있음 | 없음 (이유) |
|---|---|
| 두 프로젝트의 코드 (`fxnow/`, `leadfx/`, 실행 파일, fx_forecast 시험) | 블룸버그 원자료와 그 수집 코드 (라이선스) |
| 한국은행이 작성한 ECOS 표 캐시(원/달러 731Y003, 국고채 817Y002, 국제수지 301Y013), FRED 2개 시리즈(RIFSPPFAAD90NB, DGS2), 미 재무부, BIS | 한국거래소가 작성한 ECOS 표(802Y001: KOSPI · 외국인 순매수 — 재배포에 거래소 허락 필요 → 실행할 때 받음) |
| fx_forecast 표본외 백테스트 기록, 국제수지 나우캐스트 저장본 | Yahoo · 서울외국환중개 · 연구용 캐시 (재배포 불가 또는 불명확 → 실행할 때 받음, 공개 리포트에서도 그 패널은 뺀다) |
| 입력값 2개 (`manual_inputs.json`, 자동 뉴스 `news.json`) | SEIBro · FreeSIS · 관세청 캐시 (이용 조건 미확인 → 실행할 때 받음) |
| | 원본 화면 디자인(`template/`)과 글꼴, 로고, 출력물(`outputs/`) |
| | 키 파일, 키를 넣은 공유 묶음, 이 PC 전용 bat · 작업 스케줄러 스크립트 |

공개 리포트의 '데이터 상태' 표에서 Yahoo 항목과 한국거래소가 작성한 표(802Y001: KOSPI · 외국인 순매수)는 출처 · 기준일 · 상태만 보이고 값 칸은 '공개본 생략'이다 (회사 서버의 전체 리포트에는 값이 나온다). `collect_fx.py`와 `pipeline/check.py`가 값이 남은 공개 페이지를 막는다. 두 화면의 다른 곳에는 이 자료로 계산한 신호 값만 나온다.

각 프로젝트 README의 데이터 표('캐시 포함' 등)는 담당자 PC 기준이다. 저장소 사본에는 위 '없음' 열의 캐시가 없어서 첫 실행 때 받는다 (802Y001은 ECOS 키 필요).

fx_teamlead의 원래 HTML 화면(원본 디자인)은 `template/` 두 파일이 있어야 만들어진다. 이 파일은 공개하지 않는다.
사내 서버에서 원래 화면이 필요하면 사내 경로로 받은 `template/`를 `fx/fx_teamlead/template/`에 두고 `python run_lead.py`를 실행한다 (git에 올리지 않는다). 그러면 서버의 `/fx/teamlead`가 그 화면을 먼저 보여 준다.

## 담당자 갱신 (담당자 PC)

```bash
python pipeline/collect_fx.py                 # 원본 프로젝트로 계산 (.env의 FX_*_DIR)
python fx/sync_from_owner.py                  # 미리 보기: 추가 · 변경 · 삭제 목록
python fx/sync_from_owner.py --apply          # 복사 + SYNC_MANIFEST.json
python ../../scripts/public_repo_guard.py --untracked
```

- 단방향이다: 원본 → 저장소. 저장소 사본을 고치지 말고 원본을 고친 뒤 동기화한다.
- 파일마다 저장소 검사 규칙과 이 PC 키 값 일치 검사를 거친다. 하나라도 걸리면 아무것도 쓰지 않고 멈춘다.
- 코드와 캐시는 PR을 나눈다 (fx_forecast 캐시를 갱신하면 parquet 1.7MB 안팎이 바뀐다 — 캐시는 월 1회 정도면 충분).
- (2) 리포트는 동기화로 옮기지 않는다. 다음 GitHub 배포가 공개용으로 다시 만든다 (급하면 위 `FX_PUBLIC_REPORT=1 ... --repo`).

저장소에 있는 자료 캐시의 출처: 한국은행 ECOS(한국은행 작성 표), 미 재무부, FRED(세인트루이스 연준), BIS. 숫자는 모두 담당자 모델이 계산했다.
