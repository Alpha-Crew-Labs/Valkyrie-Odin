"""웹 요청 공통 — 호스트별 서킷브레이커 + 캐시 폴백 기록.

* 한 번의 데이터 갱신(build) 동안 어떤 호스트에서 연결 수준 오류(접속 불가·시간 초과)가 나면, 그 호스트의 나머지
  요청은 즉시 실패시켜 캐시로 넘어간다 (오프라인일 때 재시도 대기로 몇 분씩 멈추지 않게).
* 캐시로 폴백한 소스는 note_stale() 로 남기고, dataset.build 가 이를 '데이터 상태' 경고로 보여 준다.
"""
from __future__ import annotations

import os
import threading
import time
from urllib.parse import urlparse


def use_windows_certs() -> str:
    """HTTPS 인증서 확인에 윈도우 인증서 저장소를 쓰게 한다 (확인은 그대로 한다 — 끄지 않는다).

    TLS 검사 프록시가 있는 망에서는 사이트 인증서가 프록시 인증서로 바뀌고, 그 루트 인증서는 윈도우 저장소에만
    있다. 브라우저는 그 저장소를 보지만 파이썬(requests · certifi)은 안 봐서 'self-signed certificate in certificate
    chain' 으로 실패한다. truststore(아나콘다 · pip 24.2+ 에 들어 있음)로 맞춘다."""
    if os.environ.get("LEADFX_NO_TRUSTSTORE"):
        return "off"
    try:
        import truststore
    except ImportError:
        try:
            from pip._vendor import truststore  # pip 24.2+ 가 품고 있는 같은 패키지
        except Exception:  # noqa: BLE001
            return "unavailable"
    try:
        truststore.inject_into_ssl()
        return "windows"
    except Exception:  # noqa: BLE001
        return "failed"


CERTS = use_windows_certs()                       # requests 를 쓰기 전에 (모든 소스가 이 모듈을 먼저 부른다)

import requests  # noqa: E402

CONNECT_TIMEOUT = 6.0
_lock = threading.Lock()
_down: dict[str, str] = {}
_stale: dict[str, dict] = {}


class HostDown(requests.ConnectionError):
    """이번 갱신에서 이미 접속 실패한 호스트."""


def reset() -> None:
    with _lock:
        _down.clear()
        _stale.clear()


def _host(url: str) -> str:
    return urlparse(url).netloc


def check(url: str) -> None:
    h = _host(url)
    if h in _down:
        raise HostDown(f"{h} 접속 불가 — 이번 갱신에서 이미 실패({_down[h]})")


def fail(url: str, exc: BaseException) -> None:
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)) and not isinstance(exc, HostDown):
        with _lock:
            _down.setdefault(_host(url), type(exc).__name__)


def is_connection_error(exc: BaseException) -> bool:
    return isinstance(exc, (requests.ConnectionError, requests.Timeout))


def call(fn, url: str, *args, attempts: int = 2, backoff: float = 1.5, **kw):
    """fn(url, ...) 호출 — 연결 오류는 한 번 더 시도한 뒤에야 호스트를 차단한다."""
    check(url)
    for i in range(attempts):
        try:
            return fn(url, *args, **kw)
        except Exception as e:  # noqa: BLE001
            if not is_connection_error(e) or i == attempts - 1:
                fail(url, e)
                raise
            time.sleep(backoff)


def note_stale(source: str, err: object, saved_at: str | None = None) -> None:
    """source 가 갱신에 실패해 saved_at(UTC) 시점 캐시를 썼다는 기록 (여러 건은 묶음)."""
    with _lock:
        rec = _stale.setdefault(source, {"n": 0, "err": str(err)[:160], "oldest": saved_at})
        rec["n"] += 1
        if saved_at and (rec["oldest"] is None or saved_at < rec["oldest"]):
            rec["oldest"] = saved_at


def stale_messages() -> dict[str, str]:
    with _lock:
        return {src: f"갱신 실패 → 캐시 사용 ({r['n']}건, 가장 오래된 저장 {(r['oldest'] or '?')[:16].replace('T', ' ')} UTC) — {r['err']}"
                for src, r in _stale.items()}
