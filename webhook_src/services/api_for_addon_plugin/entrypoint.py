"""
Точка входа для EmployeeEmailFillerService
"""

import asyncio
import sys
import os
from pathlib import Path

# Добавляем sys.path для поддержки абсолютного импорта core.*
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(CURRENT_DIR, "../../"))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.logger import setup_logging
from services.api_for_addon_plugin.employee_email_filler_service import EmployeeEmailFillerService
from loguru import logger


async def main():
    """Основная функция запуска"""
    # Создаем директорию для логов, если её нет
    logs_dir = Path("/app/logs")
    logs_dir.mkdir(parents=True, exist_ok=True)
    
    setup_logging()
    
    logger.info("🚀 Запуск EmployeeEmailFillerService")
    
    try:
        service = EmployeeEmailFillerService()
        await service.start_monitoring()
    except KeyboardInterrupt:
        logger.info("🛑 Остановка")
    except Exception as e:
        logger.error(f"❌ Ошибка: {e}")
        logger.exception(e)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())