"""웹 요청 공통 — 호스트별 서킷브레이커 + 캐시 폴백 기록.

* 한 번의 데이터 갱신(build) 동안 어떤 호스트에서 연결 수준 오류(접속 불가·시간 초과)가 나면, 그 호스트의 나머지
  요청은 즉시 실패시켜 캐시로 넘어간다 (오프라인일 때 재시도 대기로 몇 분씩 멈추지 않게).
* 캐시로 폴백한 소스는 note_stale() 로 남기고, dataset.build 가 이를 '데이터 상태' 경고로 보여 준다.
"""
from __future__ import annotations

import threading
from urllib.parse import urlparse

import requests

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
