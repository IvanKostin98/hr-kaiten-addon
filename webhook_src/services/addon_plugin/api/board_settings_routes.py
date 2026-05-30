"""
API routes for board settings management
"""
from fastapi import APIRouter, HTTPException, Depends
from typing import List, Dict
from pydantic import BaseModel
from sqlalchemy.orm import Session
from models.database import get_db, Users
from services.board_settings_service import BoardSettingsService
from services.questionnaire_service import QuestionnaireService
from core.logging_config import get_logger
from core.auth.auth_dependency import verify_kaiten_token

log = get_logger(__name__)

router = APIRouter(prefix="/api/board-settings", tags=["board-settings"])

class BoardSettingRequest(BaseModel):
    board_id: int
    questionnaire_id: int

@router.get("/board/{board_id}/questionnaire")
async def get_board_questionnaire(
    board_id: int,
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """Получить ID анкеты для доски"""
    try:
        board_service = BoardSettingsService(db)
        questionnaire_id = board_service.get_questionnaire_for_board(board_id)
        
        if questionnaire_id:
            return {
                "board_id": board_id,
                "questionnaire_id": questionnaire_id,
                "status": "configured"
            }
        else:
            return {
                "board_id": board_id,
                "questionnaire_id": None,
                "status": "not_configured"
            }
            
    except Exception as e:
        log.error(f"Error getting questionnaire for board {board_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/board/{board_id}/questionnaire")
async def set_board_questionnaire(
    board_id: int,
    request: Dict[str, int],
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """Установить анкету для доски"""
    try:
        questionnaire_id = request.get("questionnaire_id")
        if not questionnaire_id:
            raise HTTPException(status_code=400, detail="questionnaire_id is required")
        
        # Проверяем, что анкета существует
        questionnaire_service = QuestionnaireService(db)
        questionnaire = questionnaire_service.get_questionnaire_by_id(questionnaire_id)
        if not questionnaire:
            raise HTTPException(
                status_code=404, 
                detail=f"Questionnaire with ID {questionnaire_id} not found"
            )
        
        # Устанавливаем привязку
        board_service = BoardSettingsService(db)
        success = board_service.set_questionnaire_for_board(board_id, questionnaire_id)
        
        if success:
            # Сбрасываем кэш после изменения настроек
            from services.data_cache_service import data_cache
            from services.question_values_service import QuestionValuesService
            
            await data_cache.clear_cache()
            QuestionValuesService._cache = {
                'sql_sources': None,
                'static_values': None,
                'all_data': None
            }
            log.info(f"🗑️ Кэш сброшен после изменения настроек доски {board_id}")
            
            return {
                "board_id": board_id,
                "questionnaire_id": questionnaire_id,
                "status": "success",
                "message": f"Board {board_id} linked to questionnaire {questionnaire_id}"
            }
        else:
            raise HTTPException(status_code=500, detail="Failed to save board setting")
            
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"Error setting questionnaire for board {board_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/")
async def get_all_board_settings(
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """Получить все настройки досок"""
    try:
        board_service = BoardSettingsService(db)
        settings = board_service.get_all_board_settings()
        return {"board_settings": settings}
        
    except Exception as e:
        log.error(f"Error getting all board settings: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/board/{board_id}")
async def remove_board_setting(
    board_id: int,
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """Удалить настройку доски"""
    try:
        board_service = BoardSettingsService(db)
        success = board_service.remove_board_setting(board_id)
        
        if success:
            return {
                "board_id": board_id,
                "status": "removed"
            }
        else:
            raise HTTPException(status_code=404, detail=f"No setting found for board {board_id}")
            
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"Error removing board setting for {board_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

class BulkBoardSettingRequest(BaseModel):
    board_ids: List[int]
    questionnaire_id: int

class SpaceBulkSettingRequest(BaseModel):
    questionnaire_id: int
    board_ids: List[int]  # Список досок для массового обновления

@router.post("/bulk/questionnaire")
async def set_questionnaire_for_multiple_boards(
    request: BulkBoardSettingRequest,
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """
    Массовое сохранение анкеты для нескольких досок.
    Используется когда пользователь выбирает "назначить шаблон для ВСЕХ досок пространства"
    """
    try:
        board_service = BoardSettingsService(db)
        
        if not request.board_ids:
            raise HTTPException(status_code=400, detail="board_ids list cannot be empty")
        
        if not request.questionnaire_id:
            raise HTTPException(status_code=400, detail="questionnaire_id is required")
        
        # Проверяем существование анкеты
        questionnaire_service = QuestionnaireService(db)
        questionnaire = questionnaire_service.get_questionnaire_by_id(request.questionnaire_id)
        if not questionnaire:
            raise HTTPException(
                status_code=404, 
                detail=f"Questionnaire with ID {request.questionnaire_id} not found"
            )
        
        log.info(f"🔄 Массовое сохранение анкеты {request.questionnaire_id} для {len(request.board_ids)} досок")
        
        # Сохраняем настройки для каждой доски
        results = []
        successful_saves = 0
        
        for board_id in request.board_ids:
            try:
                success = board_service.set_questionnaire_for_board(board_id, request.questionnaire_id)
                if success:
                    results.append({
                        "board_id": board_id,
                        "status": "success",
                        "questionnaire_id": request.questionnaire_id
                    })
                    successful_saves += 1
                else:
                    results.append({
                        "board_id": board_id,
                        "status": "failed",
                        "error": "Failed to save setting"
                    })
            except Exception as board_error:
                log.error(f"❌ Ошибка сохранения для доски {board_id}: {board_error}")
                results.append({
                    "board_id": board_id,
                    "status": "error", 
                    "error": str(board_error)
                })
        
        log.info(f"✅ Массовое сохранение завершено: {successful_saves}/{len(request.board_ids)} успешно")
        
        # Сбрасываем кэш после массовых изменений
        if successful_saves > 0:
            from services.data_cache_service import data_cache
            from services.question_values_service import QuestionValuesService
            
            await data_cache.clear_cache()
            QuestionValuesService._cache = {
                'sql_sources': None,
                'static_values': None,
                'all_data': None
            }
            log.info(f"🗑️ Кэш сброшен после массового сохранения ({successful_saves} досок)")
        
        return {
            "questionnaire_id": request.questionnaire_id,
            "total_boards": len(request.board_ids),
            "successful_saves": successful_saves,
            "failed_saves": len(request.board_ids) - successful_saves,
            "results": results
        }
        
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"❌ Ошибка массового сохранения настроек: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/space/{space_id}/bulk/questionnaire")
async def set_questionnaire_for_space_boards(
    space_id: int,
    request: SpaceBulkSettingRequest,
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """
    Массовое сохранение анкеты для всех досок пространства.
    Используется когда пользователь выбирает "назначить шаблон для ВСЕХ досок пространства"
    """
    try:
        if not request.questionnaire_id:
            raise HTTPException(status_code=400, detail="questionnaire_id is required")
            
        # Проверяем существование анкеты
        questionnaire_service = QuestionnaireService(db)
        questionnaire = questionnaire_service.get_questionnaire_by_id(request.questionnaire_id)
        if not questionnaire:
            raise HTTPException(
                status_code=404, 
                detail=f"Questionnaire with ID {request.questionnaire_id} not found"
            )
        
        board_service = BoardSettingsService(db)
        
        if not request.board_ids:
            raise HTTPException(
                status_code=400, 
                detail="board_ids array is required. Pass the list of board IDs in the space."
            )
        
        log.info(f"🔄 Массовое сохранение анкеты {request.questionnaire_id} для {len(request.board_ids)} досок в пространстве {space_id}")
        
        # Сохраняем настройки для каждой доски
        results = []
        successful_saves = 0
        
        for board_id in request.board_ids:
            try:
                success = board_service.set_questionnaire_for_board(board_id, request.questionnaire_id)
                if success:
                    results.append({
                        "board_id": board_id,
                        "status": "success",
                        "questionnaire_id": request.questionnaire_id
                    })
                    successful_saves += 1
                else:
                    results.append({
                        "board_id": board_id,
                        "status": "failed",
                        "error": "Failed to save setting"
                    })
            except Exception as board_error:
                log.error(f"❌ Ошибка сохранения для доски {board_id}: {board_error}")
                results.append({
                    "board_id": board_id,
                    "status": "error", 
                    "error": str(board_error)
                })
        
        log.info(f"✅ Массовое сохранение завершено: {successful_saves}/{len(request.board_ids)} успешно")
        
        return {
            "space_id": space_id,
            "questionnaire_id": request.questionnaire_id,
            "total_boards": len(request.board_ids),
            "successful_saves": successful_saves,
            "failed_saves": len(request.board_ids) - successful_saves,
            "results": results
        }
        
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"❌ Ошибка массового сохранения настроек для пространства: {e}")
        raise HTTPException(status_code=500, detail=str(e))
