"""팀장님 v11 원/달러 대쉬보드(적정환율 · 모멘텀) 자동 갱신 — 실행 파일.

결과 = outputs/환율 모니터링 대시보드_YYYYMMDD.html 한 파일 (1페이지 적정환율 · 2페이지 방향 시그널, 실행한 날짜).
그냥 실행(더블클릭 · 스파이더 F5 · `python run_lead.py`)
  → 갱신 + 대시보드를 브라우저로 연다. 끝나면 엔터를 누를 때까지 창이 남는다.
옵션
  --refresh        원자료를 모두 새로 받는다 (보통은 6시간 캐시)
  --dated          예전 옵션 (날짜별 보관본) — 이제 파일 이름에 날짜가 들어가 필요 없다. 받기만 하고 무시
  --open           끝나면 대시보드를 연다
  --log F          결과(성공·실패)를 파일 F 에 덧붙인다 (작업 스케줄러용)
  --install-weekly 이 PC 작업 스케줄러에 '매주 월요일 08:30' 자동 실행을 등록한다 (--day, --time 으로 바꿈)
  --set-key        ECOS 인증키를 화면에서 입력받아 ecos_key.cfg 로 저장한다 (메모장 파일이 보안으로 잠기는 PC 용)
키가 없으면 그냥 실행했을 때 화면에서 물어본다.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from leadfx import pipeline  # noqa: E402
from leadfx import keys  # noqa: E402
from leadfx.keys import ecos_key  # noqa: E402

TASK = "FX_Teamlead_Weekly"


def key_help() -> str:
    msg = ["[중지] ECOS 인증키가 없습니다.",
           "  1) 한국은행 ECOS(ecos.bok.or.kr) 개발자센터에서 인증키를 무료로 신청 (20자리 영문·숫자)",
           "  2) 이 파일을 다시 실행하면 키를 물어본다 → 붙여 넣고 엔터 (마우스 오른쪽 클릭 또는 Ctrl+V)",
           "     또는 명령창에서:  python run_lead.py --set-key",
           "  메모장으로 키 파일을 만들 필요는 없다 (잠긴 파일은 읽을 수 없다)."]
    if keys.LOCKED:
        msg.append("  [참고] 잠겨 있어 읽지 못한 파일: " + ", ".join(sorted(keys.LOCKED)))
    return "\n".join(msg)


def check_key(k: str) -> str:
    """'ok' · 'bad'(인증키 오류) · 'unknown'(접속 실패로 확인 못 함)."""
    from leadfx.sources import ecos
    old = os.environ.get("ECOS_API_KEY")
    os.environ["ECOS_API_KEY"] = k
    try:
        body = ecos._get("StatisticSearch", 1, 1, "731Y003", "D", "20261102", "20261106", "0000003")
        return "ok" if isinstance(body, dict) else "unknown"
    except ecos.EcosError as e:
        txt = str(e)
        return "bad" if ("ERROR-1" in txt or "INFO-100" in txt) else "unknown"
    finally:
        if old is None:
            os.environ.pop("ECOS_API_KEY", None)
        else:
            os.environ["ECOS_API_KEY"] = old


def ask_key() -> bool:
    """화면에서 키를 받아 확인한 뒤 ecos_key.cfg 로 저장."""
    print("ECOS 인증키를 붙여 넣고 엔터를 누르세요 (마우스 오른쪽 클릭 또는 Ctrl+V). 그냥 엔터 = 취소")
    for _ in range(3):
        try:
            k = keys.clean(input("ECOS 인증키: "))
        except (EOFError, KeyboardInterrupt):
            return False
        if not k:
            return False
        if not keys.valid_ecos(k):
            print("  키 모양이 아닙니다 (영문·숫자 20자 안팎). 다시 붙여 넣으세요.")
            continue
        res = check_key(k)
        if res == "bad":
            print("  ECOS 가 이 키를 받지 않습니다. 발급받은 키를 다시 확인하세요.")
            continue
        path = keys.save_ecos_key(k)
        print(f"  저장했습니다 → {path}" + ("  (인터넷 접속이 안 돼 키 확인은 못 했습니다)" if res == "unknown" else "  (확인 완료)"))
        return True
    return False


def install_weekly(day: str, at: str) -> int:
    """schtasks 로 주 1회 실행 등록 (현재 사용자, 관리자 권한 불필요). 해제: schtasks /Delete /TN FX_Teamlead_Weekly /F"""
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")                      # 창 없이 돌게
    exe = pyw if pyw.exists() else py
    log = HERE / "outputs" / "update_log.txt"
    tr = f'"{exe}" "{HERE / "run_lead.py"}" --dated --log "{log}"'
    cmd = ["schtasks", "/Create", "/TN", TASK, "/SC", "WEEKLY", "/D", day, "/ST", at, "/TR", tr, "/F"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print((r.stdout or "") + (r.stderr or ""))
    if r.returncode == 0:
        print(f"등록됨: 매주 {day} {at} → 결과는 {log}\n해제: schtasks /Delete /TN {TASK} /F")
    return r.returncode


def main() -> int:
    ap = argparse.ArgumentParser(description="팀장님 v11 원/달러 대쉬보드 자동 갱신")
    ap.add_argument("--refresh", action="store_true", help="캐시를 무시하고 원자료를 새로 받는다")
    ap.add_argument("--dated", action="store_true", help="예전 옵션 — 파일 이름에 날짜가 들어가 이제 무시 (스케줄러 · bat 호환)")
    ap.add_argument("--open", action="store_true", help="끝나면 대시보드를 연다")
    ap.add_argument("--log", default=None, help="결과를 덧붙일 로그 파일")
    ap.add_argument("--install-weekly", action="store_true", help="작업 스케줄러에 주 1회 실행 등록")
    ap.add_argument("--day", default="MON", help="--install-weekly 요일 (MON~SUN)")
    ap.add_argument("--time", default="08:30", help="--install-weekly 시각 (HH:MM)")
    ap.add_argument("--set-key", action="store_true", help="ECOS 인증키를 입력받아 저장 (메모장 파일 대신)")
    ap.add_argument("--set-naver-key", action="store_true", help="네이버 뉴스 API Client ID/Secret 저장 (없으면 구글 뉴스)")
    ap.add_argument("--no-news", action="store_true", help="뉴스 자동 갱신을 하지 않는다 (news.json 그대로)")
    interactive = len(sys.argv) == 1                       # 인자 없이 실행 = 사람이 직접 돌린 것
    a = ap.parse_args()
    if a.install_weekly:
        return install_weekly(a.day, a.time)
    if a.set_key:
        return 0 if ask_key() else 2
    if a.set_naver_key:
        from leadfx import news_auto
        try:
            cid = input("네이버 Client ID: ").strip()
            sec = input("네이버 Client Secret: ").strip()
        except (EOFError, KeyboardInterrupt):
            return 2
        if not (cid and sec):
            print("취소")
            return 2
        news_auto.save_naver_keys(cid, sec)
        print(f"저장했습니다 → {news_auto.NAVER_KEY_FILE} (다음 갱신부터 네이버 뉴스 사용)")
        return 0
    if interactive:
        a.dated = a.open = True
    if not ecos_key() and interactive and sys.stdin is not None:
        ask_key()                                          # 처음 실행이면 여기서 키를 받아 저장하고 이어서 돈다
    if not ecos_key():
        print(key_help())
        if interactive and sys.stdin and sys.stdin.isatty():
            input("\n엔터를 누르면 닫힙니다.")
        return 2
    t0 = time.time()
    lines = []
    code = 0
    print("갱신 중 ... (처음 한 번은 1~2분, 이후 10초 안팎)")
    try:
        info = pipeline.run(refresh=a.refresh, news=not a.no_news)
        lines.append(f"[완료 {time.time() - t0:.0f}초] 기준일 {info['asof']} · 실제 {info['usdkrw']:,.1f} · 적정 {info['fair']:,.1f} · "
                     f"괴리 {info['gap']:+.1f}원 · 반감기 {info['half']} · 점수판 {info['score_total']:+d}")
        lines.append("  " + info.get("news_status", ""))
        lines.append(f"  → {info['output']}")
        if info["stale_sources"]:
            lines.append("  [주의] 갱신 실패로 캐시를 쓴 자료: " + "; ".join(f"{k}: {v}" for k, v in info["stale_sources"].items()))
        if info["news_stale"]:
            lines.append("  [주의] 뉴스 입력(inputs/news.json)이 없거나 오래됨 → 뉴스 기울기 0 으로 계산")
    except Exception:  # noqa: BLE001
        code = 1
        tb = traceback.format_exc()
        lines.append("[실패] " + tb)
        if "CERTIFICATE_VERIFY_FAILED" in tb:
            from leadfx.sources import net
            lines.append("  [도움말] TLS 검사 프록시의 인증서 문제일 수 있습니다. 윈도우 인증서 저장소 사용: " + net.CERTS
                         + (" — truststore 가 없어 못 씀 → 아나콘다 프롬프트에서 pip install truststore 후 다시 실행"
                            if net.CERTS != "windows" else " — 그래도 실패면 IT 에 이 사이트의 TLS 검사 예외 요청"))
    text = "\n".join(lines)
    print(text)
    if a.log:
        p = Path(a.log)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(f"===== {datetime.now():%Y-%m-%d %H:%M} =====\n{text}\n")
    if a.open and code == 0:
        os.startfile(info["output"])  # noqa: S606 (Windows 전용)
    if interactive and sys.stdin and sys.stdin.isatty():
        input("\n엔터를 누르면 닫힙니다.")
    return code


if __name__ == "__main__":
    sys.exit(main())
