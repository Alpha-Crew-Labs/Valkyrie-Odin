# VALKYRIE 회사 서버 이전 안내

IT 개발팀이 이 저장소만으로 VALKYRIE v4를 회사 서버에 설치하고 계속 운영할 수 있도록 정리한 문서입니다.

- 저장소: https://github.com/Alpha-Crew-Labs/Valkyrie-Odin
- 공개 사이트 (서버 없는 정적 버전): https://alpha-crew-labs.github.io/Valkyrie-Odin/
- 설치 대상 폴더: `prototype/valkyrie-v4`

## 1. 무엇을 옮기나

- 채권운용본부 리서치용 웹 화면입니다. 공개 경제·시장 데이터로 매크로 → 금리 → 주식 판단을 계산해 보여 줍니다.
- 회사 서버에서는 공개 사이트와 같은 화면에 서버 기능이 더해집니다. AI 질의, 실시간 시세, 담당자 분석 앱 4개, 판단 기록입니다.
- DB는 없습니다. 모든 자료는 `prototype/valkyrie-v4/data/` 아래 파일입니다.
- 코드, 데이터, 실행 스크립트가 모두 저장소에 있습니다. 서버에서 따로 넣을 것은 API 키(`.env`)뿐입니다.

## 2. 구성

| 포트 | 프로세스 | 내용 | 필요 여부 |
|---|---|---|---|
| 4134 | `server.py` | 메인 화면, `/api/*`, 데이터 자동 갱신 | 필수 |
| 8501 | Streamlit `macro/app.py` | 매크로 터미널 | 선택 |
| 8505 | Streamlit `fx/fx_forecast/app_fx.py` | 원/달러 전망 대시보드 | 선택 |
| 8511 | Streamlit `bond/explainer_app.py` | 채권 위기 진단 | 선택 |
| 8512 | Streamlit `equity/explainer_app.py` | 주식 시장 진단 | 선택 |
| 8765 | `run_all.py` 안의 작은 정적 서버 | 이전 버전(v3) 정적 화면. `prototype/valkyrie-v3/` 폴더만 보여 줌 | 선택 |

- `run_all.py` 하나가 전부 띄웁니다. 순서는 데이터 수집 → 모델 → 스냅샷 → 검사 → 서버와 앱입니다.
- `server.py`는 파이썬 표준 라이브러리 HTTP 서버입니다. IIS나 nginx 같은 웹 서버가 없어도 됩니다.
- 화면 왼쪽 리서치 레일은 앱을 `http://<사용자가 접속한 서버 주소>:<포트>/`로 엽니다. 사용자 PC에서 위 포트에 접속할 수 있어야 합니다 (7장).

## 3. 서버 요구 사항

| 항목 | 내용 |
|---|---|
| OS | Windows Server 또는 Linux. 같은 명령으로 동작합니다 |
| Python | 3.11 이상, 3.12 권장 |
| 시간대 | 한국 표준시. 수집과 갱신 시각을 서버 시간으로 셉니다. Linux에서 `TZ`가 비어 있으면 `run_all.py`가 `Asia/Seoul`로 맞춥니다. Windows는 서버 시간대를 서울로 두세요 |
| 메모리 | 2GB 이상. 실측 상주 메모리는 서버와 앱 5개를 합쳐 약 400MB |
| 디스크 | 저장소 약 40MB, 가상환경 약 1GB, 로그 |
| 네트워크 | 외부 HTTPS(443) 아웃바운드. `www.smbs.biz` 하나만 HTTP(80) (8장 목록) |
| 선택 | Chrome 또는 Edge. 매크로 앱의 Weekly 보고서 PDF 변환에만 씁니다 |

## 4. 설치

### Linux

```bash
cd /opt
git clone https://github.com/Alpha-Crew-Labs/Valkyrie-Odin.git
cd Valkyrie-Odin/prototype/valkyrie-v4
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env            # 키를 넣는다 (5장)
.venv/bin/python run_all.py --host 0.0.0.0
```

### Windows Server (PowerShell)

```powershell
cd D:\
git clone https://github.com/Alpha-Crew-Labs/Valkyrie-Odin.git
cd Valkyrie-Odin\prototype\valkyrie-v4
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env          # 키를 넣는다 (5장)
.\.venv\Scripts\python.exe run_all.py --host 0.0.0.0
```

- 가상환경은 `prototype/valkyrie-v4/.venv`에 만드세요. 주식 진단 계산이 이 위치의 Python을 먼저 찾습니다.
- `run_all.py`는 가상환경 Python으로 실행하세요. 모든 하위 프로세스가 같은 Python을 씁니다.
- `--host 0.0.0.0`은 다른 PC의 접속을 받는다는 뜻입니다. `.env`의 `VALKYRIE_HOST`로 고정해도 됩니다.
- 사내망에서 PyPI가 막혀 있으면 사내 미러를 지정하세요: `pip install -i <사내 PyPI 미러> -r requirements.txt`
- 첫 실행은 데이터 수집 때문에 몇 분 걸립니다. 끝나면 상태표가 나옵니다.

```text
VALKYRIE  http://127.0.0.1:4134/   (other PCs: http://<this server's name or IP>:4134/)
  :8501  macro   ok (12 s)
  :8505  fx      ok (10 s)
  :8511  bond    ok (11 s)
  :8512  equity  ok (11 s)
  :8765  v3      ok (2 s)
```

사용자 PC에서 `http://<서버 이름>:4134/`를 엽니다. 화면 위쪽 상태 표시가 `LOCAL SERVER · …`이면 서버 모드로 동작하는 것입니다.

`run_all.py` 옵션:

| 옵션 | 내용 |
|---|---|
| (없음) | 수집 → 모델 → 스냅샷 → 검사 → 서버와 앱 |
| `--offline` | 수집 생략, 서버 자동 갱신 끔 (네트워크 없는 시연용) |
| `--serve-only` | 파이프라인 없이 서버와 앱만 |
| `--no-apps` | 메인 서버(4134)만 |
| `--host`, `--port` | 바인드 주소와 메인 포트 |

## 5. 설정 (.env)

`prototype/valkyrie-v4/.env` 파일입니다. 저장소에는 올라가지 않습니다 (`.gitignore`와 저장소 검사가 막음). 서버만 읽고 브라우저로 보내지 않습니다.

| 이름 | 필요 | 용도 | 없을 때 |
|---|---|---|---|
| `ECOS_API_KEY` | 권장 | 한국은행 ECOS. 국내 금리·물가·GDP, 원/달러 모델 (원/달러 종가, KOSPI·외국인 순매수 표는 실행할 때 받음) | 공개 시장금리로 일부만 갱신. 물가·GDP와 원/달러 모델은 직전 값 유지 |
| `FRED_API_KEY` | 권장 | 미국 지표, 8501 매크로 터미널 | 공개 CSV로 대체. 8501 앱은 키 설정 안내만 나옴 |
| `ANTHROPIC_API_KEY` | 선택 | AI 어시스턴트 (Claude) | 준비된 질문 3개만 키워드로 답함 |
| `VALKYRIE_AI_MODEL` | 선택 | AI 모델. 기본 `claude-opus-5-5` | |
| `VALKYRIE_HOST`, `VALKYRIE_PORT` | 선택 | `run_all.py` 기본값 | `127.0.0.1`, `4134` |
| `FX_FORECAST_DIR`, `FX_TEAMLEAD_DIR`, `FX_PYTHON` | 비워 둠 | 담당자 PC 전용 | 저장소 안 `fx/` 사용 |
| `FX_SKIP` | 선택 | `1`이면 원/달러 단계 생략 | |
| `FX_PUBLIC_REPORT` | 비워 둠 | `1`이면 원/달러 (2) 리포트를 공개 사이트용으로 만듦 (외화자금·스왑과 달러인덱스 참고 패널 제외). GitHub 배포 전용 | 전체 리포트 (담당자 PC와 같음) |

- ECOS 키는 한국은행 ECOS 누리집에서 오픈API 인증키를 신청합니다 (무료).
- FRED 키는 미국 세인트루이스 연준 FRED 누리집에서 신청합니다 (무료).
- Anthropic 키는 회사 Anthropic Console 조직에서 발급합니다 (유료). 질문 1건에 약 0.1~0.2달러입니다 (Opus 5.5 목록가 기준 추정). `VALKYRIE_AI_MODEL=claude-sonnet-5-5`로 바꾸면 약 절반입니다.
- 키가 하나도 없어도 화면은 뜹니다. 저장소에 있는 마지막 데이터로 계산합니다.
- 키는 `.env` 대신 서버 환경변수(systemd `Environment=`, 사내 비밀 관리 도구)로 넣어도 됩니다. 같은 이름이 둘 다 있으면 환경변수가 우선하고, `.env`의 빈 줄(`ECOS_API_KEY=`)은 키가 없는 것으로 봅니다.

## 6. 상시 운영

`run_all.py`를 서비스로 등록합니다. 메인 서버가 죽으면 `run_all.py`가 앱을 정리하고 종료 코드 1로 끝납니다. 서비스 관리자가 다시 띄우면 됩니다.

### Linux (systemd)

`/etc/systemd/system/valkyrie.service`

```ini
[Unit]
Description=VALKYRIE v4
After=network-online.target
Wants=network-online.target

[Service]
User=valkyrie
WorkingDirectory=/opt/Valkyrie-Odin/prototype/valkyrie-v4
ExecStart=/opt/Valkyrie-Odin/prototype/valkyrie-v4/.venv/bin/python run_all.py --host 0.0.0.0
Restart=always
RestartSec=30
Environment=PYTHONIOENCODING=utf-8
Environment=TZ=Asia/Seoul
# 프록시가 필요하면:
# Environment=HTTPS_PROXY=http://<프록시 주소>:<포트>

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now valkyrie
journalctl -u valkyrie -f
```

### Windows Server

사내 표준 서비스 래퍼(NSSM, WinSW 등)가 있으면 그것으로 등록하세요. 실행 정보는 아래와 같고, 종료되면 다시 시작하도록 설정합니다.

- 실행 파일: `D:\Valkyrie-Odin\prototype\valkyrie-v4\.venv\Scripts\python.exe`
- 인수: `run_all.py --host 0.0.0.0`
- 작업 폴더: `D:\Valkyrie-Odin\prototype\valkyrie-v4`

작업 스케줄러만 쓸 때는 부팅 시 실행과 5분 반복을 같이 겁니다. 이미 실행 중이면 새로 시작하지 않으므로, 꺼지면 5분 안에 다시 뜹니다.

```powershell
$dir = "D:\Valkyrie-Odin\prototype\valkyrie-v4"
$act = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\python.exe" -Argument "run_all.py --host 0.0.0.0" -WorkingDirectory $dir
$trg = @(
  (New-ScheduledTaskTrigger -AtStartup),
  (New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5))
)
$set = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName "VALKYRIE" -Action $act -Trigger $trg -Settings $set -User "<서비스 계정>" -Password "<암호>"
```

### 자동 갱신

별도 배치나 cron은 필요 없습니다. 서버가 켜져 있는 동안 스스로 갱신합니다.

| 주기 | 내용 |
|---|---|
| 1시간마다 | ECOS·FRED 수집 → 모델 재계산 → 화면 반영 (재시작 없음) |
| 하루 3번 (07·13·19시) | 네이버 증권 (코스피 종가·수급·업종), 리서치 표본 (CB·IPO·재무) |
| 평일 16시 이후 하루 1번 | 원/달러 모델 2개와 그 화면 (1)·(2) |
| 화면을 볼 때 | 네이버 실시간 시세·뉴스 (짧게 캐시) |

- 갱신 상태: `http://<서버>:4134/api/refresh` (마지막 실행 시각과 단계별 결과)
- 서버를 재시작하면 `run_all.py`가 전체 수집과 검사를 한 번 더 돌립니다. 정기 재시작은 필요 없습니다.
- 채권 위기 진단(8511)의 계산 결과는 자동 갱신 대상이 아닙니다. 앱 왼쪽의 '최신 데이터로 새로고침'(ECOS 키 필요, 1~3분)으로 갱신합니다. ECOS 자료를 받지 못하면 기존 파일을 그대로 둡니다.

### 로그와 백업

- 로그: `prototype/valkyrie-v4/logs/<이름>.log` (server, macro, fx, bond, equity, v3). 계속 쌓이므로 주기적으로 지우거나 로그 순환 도구를 쓰세요.
- 백업 대상: `.env`, 그리고 `prototype/valkyrie-v4/data/state/` (판단 기록, 보유 기록, AI 질문 기록). 둘 다 서버에만 있고 저장소에는 없습니다.
- 나머지 데이터는 다시 수집하면 되므로 백업하지 않아도 됩니다.

## 7. 네트워크 (인바운드)

- 사용자 PC → 서버 TCP 4134, 8501, 8505, 8511, 8512, 8765를 열어 주세요. 앱을 안 쓰면 4134만 열어도 됩니다 (레일의 해당 앱은 OFFLINE으로 보임).
- 리버스 프록시로 한 경로 아래 묶는 방식(예: `/valkyrie/8501/`)은 지금 코드로는 안 됩니다. 레일이 포트로 바로 엽니다. 프록시를 쓰면 포트별로 그대로 넘기거나, 앱마다 하위 도메인을 쓰세요.
- Streamlit 앱(8501·8505·8511·8512)은 WebSocket을 씁니다. 프록시를 둘 때 WebSocket 전달을 켜 주세요.

## 8. 외부 접속 (아웃바운드 허용 목록)

서버가 접속하는 곳:

| 용도 | 호스트 |
|---|---|
| 국내 경제 지표 | `ecos.bok.or.kr` |
| 미국 지표 | `api.stlouisfed.org`, `fred.stlouisfed.org`, `home.treasury.gov` |
| 국내 시장·뉴스 | `m.stock.naver.com`, `stock.naver.com`, `ac.stock.naver.com`, `api.stock.naver.com`, `api.finance.naver.com`, `n.news.naver.com` |
| 자산별 뉴스 검색 | `news.google.com` |
| IPO·CB 표본 | `www.38.co.kr`, `ipo-market-report.vercel.app`, `cb-zero-finder.vercel.app` |
| 원/달러 모델 | `query1.finance.yahoo.com`, `query2.finance.yahoo.com` (예비), `www.smbs.biz` (HTTP 80, 전체 리포트의 외화자금 패널), `seibro.or.kr`, `freesis.kofia.or.kr`, `tradedata.go.kr`, `stats.bis.org` |
| AI (선택) | `api.anthropic.com` |
| 뉴스 헤드라인 자동 수집 (선택, 별도 키 필요) | `openapi.naver.com` |

사용자 브라우저가 직접 받는 것 (사용자 PC에서 열려 있어야 함): `cdn.plot.ly` (원/달러 (2) 리포트 차트), `cdn.jsdelivr.net` (같은 리포트 글꼴), `fonts.googleapis.com`·`fonts.gstatic.com` (소개 페이지 글꼴). 막혀 있으면 기본 글꼴로 보이고 (2) 리포트 차트가 안 그려집니다. 메인 화면은 외부 파일 없이 동작합니다.

- 사내 TLS 검사 장비가 있으면 사내 루트 인증서를 OS 인증서 저장소에 넣어 주세요. `requests`를 쓰는 원/달러 코드는 `REQUESTS_CA_BUNDLE` 환경변수로 인증서 묶음을 지정할 수 있습니다.
- 모두 HTTPS(443)입니다. `www.smbs.biz`만 HTTP(80)이라 방화벽·프록시 규칙에 따로 넣어야 합니다 (막히면 전체 리포트의 외화자금 패널만 빠짐).
- 프록시는 `HTTPS_PROXY`, `HTTP_PROXY` 환경변수를 따릅니다.
- 외부 접속이 실패하면 각 화면은 저장된 마지막 데이터로 돌아가고 SNAPSHOT·STALE로 표시합니다. 값을 지어내지 않습니다.

## 9. 보안

- 로그인 기능이 없습니다. 사내망에만 두고, 필요하면 앞단에서 SSO나 IP 제한을 거세요.
- 접속한 사람은 판단 기록·발간 같은 쓰기 기능도 쓸 수 있습니다 (`data/state/`에 저장).
- AI를 켜면 사용자가 입력한 질문과 화면 수치가 `api.anthropic.com`으로 갑니다. 사내 AI 사용 기준에 맞는지 확인한 뒤 키를 넣으세요.
- 서버에서 저장소로 push하지 마세요. 서버가 데이터 파일을 계속 고칩니다. 읽기 전용 clone이면 충분합니다.
- `.env`(키), `data/state/`, `logs/`는 4134와 8765 어느 쪽으로도 나가지 않습니다. 4134는 `web/`, 매크로 Weekly 보고서(`macro/reports`), 원/달러 출력 화면만, 8765는 `prototype/valkyrie-v3/`만 보여 줍니다. `prototype/` 폴더에서 `python -m http.server` 같은 정적 서버를 따로 띄우지 마세요. 그 아래 `.env`가 그대로 노출됩니다.
- 이 저장소는 공개입니다. 회사 내부 주소, 키, 내부 자료는 커밋하지 않습니다. `scripts/public_repo_guard.py`가 PR과 push마다 검사합니다.

## 10. 공개 사이트와 회사 서버의 차이

| 기능 | 공개 사이트 (GitHub Pages) | 회사 서버 |
|---|---|---|
| 체인·판단·리플레이·브리핑 화면 | 있음 | 있음 |
| 데이터 갱신 | GitHub Actions가 장중 30분, 장마감, 저녁에 다시 계산 (실행이 늦거나 빠질 수 있음) | 서버가 1시간마다 |
| What-If 충격 | 준비된 프리셋만 | 임의 값 |
| AI 질의 | 없음 | 키가 있으면 |
| 실시간 시세·자산별 뉴스 | 마지막 수집값 | 화면을 볼 때 |
| 담당자 앱 4개 | LOCAL로 표시 (열리지 않음) | 열림 |
| 판단 기록·보유 기록·ODIN 발간 | 없음 | 있음 |
| 원/달러 (1)·(2) 화면 | 정적 페이지, 평일 하루 1번 갱신. (2)는 외화자금·스왑과 달러인덱스 참고 패널을 뺀 공개용 | 같은 페이지, 평일 하루 1번 갱신. (2)는 전체 리포트 |
| Weekly 보고서 | 없음 | 8501 앱에서 만들면 보임 |

## 11. 업데이트

```bash
sudo systemctl stop valkyrie
cd /opt/Valkyrie-Odin
git fetch origin
git reset --hard origin/main
prototype/valkyrie-v4/.venv/bin/python -m pip install -r prototype/valkyrie-v4/requirements.txt
sudo systemctl start valkyrie
```

- 서버가 다시 만든 데이터 파일 (`data/`, `web/data/`, `web/fx/`)은 버려도 됩니다. 시작할 때 다시 수집합니다.
- `.env`, `data/state/`, `.venv`, `logs/`는 저장소가 관리하지 않는 파일이라 그대로 남습니다. `git clean -x`는 쓰지 마세요. 이 파일들이 지워집니다.

## 12. 동작 확인

| 확인 | 방법 | 정상 |
|---|---|---|
| 서버 | `curl http://127.0.0.1:4134/api/meta` | 200과 JSON |
| 계산 검사 | `.venv/bin/python pipeline/check.py` (Windows는 `.venv\Scripts\python.exe`) | 마지막 줄 `ALL PASS` |
| 화면 | 사용자 PC 브라우저 | 위쪽 `LOCAL SERVER · …`, 왼쪽 레일 앱 LIVE |
| 원/달러 화면 | `http://<서버>:4134/fx/teamlead`, `http://<서버>:4134/fx/report` | 페이지가 열림 |
| 갱신 | `http://<서버>:4134/api/refresh` | `lastOk: true`. 시작 후 첫 1시간은 `null`이 정상입니다. 바로 보려면 `curl -X POST http://127.0.0.1:4134/api/refresh`(Windows PowerShell은 `curl.exe -X POST …`)로 한 번 돌리고 몇 분 뒤 다시 조회 |

## 13. 문제 해결

| 증상 | 확인할 것 |
|---|---|
| 레일 앱이 OFFLINE | 사용자 PC에서 그 포트 접속 가능 여부 (방화벽), `logs/<앱>.log` |
| 숫자가 안 바뀜 | `.env` 키, 아웃바운드 허용, `logs/server.log`, `/api/refresh` 단계별 결과 |
| SSL 인증서 오류 | 사내 루트 인증서, `REQUESTS_CA_BUNDLE` (8장) |
| AI가 키워드 답만 함 | `ANTHROPIC_API_KEY`, `api.anthropic.com` 허용 |
| 원/달러 값이 그대로 | 평일 16시 이후인지, ECOS 키, `/api/refresh`의 `collect_fx.py` 결과 |
| Weekly 보고서가 OFFLINE | 정상입니다. 8501 앱에서 보고서를 만들면 생깁니다 (Chrome 또는 Edge 필요) |
| 업종·CB·IPO 리포트 표본이 그대로 | 2026-12 기준 외부 출처 3곳이 응답하지 않습니다 (네이버 업종 목록, CB Zero Finder, IPO 리포트 메타). 수집 단계는 실패로 표시되고 마지막 파일을 씁니다 (업종 2026-10-01, CB 2026-09-30, IPO 메타 2026-09-22 기준). 공개 사이트도 같습니다 |

## 14. 저장소에 없는 것

- API 키. 5장 표대로 서버의 `.env`에 넣습니다.
- 유료 데이터 (블룸버그 등). 쓰지 않습니다.
- 원/달러 모델이 쓰는 자료 중 재배포가 허용되지 않거나 조건이 확인되지 않은 원본: Yahoo, 서울외국환중개, SEIBro, FreeSIS, 관세청, 한국거래소 작성 ECOS 표 (802Y001: KOSPI·외국인 순매수). 서버가 실행할 때 받아서 쓰고 저장소에는 넣지 않습니다. 공개 사이트의 원/달러 (2) 리포트에서는 서울외국환중개·달러인덱스 패널을 빼고, '데이터 상태' 표의 Yahoo·802Y001 값 칸도 비웁니다. 회사 서버는 전체 리포트를 그대로 보여 줍니다.
- 예외: 메인 화면의 KOSPI·KOSDAQ 일별 종가(`data/00_RAW/kospi.csv`·`kosdaq.csv`, `data/00_RAW/naver/ohlcv_*.csv`)는 이전부터 저장소에 있고, GitHub 갱신이 매일 이어 붙입니다. 출처는 ECOS 802Y001(키가 없으면 네이버 시세)이고, 지수 종가 역시 한국거래소가 만든 자료입니다.
- 원/달러 (1) 모델의 원본 화면 디자인 (사내 템플릿). 비공개라 뺐습니다. 같은 숫자로 만든 공개용 화면이 대신 나옵니다.
- 국제수지 나우캐스트 (원/달러 (2) 리포트의 참고 패널). 담당자 PC의 별도 프로젝트라 저장소에는 마지막 값만 있습니다. 리포트의 '데이터 상태'에 그렇게 표시됩니다.

## 15. 관련 문서

- [`prototype/valkyrie-v4/README.md`](./prototype/valkyrie-v4/README.md): 실행과 폴더 구조
- [`prototype/valkyrie-v4/fx/README.md`](./prototype/valkyrie-v4/fx/README.md): 원/달러 모델 두 개
- [`prototype/valkyrie-v4/docs/DECISIONS.md`](./prototype/valkyrie-v4/docs/DECISIONS.md): 금융 로직·데이터 출처 변경 이력
- [`SECURITY.md`](./SECURITY.md), [`docs/DATA_POLICY.md`](./docs/DATA_POLICY.md): 공개 저장소 기준

문의는 저장소 관리자에게 GitHub Issues로 남겨 주세요.
