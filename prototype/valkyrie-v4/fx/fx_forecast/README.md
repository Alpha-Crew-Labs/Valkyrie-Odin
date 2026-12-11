# fx_forecast — 원/달러 방향·범위 전망 (채권리서치 원달러 Quant 모델 (2))

서울 외환시장 원/달러 종가(15:30)의 1일·1주·1개월·3개월 뒤 방향 확률과 범위(분위수), 단기 적정가(STFV)·요인 분해·시나리오,
펀더멘털 패널(국제수지·실질실효환율·연간 달러 순공급 — 확률에는 넣지 않는 맥락 정보).
담당 정희강. 이 폴더는 담당자 원본 프로젝트의 공개 사본이다 (`../sync_from_owner.py`, 목록은 `../allowlist.json`).

| 실행 (prototype/valkyrie-v4 에서) | 방법 |
|---|---|
| VALKYRIE 입력 만들기 | `python pipeline/collect_fx.py --only forecast` |
| 대시보드 (포트 8505) | `python -m streamlit run fx/fx_forecast/app_fx.py --server.port 8505` |
| 보고용 HTML 리포트 | `python fx/fx_forecast/run_fx.py --report --no-excel` → `fx/fx_forecast/outputs/` (`--standalone` = 차트 라이브러리 포함, 인터넷 없는 PC용) |
| 시험 | `python -m pytest fx/fx_forecast/tests -q` (합성 데이터, 네트워크 불필요) |

키: `prototype/valkyrie-v4/.env` 의 `ECOS_API_KEY`(필수), `FRED_API_KEY`(미 국채 폴백용, 선택). 코드는 환경변수를 먼저 읽는다.

## 데이터 (서울 15:30 시점에 알려진 값만)
- ECOS: 원/달러 종가·시가·고가·저가(731Y003), 국고채 3·10년(817Y002), 국제수지(301Y013), KOSPI·외국인 순매수(802Y001 — 한국거래소 작성 표라 캐시는 저장소에 없고 실행할 때 받는다)
- 미 재무부 수익률곡선 CSV(키 없음, 실패 시 FRED DGS2/DGS10), BIS 실효환율(SDMX, 키 없음)
- Yahoo(DXY·S&P500·SOX·VIX·브렌트·위안·엔·대만달러) — 키 없이 실행할 때 받는다. 재배포 조건 때문에 캐시는 저장소에 없다.
- 서울외국환중개 스왑·CRS/IRS — 외화자금 참고 탭 전용(모형 미사용), 캐시는 저장소에 없다.
- 공개 사이트의 (2) 리포트(`web/fx/report.html`)는 `pipeline.run(reference_panels=False)`로 만든다: 외화자금·스왑과 달러인덱스 참고 패널을 받지도 그리지도 않는다. 전망 숫자는 같다.
- 국제수지 나우캐스트: 담당자 PC의 `bop_nowcast` 결과 저장본(`data_cache/bop/live.json`)을 쓴다.

## 모형 (fxnow/)
| 파일 | 역할 |
|---|---|
| `features.py` | 방향 신호 6개(부호 고정) · 시계별 가중 · STFV 롤링 2년 회귀 · 요인 분해 |
| `vol.py` | GARCH(1,1) 50% + EWMA(.94/.99) 50% → h일 누적 분산 |
| `engine.py` | 점수→확률 보정(최근 8년, 절편 0, 음수면 판단 보류) · 경험분위수 범위 · 팬차트 · 시나리오 |
| `backtest.py` | 2010~ 표본외(매월 재보정) — 결과 `data_cache/backtest` |
| `funding.py`, `fundamentals.py`, `dxy.py` | 외화자금 · 펀더멘털 · 달러인덱스 범위 패널 (참고, 확률 미반영) |
| `charts.py` / `narrative.py` / `export.py` / `howto.py` | 차트 · 한글 해설 · 엑셀/HTML · 해석 방법 문구 |

## 검증 (2010-01 ~ 2026-10 표본외)
| 시계 | 방향 적중(판단일) | 판단 비중 | AUC | 80% 범위 적중 |
|---|---|---|---|---|
| 1일 | 52.4% | 47% | 0.520 | 79.5% |
| 1주 | 54.3% | 62% | 0.549 | 80.3% |
| 1개월 | 59.8% | 57% | 0.590 | 81.4% |
| 3개월 | 53.5% | 61% | 0.526 | 78.6% |

한계: 개입·국민연금 헤지·지정학 이벤트는 모형 밖이다. 견고한 방향 신호는 위험프리미엄(주가·VIX) 하나이고, 적정가 괴리는 설명·시나리오용이다.
연구 기록(117개 변형 검정, 운영 신호를 이긴 것 0개)은 담당자 원본 프로젝트에만 있다.
