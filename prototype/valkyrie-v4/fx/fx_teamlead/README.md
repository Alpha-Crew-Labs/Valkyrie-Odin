# fx_teamlead — v11 적정환율 · 모멘텀 (채권리서치 원달러 Quant 모델 (1))

해외채권운용팀장님의 v11 원/달러 모형(적정환율 모니터 · 방향 시그널)을 공개 자료로 다시 계산하는 프로젝트의 공개 사본이다.
VALKYRIE는 계산 결과만 쓴다 (`pipeline/collect_fx.py --only teamlead` → `data/40_FX/fx_models.json`).
공개 화면은 VALKYRIE가 새로 그린다 (`valkyrie/fx_page.py` → `web/fx/teamlead.html`). 원래 HTML 화면(원본 디자인 · 회사 로고)은
`template/` 두 파일이 있어야 만들어지며, 이 파일은 공개하지 않는다.

## 모형
- 변수 11개, 2007년~ 지수 가중 최소제곱, 매주 마지막 영업일 재추정. 반감기는 {1, 1.5, 2, 3, 5, 10년, 없음} 가운데 2010~2022 괴리 RMSE 최소.
  뉴이-웨스트(20) 표준오차, 국제수지는 그달 말 + 40일 시차.
- 검증: 되돌림(실제가 메운 몫), 랜덤워크 대비 RMSE 비 · Clark-West t, 2022년까지 고정 OLS.
- 모멘텀: 6개 지표 5일 변화 z × 표본 안 부호(1주), 환율 20일 변화 z × 부호(1개월), 적중률, 세기 백분위. '강' 기준선 = 2022년까지 |점수| 상위 20%, '약' 상위 50%.
- 점수판 신호: 변동이 최근 1년 주간 변동 표준편차의 0.5배를 넘으면 그 방향, 순수출은 직전 발표 대비 증가분 부호.
- 뉴스 칸: `inputs/news.json` (기사 제목 단어 규칙으로 분류 — LLM 판단 아님, `leadfx/news_auto.py`). 10일 넘게 오래되면 기울기 0.

## 자료
| 변수 | 출처 |
|---|---|
| 원/달러 15:30 종가, 국고채 1·2·3년, 외국인 순매수, 국제수지 | ECOS (키 필요, 캐시 포함) |
| 미 2년 국채 | FRED (키 있으면 API, 없으면 공개 CSV, 캐시 포함) |
| 달러인덱스, S&P500, 코스피 | Yahoo (키 없음, 실행할 때 받음) |
| 개인 미국주식 결제 · 관세청 월간/10일 속보 · 외국인 채권 순매수(점수판) | SEIBro · tradedata.go.kr · FreeSIS (키 없음, 실행할 때 받음) |

접속이 막힌 곳이 있으면 그 자료만 직전 캐시로 계산하고 결과에 오래된 자료로 표시한다 (`stale_sources`).

## 실행 (prototype/valkyrie-v4 에서)
- VALKYRIE 입력: `python pipeline/collect_fx.py --only teamlead`
- 단독 실행(원래 화면, 사내 전용): `template/`를 둔 뒤 `python fx/fx_teamlead/run_lead.py --refresh`
- 키: `prototype/valkyrie-v4/.env` 의 `ECOS_API_KEY` (collect_fx가 환경변수로 넘긴다). 키 파일(`ecos_key.cfg`)은 만들지 않는다.
