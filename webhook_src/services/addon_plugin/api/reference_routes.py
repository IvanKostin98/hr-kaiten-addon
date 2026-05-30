"""
API routes for reference data  
"""
from fastapi import APIRouter, HTTPException, Query, Depends
from typing import List, Dict, Optional
from services.sql_cache_manager import sql_cache_manager
from models.database import Users
from core.auth.auth_dependency import verify_kaiten_token

router = APIRouter(tags=["references"])

@router.get("/{source}")
async def get_reference_data_by_source(
    source: str,
    parent_guid: Optional[str] = Query(None, description="GUID родительского элемента для фильтрации"),
    search: Optional[str] = Query(None, description="Поисковый запрос"),
    current_user: Users = Depends(verify_kaiten_token)
):
    """Получить справочные данные по источнику данных"""
    try:
        # Получаем данные из SQL кэша
        cached_data = sql_cache_manager.get_reference_data_by_source(source, parent_guid)
        
        if not cached_data:
            return []
        
        # Применяем поиск если указан
        if search:
            search_lower = search.lower()
            cached_data = [item for item in cached_data if search_lower in item['value'].lower()]
        
        return cached_data
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
