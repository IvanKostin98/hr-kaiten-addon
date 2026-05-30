import os
import sys
from pathlib import Path

from loguru import logger
from core.config import settings


def setup_logging():
    logger.remove()

    # Уровень ALERT регистрируется в services.alert_system.alert при импорте (здесь не дублируем)

    # Определяем уровень логирования на основе DEBUG флага
    console_level = "DEBUG" if settings.debug else "INFO"
    file_level = "DEBUG" if settings.debug else "INFO"

    console_levels = ["INFO", "WARNING", "ERROR", "ALERT"] + (["DEBUG"] if settings.debug else [])

    # Консольный вывод - важные сообщения + DEBUG если включен
    logger.add(
        sys.stdout,
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <5}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
        level=console_level,
        colorize=True,
        filter=lambda record: record["level"].name in console_levels
    )
    
    # Файловый лог: если задан LOG_SUBDIR (например log_to_bd) — пишем в logs/<subdir>/kaiten_service.log
    log_subdir = os.getenv("LOG_SUBDIR")
    if log_subdir:
        log_path = Path("logs") / log_subdir / "kaiten_service.log"
    else:
        log_path = Path("logs/kaiten_service.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    
    logger.add(
        str(log_path),
        rotation="10 MB",
        retention="30 days",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <5} | {name}:{function}:{line} - {message}",
        level=file_level
    )