"""
API routes для работы с кэшем и проверки актуальности данных
"""
import logging
from datetime import datetime
from typing import Dict, Any
from fastapi import APIRouter, HTTPException, Query, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session
from models.database import get_db, Users
from services.data_cache_service import data_cache
from core.auth.auth_dependency import verify_kaiten_token

logger = logging.getLogger(__name__)
router = APIRouter()

@router.get("/api/cache/check-answers-freshness")
async def check_answers_freshness(
    kaiten_card_id: int = Query(..., description="ID карточки Kaiten"),
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """
    Проверить актуальность данных ответов для карточки.
    
    Возвращает информацию о том, нужно ли обновить данные из БД или можно использовать кэш.
    """
    try:
        logger.info(f"🔍 Проверяем актуальность ответов для карточки {kaiten_card_id}")
        
        # Получаем последнее время обновления из БД
        query_result = db.execute(text("""
            SELECT MAX(ans.updated_at) as last_updated
            FROM kaitenhr.journal_answers j
            JOIN kaitenhr.answers ans ON j.id = ans.journal_id
            WHERE j.kaiten_card_id = :card_id
        """), {"card_id": kaiten_card_id})
        
        row = query_result.fetchone()
        db_timestamp = row[0] if row else None
            
        # Если нет записей в БД
        if db_timestamp is None:
            logger.info(f"📝 Карточка {kaiten_card_id} не имеет ответов в БД")
            return {
                "kaiten_card_id": kaiten_card_id,
                "cache_fresh": True,
                "need_update": False,
                "message": "Нет ответов в базе данных",
                "db_timestamp": None,
                "cache_timestamp": None
            }
        
        # Проверяем актуальность кэша
        cache_timestamp = await data_cache.get_card_answers_timestamp(kaiten_card_id)
        is_fresh = await data_cache.check_card_answers_freshness(kaiten_card_id, db_timestamp)
        
        logger.info(f"✅ Карточка {kaiten_card_id}: кэш {'актуален' if is_fresh else 'требует обновления'}")
        
        return {
            "kaiten_card_id": kaiten_card_id,
            "cache_fresh": is_fresh,
            "need_update": not is_fresh,
            "db_timestamp": db_timestamp.isoformat() if db_timestamp else None,
            "cache_timestamp": cache_timestamp.isoformat() if cache_timestamp else None,
            "message": "Данные актуальны" if is_fresh else "Требуется обновление данных"
        }
        
    except Exception as e:
        logger.error(f"❌ Ошибка проверки актуальности ответов для карточки {kaiten_card_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка проверки актуальности данных: {str(e)}"
        )

@router.get("/api/cache/status")
async def get_cache_status(current_user: Users = Depends(verify_kaiten_token)):
    """Получить статус кэша."""
    try:
        stats = await data_cache.get_cache_stats()
        return {
            "status": "healthy",
            "cache_stats": stats
        }
    except Exception as e:
        logger.error(f"❌ Ошибка получения статуса кэша: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка получения статуса кэша: {str(e)}"
        )

@router.post("/api/cache/refresh-answers")
async def refresh_answers_cache(
    kaiten_card_id: int = Query(..., description="ID карточки Kaiten"),
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """
    Принудительно обновить кэш ответов для карточки.
    """
    try:
        logger.info(f"🔄 Принудительное обновление кэша ответов для карточки {kaiten_card_id}")
        
        # Получаем актуальную метку времени из БД и обновляем кэш
        query_result = db.execute(text("""
            SELECT MAX(ans.updated_at) as last_updated
            FROM kaitenhr.journal_answers j
            JOIN kaitenhr.answers ans ON j.id = ans.journal_id
            WHERE j.kaiten_card_id = :card_id
        """), {"card_id": kaiten_card_id})
        
        row = query_result.fetchone()
        db_timestamp = row[0] if row else None
            
        if db_timestamp:
            await data_cache.set_card_answers_timestamp(kaiten_card_id, db_timestamp)
            
        return {
            "kaiten_card_id": kaiten_card_id,
            "updated": True,
            "timestamp": db_timestamp.isoformat() if db_timestamp else None,
            "message": "Кэш обновлен"
        }
        
    except Exception as e:
        logger.error(f"❌ Ошибка обновления кэша ответов для карточки {kaiten_card_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка обновления кэша: {str(e)}"
        )

@router.post("/api/cache/reload")
async def reload_cache(
    current_user: Users = Depends(verify_kaiten_token)
):
    """
    Полный сброс кэша анкет и справочников с последующей перезагрузкой.
    Используется после изменения настроек досок или обновления JSON анкет.
    """
    try:
        logger.info("🗑️ Полный сброс кэша анкет и справочников...")
        
        await data_cache.clear_cache()
        
        # Очищаем также кэш SQL запросов
        from services.question_values_service import QuestionValuesService
        QuestionValuesService._cache = {
            'sql_sources': None,
            'static_values': None,
            'all_data': None
        }
        
        logger.info("✅ Кэш полностью очищен")
        
        # Перезагружаем данные
        logger.info("🔄 Запуск перезагрузки данных...")
        from services.background_data_loader import background_loader
        
        # Загружаем настройки досок
        await background_loader._load_board_settings()
        # Загружаем данные анкет
        await background_loader._load_questionnaires_data()
        # Загружаем справочные данные
        await background_loader._load_reference_data()
        
        logger.info("✅ Данные перезагружены")
        
        return {
            "status": "success",
            "message": "Кэш сброшен и данные перезагружены",
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error(f"❌ Ошибка сброса/перезагрузки кэша: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка сброса/перезагрузки кэша: {str(e)}"
        )