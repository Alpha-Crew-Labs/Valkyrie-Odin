"""API 키 로더 + 비밀값 마스킹 (코드에 키를 쓰지 않는다).

탐색 순서: 환경변수 → .streamlit/secrets.toml → 상위 '파이썬' 폴더의 메모 파일
  ECOS   : ECOS_API_KEY   / 'ECOS API.txt'   (ECOS_KEY = "...")
  FRED   : FRED_API_KEY   / 'FRED API.txt'   (32자리 hex)
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .settings import PROJECT_DIR, WORKSPACE_DIR

_MEMO = {"ECOS": "ECOS API.txt", "FRED": "FRED API.txt"}
_SECRET_PATTERNS = [
    re.compile(r"(api_key=)[^&\s'\"]+", re.IGNORECASE),
    re.compile(r"(/api/[A-Za-z]+/)[0-9A-Za-z]{16,}(/)"),          # ECOS URL 경로의 키
]


def _memo_value(service: str, field: str) -> str:
    for base in (WORKSPACE_DIR, PROJECT_DIR):
        path = base / _MEMO[service]
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if service == "FRED":
            m = re.search(r"\b[0-9a-fA-F]{32}\b", text)
            return m.group(0) if m else ""
        m = re.search(rf"{field}\s*=\s*['\"]([^'\"]*)['\"]", text)
        if m:
            return m.group(1).strip()
        if field.endswith("_KEY"):                       # 키만 한 줄로 저장한 경우
            first = text.strip().splitlines()[0].strip() if text.strip() else ""
            if first and "=" not in first:
                return first
    return ""


def _secrets(name: str) -> str:
    for base in (PROJECT_DIR, WORKSPACE_DIR):
        path = base / ".streamlit" / "secrets.toml"
        if path.exists():
            try:
                import tomllib
                with open(path, "rb") as fh:
                    v = tomllib.load(fh).get(name, "")
                if v:
                    return str(v).strip()
            except Exception:
                pass
    return ""


def _get(env: str, service: str, field: str) -> str:
    return os.environ.get(env, "").strip() or _secrets(env) or _memo_value(service, field)


def ecos_key() -> str:
    return _get("ECOS_API_KEY", "ECOS", "ECOS_KEY")


def fred_key() -> str:
    return _get("FRED_API_KEY", "FRED", "FRED")


def redact(text: object) -> str:
    s = str(text)
    for pat in _SECRET_PATTERNS:
        s = pat.sub(lambda m: m.group(1) + "***" + (m.group(2) if m.lastindex and m.lastindex >= 2 else ""), s)
    for k in (ecos_key(), fred_key()):
        if k and len(k) >= 6:
            s = s.replace(k, "***")
    return s


def key_status() -> dict:
    """대시보드 표시용 — 값은 절대 반환하지 않는다."""
    return {"ECOS": bool(ecos_key()), "FRED": bool(fred_key())}
