import asyncio
from pathlib import Path
from loguru import logger

from core.config import settings
from core.logger import setup_logging
from api.kafka_consumer import KafkaWebhookProcessor

async def main():
    """Основная функция запуска"""
    # Создаем директорию для логов, если её нет
    logs_dir = Path("/app/logs")
    logs_dir.mkdir(parents=True, exist_ok=True)
    
    setup_logging()
    
    logger.info("🚀 Kaiten Webhook Processor запускается...")
    logger.info(f"📊 Конфигурация:")
    logger.info(f"   • Kaiten API: {settings.kaiten_base_url}")
    logger.info(f"   • Kafka: {settings.kafka_bootstrap_servers}")
    logger.info(f"   • Topic: {settings.kafka_topic}")
    logger.info(f"   • Group: {settings.kafka_group_id}")

    # Создаем и запускаем процессор
    processor = KafkaWebhookProcessor()
    
    try:
        await processor.start()
    except KeyboardInterrupt:
        logger.info("🛑 Остановлено пользователем")
    except Exception as e:
        logger.error(f"❌ Критическая ошибка: {e}")
    finally:
        processor.stop()

if __name__ == "__main__":
    asyncio.run(main())