# -*- coding: utf-8 -*-
"""Точка входа сервиса загрузки логов в БД (каждые N минут)."""
import asyncio
import os
import sys
import time
from pathlib import Path

_CURRENT_DIR = Path(__file__).resolve().parent
_ROOT_DIR = _CURRENT_DIR.parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from core.config import settings
from core.logger import setup_logging
from loguru import logger
from services.log_to_bd.log_loader_service import run_once


def main():
    # В Docker: LOGS_BASE_PATH=/app/logs; локально — папка logs в корне проекта
    logs_base = os.getenv("LOGS_BASE_PATH") or str(_ROOT_DIR / "logs")
    Path(logs_base).mkdir(parents=True, exist_ok=True)
    # Логи самого сервиса пишем в подпапку log_to_bd (через LOG_SUBDIR в core.logger)
    os.environ.setdefault("LOG_SUBDIR", "log_to_bd")
    setup_logging()

    interval_min = getattr(settings, "log_to_bd_refresh_time", 5)
    interval_sec = max(1, int(interval_min) * 60)

    logger.info(
        "Сервис загрузки логов в БД запущен: интервал {} мин, база логов {}",
        interval_min,
        Path(logs_base).resolve(),
    )

    while True:
        try:
            run_once(logs_base)
        except Exception as e:
            logger.exception("Ошибка при загрузке логов в БД: {}", e)
        time.sleep(interval_sec)


if __name__ == "__main__":
    main()
