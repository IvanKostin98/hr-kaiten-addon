"""
API routes for Kaiten integration (spaces and boards)
"""
from fastapi import APIRouter, HTTPException, Depends
from typing import List, Dict, Optional
from pydantic import BaseModel
from services.kaiten_api_service import KaitenApiService
from services.auth_manager import AuthManager, get_auth_manager
from core.auth.UserTokenManager import UserTokenManager
from core.logging_config import get_logger
from core.auth.auth_dependency import verify_kaiten_token
from models.database import Users

log = get_logger(__name__)

router = APIRouter(prefix="/api/kaiten", tags=["kaiten-integration"])

# Инициализируем менеджер токенов
token_manager = UserTokenManager()

class KaitenContextRequest(BaseModel):
    kaiten_domain: str
    user_token: str
    board_id: Optional[int] = None

class KaitenStorageRequest(BaseModel):
    """Запрос с зашифрованными данными токена из LocalStorage"""
    encrypted_token: str
    domain: str
    user_id: int  # Kaiten API возвращает числовой ID
    space_id: Optional[int] = None

class SpaceBoardsRequest(BaseModel):
    """Запрос для получения досок конкретного пространства"""
    encrypted_token: str
    domain: str
    user_id: int  # Kaiten API возвращает числовой ID

@router.post("/spaces")
async def get_spaces(request: KaitenContextRequest):
    """Получить все доступные пространства через Kaiten API"""
    try:
        # Setup auth manager with provided token
        auth_manager = AuthManager()
        auth_manager.set_user_token(request.user_token)
        
        # Setup Kaiten API service
        kaiten_service = KaitenApiService(auth_manager)
        kaiten_service.set_base_url(request.kaiten_domain)
        
        spaces = kaiten_service.get_spaces()
        
        return {
            "spaces": spaces,
            "count": len(spaces)
        }
        
    except Exception as e:
        log.error(f"Error fetching spaces: {e}")
        raise HTTPException(status_code=500, detail=str(e))



@router.post("/board/{board_id}/space")
async def find_board_space(board_id: int, request: KaitenContextRequest):
    """Найти пространство по ID доски"""
    try:
        # Setup auth manager with provided token  
        auth_manager = AuthManager()
        auth_manager.set_user_token(request.user_token)
        
        # Setup Kaiten API service
        kaiten_service = KaitenApiService(auth_manager)
        kaiten_service.set_base_url(request.kaiten_domain)
        
        space = kaiten_service.find_space_by_board_id(board_id)
        
        if space:
            return {
                "board_id": board_id,
                "space": space,
                "found": True
            }
        else:
            return {
                "board_id": board_id,
                "space": None,
                "found": False,
                "message": f"Board {board_id} not found in accessible spaces"
            }
        
    except Exception as e:
        log.error(f"Error finding space for board {board_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/board/{board_id}/details")
async def get_board_details(board_id: int, request: KaitenContextRequest):
    """Получить детали доски"""
    try:
        # Setup auth manager with provided token
        auth_manager = AuthManager()
        auth_manager.set_user_token(request.user_token)
        
        # Setup Kaiten API service
        kaiten_service = KaitenApiService(auth_manager)
        kaiten_service.set_base_url(request.kaiten_domain)
        
        board_details = kaiten_service.get_board_details(board_id)
        
        if board_details:
            return {
                "board_id": board_id,
                "board": board_details,
                "found": True
            }
        else:
            raise HTTPException(
                status_code=404, 
                detail=f"Board {board_id} not found or not accessible"
            )
        
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"Error fetching board details for {board_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/spaces/with-boards")
async def get_spaces_with_boards(request: KaitenStorageRequest):
    """
    Получить все пространства с досками для настроек плагина.
    Возвращает только нужные поля: space_id, board_id, space_name, board_name
    """
    try:
        log.info(f"📤 Получен запрос spaces/with-boards: domain={request.kaiten_domain}, user_id={request.user_id}")
        
        # Расшифровываем токен из LocalStorage
        token_data = {
            'encrypted_token': request.encrypted_token,
            'domain': request.domain,
            'user_id': request.user_id,
            'created_at': '',  # Не используется для расшифровки
            'last_validated': ''  # Не используется для расшифровки
        }
        
        decrypted_token = token_manager.get_user_token_from_storage(token_data)
        if not decrypted_token:
            log.error("❌ Не удалось расшифровать токен пользователя")
            raise HTTPException(status_code=401, detail="Токен поврежден, требуется повторная аутентификация")
        
        log.info("✅ Токен успешно расшифрован")
        
        # Setup auth manager with decrypted token
        auth_manager = AuthManager()
        auth_manager.set_user_token(decrypted_token)
        
        # Setup Kaiten API service
        kaiten_service = KaitenApiService(auth_manager)
        kaiten_service.set_base_url(request.kaiten_domain)
        
        log.info("🔍 Загружаем все пространства с досками для настроек плагина...")
        
        # Получаем все пространства
        spaces_data = kaiten_service.get_spaces_with_boards()
        
        # Извлекаем только нужные данные согласно ТЗ
        result = []
        total_boards = 0
        
        for space_data in spaces_data:
            space_id = space_data.get('id')
            space_name = space_data.get('name', f'Пространство {space_id}')
            boards = space_data.get('boards', [])
            
            space_boards = []
            for board in boards:
                board_id = board.get('id')
                board_name = board.get('name', f'Доска {board_id}')
                
                space_boards.append({
                    'space_id': space_id,
                    'board_id': board_id,
                    'board_name': board_name
                })
                total_boards += 1
            
            if space_boards:  # Только пространства с досками
                result.append({
                    'space_id': space_id,
                    'space_name': space_name,
                    'boards': space_boards,
                    'boards_count': len(space_boards)
                })
        
        log.info(f"✅ Загружено {len(result)} пространств с {total_boards} досками")
        
        return {
            "spaces": result,
            "total_spaces": len(result),
            "total_boards": total_boards
        }
        
    except Exception as e:
        log.error(f"❌ Ошибка загрузки пространств с досками: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/board/{board_id}/space-info")  
async def get_board_space_info(board_id: int, request: KaitenContextRequest):
    """
    Получить информацию о пространстве и всех досках для конкретной доски.
    Используется в настройках для отображения селектора досок текущего пространства.
    """
    try:
        # Setup auth manager with provided token
        auth_manager = AuthManager()
        auth_manager.set_user_token(request.user_token)
        
        # Setup Kaiten API service
        kaiten_service = KaitenApiService(auth_manager)
        kaiten_service.set_base_url(request.kaiten_domain)
        
        log.info(f"🔍 Ищем пространство для доски {board_id} и загружаем все доски пространства...")
        
        # Получаем все пространства с досками
        spaces_data = kaiten_service.get_spaces_with_boards()
        
        # Находим пространство текущей доски
        current_space = None
        current_space_boards = []
        
        for space_data in spaces_data:
            space_id = space_data.get('id')
            space_name = space_data.get('name', f'Пространство {space_id}')
            boards = space_data.get('boards', [])
            
            # Проверяем, есть ли наша доска в этом пространстве
            board_found = False
            space_boards = []
            
            for board in boards:
                board_data = {
                    'board_id': board.get('id'),
                    'board_name': board.get('name', f'Доска {board.get("id")}'),
                    'is_current': board.get('id') == board_id
                }
                space_boards.append(board_data)
                
                if board.get('id') == board_id:
                    board_found = True
            
            if board_found:
                current_space = {
                    'space_id': space_id,
                    'space_name': space_name,
                    'boards_count': len(space_boards)
                }
                current_space_boards = space_boards
                break
        
        if not current_space:
            raise HTTPException(
                status_code=404, 
                detail=f"Доска {board_id} не найдена ни в одном пространстве"
            )
        
        log.info(f"✅ Доска {board_id} найдена в пространстве {current_space['space_id']} "
                   f"с {len(current_space_boards)} досками")
        
        return {
            "current_board_id": board_id,
            "space": current_space,
            "boards": current_space_boards
        }
        
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"❌ Ошибка получения информации о пространстве для доски {board_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))





@router.post("/space/{space_id}/boards")
async def get_space_boards_direct(
    space_id: int, 
    request: SpaceBoardsRequest,
    current_user: Users = Depends(verify_kaiten_token)
):
    """Получить доски конкретного пространства через прямой API Kaiten /spaces/{space_id}/boards"""
    try:
        log.info(f"🏢 Получен запрос на доски пространства {space_id}, user={current_user.name}")
        
        # ИСПРАВЛЕНИЕ: Расшифровываем токен перед использованием
        # Фронтенд отправляет ЗАШИФРОВАННЫЙ токен, нужно его расшифровать
        encrypted_token = request.encrypted_token
        
        if not encrypted_token:
            raise HTTPException(status_code=400, detail="encrypted_token required in request body")
        
        # Расшифровываем токен через UserTokenManager
        decrypted_token = token_manager.decrypt_token(encrypted_token)
        
        if not decrypted_token:
            raise HTTPException(status_code=400, detail="Failed to decrypt token")
        
        log.info(f"🔓 Токен расшифрован успешно")
        
        # Setup auth manager with decrypted token
        auth_manager = AuthManager()
        auth_manager.set_user_token(decrypted_token)
        
        # Setup Kaiten API service
        kaiten_service = KaitenApiService(auth_manager)
        kaiten_service.set_base_url(request.domain)
        
        log.info(f"🔍 Получаем доски пространства {space_id} через прямой API")
        
        # Получаем доски пространства через прямой API /spaces/{space_id}/boards
        boards_data = kaiten_service.get_space_boards(space_id)
        
        # Извлекаем только нужные поля: id и title
        boards = []
        for board in boards_data:
            boards.append({
                "id": board.get("id"),
                "name": board.get("title"),  # В API поле называется "title", а мы переименуем в "name"
                "title": board.get("title")  # Оставим и оригинальное поле для совместимости
            })
        
        log.info(f"✅ Получено {len(boards)} досок для пространства {space_id}")
        
        return {
            "space_id": space_id,
            "boards": boards,
            "total_boards": len(boards)
        }
        
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"❌ Ошибка получения досок пространства {space_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
