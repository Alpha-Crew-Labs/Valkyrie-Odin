"""경로·상수·로깅 설정."""
from __future__ import annotations

import logging
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent          # .../fx_forecast/fxnow
PROJECT_DIR = PACKAGE_DIR.parent                       # .../fx_forecast
WORKSPACE_DIR = PROJECT_DIR.parent                     # .../파이썬 (API 키 메모 위치)
CACHE_DIR = PROJECT_DIR / "data_cache"
OUTPUT_DIR = PROJECT_DIR / "outputs"

for _d in (CACHE_DIR, OUTPUT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

TTL_HOURS_DEFAULT = 4         # ECOS 일별 (종가·금리·외국인 순매수)
TTL_HOURS_MARKET = 1          # Yahoo 시장가격 (장중 갱신)
TTL_HOURS_FRED = 6            # FRED (미 국채·VIX, 하루 1회 갱신)

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logging.getLogger().handlers and not logger.handlers:
        logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    return logger
