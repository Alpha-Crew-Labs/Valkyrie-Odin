"""API 키 로더 + 비밀값 마스킹 (코드에 키를 쓰지 않는다).

탐색 순서 (ECOS):
  1) 환경변수 ECOS_API_KEY
  2) .streamlit/secrets.toml
  3) 프로그램 폴더의 ecos_key.cfg  ← `python run_lead.py --set-key` 가 파이썬으로 써 둔 파일
     (메모장으로 만든 키 파일을 읽지 못하는 PC 용 — 화면에서 받은 키를 이 프로그램이 직접 저장한다)
  4) 메모 파일 'ECOS API.txt' (상위 폴더 · 프로그램 폴더, `ECOS_KEY = "..."` 또는 키 한 줄)
FRED: FRED_API_KEY / 'FRED API.txt' (32자리 hex) — 없으면 공개 CSV 로 받으므로 선택.
읽을 수 없는 파일(잠긴 · 암호화된 문서)은 건너뛰고 LOCKED 에 적어 안내에 쓴다.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .settings import PROJECT_DIR, WORKSPACE_DIR

_MEMO = {"ECOS": "ECOS API.txt", "FRED": "FRED API.txt"}
KEY_FILE = PROJECT_DIR / "ecos_key.cfg"
_ECOS_RE = re.compile(r"^[A-Za-z0-9]{16,64}$")
LOCKED: set[str] = set()                      # 읽지 못한 키 파일 (잠김 · 암호화)
_SECRET_PATTERNS = [
    re.compile(r"(api_key=)[^&\s'\"]+", re.IGNORECASE),
    re.compile(r"(/api/[A-Za-z]+/)[0-9A-Za-z]{16,}(/)"),          # ECOS URL 경로의 키
]


def valid_ecos(k: str) -> bool:
    return bool(k) and bool(_ECOS_RE.match(k))


def clean(k: str) -> str:
    """붙여 넣은 값에서 공백 · 따옴표 · 'ECOS_KEY =' 같은 앞머리를 떼어 낸다."""
    k = (k or "").strip()
    m = re.search(r"=\s*['\"]?([A-Za-z0-9]+)", k)
    if m:
        k = m.group(1)
    return k.strip().strip("'\"").strip()


def _read_text(path: Path) -> str | None:
    """읽을 수 없는(잠긴 · 암호화된) 파일이면 None."""
    try:
        raw = path.read_bytes()
    except OSError:
        LOCKED.add(str(path))
        return None
    if raw[:5] == b"SCDSA" or b"\x00" in raw[:64]:
        LOCKED.add(str(path))
        return None
    return raw.decode("utf-8", errors="ignore")


def _memo_value(service: str, field: str) -> str:
    for base in (WORKSPACE_DIR, PROJECT_DIR):
        path = base / _MEMO[service]
        if not path.exists():
            continue
        text = _read_text(path)
        if text is None:
            continue
        if service == "FRED":
            m = re.search(r"\b[0-9a-fA-F]{32}\b", text)
            if m:
                return m.group(0)
            continue
        m = re.search(rf"{field}\s*=\s*['\"]([^'\"]*)['\"]", text)
        cand = m.group(1).strip() if m else (text.strip().splitlines()[0].strip() if text.strip() else "")
        cand = clean(cand)
        if valid_ecos(cand):
            return cand
    return ""


def _cfg_key() -> str:
    if not KEY_FILE.exists():
        return ""
    text = _read_text(KEY_FILE)
    k = clean(text or "")
    return k if valid_ecos(k) else ""


def save_ecos_key(k: str) -> Path:
    """키 파일을 이 프로그램이 직접 쓴다 (메모장으로 만들 필요 없음)."""
    KEY_FILE.write_text(clean(k) + "\n", encoding="utf-8")
    return KEY_FILE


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


def ecos_key() -> str:
    env = clean(os.environ.get("ECOS_API_KEY", ""))
    if valid_ecos(env):
        return env
    sec = clean(_secrets("ECOS_API_KEY"))
    if valid_ecos(sec):
        return sec
    return _cfg_key() or _memo_value("ECOS", "ECOS_KEY")


def fred_key() -> str:
    return os.environ.get("FRED_API_KEY", "").strip() or _secrets("FRED_API_KEY") or _memo_value("FRED", "FRED")


def redact(text: object) -> str:
    s = str(text)
    for pat in _SECRET_PATTERNS:
        s = pat.sub(lambda m: m.group(1) + "***" + (m.group(2) if m.lastindex and m.lastindex >= 2 else ""), s)
    for k in (ecos_key(), fred_key()):
        if k and len(k) >= 6:
            s = s.replace(k, "***")
    return s


def key_status() -> dict:
    """표시용 — 값은 절대 반환하지 않는다."""
    return {"ECOS": bool(ecos_key()), "FRED": bool(fred_key())}
