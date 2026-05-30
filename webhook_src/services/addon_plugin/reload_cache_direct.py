"""
Прямой вызов перезагрузки кэша без HTTP
"""
import sys
from models.database import get_db
from services.data_cache_service import data_cache
from services.question_values_service import QuestionValuesService
from core.logging_config import get_logger
import asyncio

log = get_logger(__name__)

def reload_cache():
    """Перезагрузка кэша напрямую"""
    try:
        log.info("🔄 Начинаем перезагрузку кэша...")
        
        # 1. Очищаем кэш QuestionValuesService
        log.info("1️⃣ Очищаем кэш QuestionValuesService...")
        QuestionValuesService.clear_cache()
        
        # 2. Загружаем данные заново
        log.info("2️⃣ Загружаем данные заново...")
        db = next(get_db())
        values_service = QuestionValuesService(db)
        all_values = values_service.get_all_question_values()
        
        log.info(f"✅ Загружено SQL источников: {len(all_values.get('sql_sources', {}))}")
        log.info(f"✅ Загружено статических значений: {len(all_values.get('static_values', []))}")
        
        # 3. Очищаем data_cache
        log.info("3️⃣ Очищаем data_cache...")
        asyncio.run(data_cache.clear_cache())
        
        log.info("✅ Кэш успешно перезагружен!")
        return True
        
    except Exception as e:
        log.error(f"❌ Ошибка при перезагрузке кэша: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    success = reload_cache()
    sys.exit(0 if success else 1)
