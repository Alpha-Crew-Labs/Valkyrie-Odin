"""경로·상수·로깅 설정 (fx_teamlead — 팀장님 v11 대시보드 자동 갱신판)."""
from __future__ import annotations

import logging
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent          # .../fx_teamlead/leadfx
PROJECT_DIR = PACKAGE_DIR.parent                       # .../fx_teamlead
WORKSPACE_DIR = PROJECT_DIR.parent                     # .../파이썬 (API 키 메모 위치)
CACHE_DIR = PROJECT_DIR / "data_cache"
OUTPUT_DIR = PROJECT_DIR / "outputs"
INPUT_DIR = PROJECT_DIR / "inputs"
TEMPLATE_DIR = PROJECT_DIR / "template"

for _d in (CACHE_DIR, OUTPUT_DIR, INPUT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

TTL_HOURS_DEFAULT = 6         # ECOS
TTL_HOURS_MARKET = 6          # Yahoo
TTL_HOURS_FRED = 6            # FRED
TTL_HOURS_WEB = 6             # SEIBro · 관세청 · FreeSIS

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logging.getLogger().handlers and not logger.handlers:
        logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    return logger
