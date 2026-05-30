import asyncio
import sys


# Добавляем sys.path для поддержки абсолютного импорта core.*
import os
from pathlib import Path

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(CURRENT_DIR, "../../"))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
# Переименовать импорт setup_logger -> setup_logging, чтобы совпадало с core/logger.py



from core.logger import setup_logging
from services.card_monitor_service.card_monitor_service import CardMonitorService
from loguru import logger

async def main():
    # Создаем директорию для логов, если её нет
    logs_dir = Path("/app/logs")
    logs_dir.mkdir(parents=True, exist_ok=True)
    
    setup_logging()
    
    logger.info("🚀 Запуск Card Monitor Service")
    
    try:
        service = CardMonitorService()
        await service.start_monitoring()
    except KeyboardInterrupt:
        logger.info("🛑 Остановка")
    except Exception as e:
        logger.error(f"❌ Ошибка: {e}")
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())