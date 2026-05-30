"""
API роуты для аутентификации пользователей
Валидация и управление токенами Kaiten API
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, Dict, Any, Union
import logging
import hashlib

from core.auth.UserTokenManager import UserTokenManager
from models.database import get_db, Users
from services.data_cache_service import data_cache
from sqlalchemy.orm import Session

# Настройка логирования
logger = logging.getLogger(__name__)

# Создаем роутер для аутентификации
router = APIRouter()

# Инициализируем менеджер токенов
token_manager = UserTokenManager()

# Модели данных для API
class TokenValidationRequest(BaseModel):
    """Запрос на валидацию токена"""
    token: str
    domain: Optional[str] = None

class TokenSaveRequest(BaseModel):
    """Запрос на сохранение токена"""
    user_id: int  # Изменено с str на int для соответствия типу данных Kaiten API
    token: str
    domain: str

class TokenStorageData(BaseModel):
    """Данные токена из LocalStorage"""
    encrypted_token: Optional[str] = None
    domain: Optional[str] = None
    user_id: Optional[int] = None  # Изменено с str на int для соответствия данным из фронтенда
    created_at: Optional[str] = None
    last_validated: Optional[str] = None

@router.post("/token/validate")
async def validate_user_token(request: TokenValidationRequest, db: Session = Depends(get_db)):
    """
    Валидация токена пользователя через Kaiten API
    При успешной валидации сохраняет hash(token) в БД и кэш для быстрой аутентификации
    
    Args:
        request: Данные токена для валидации
        db: Сессия БД
        
    Returns:
        Результат валидации токена с информацией о пользователе
    """
    try:
        logger.info(f"🔍 Валидация токена: {request.token[:10]}...")
        
        # Проверка формата токена
        format_check = token_manager.validate_token_format(request.token)
        if not format_check["valid"]:
            logger.warning(f"❌ Неверный формат токена: {format_check['error']}")
            raise HTTPException(
                status_code=400,
                detail=f"Неверный формат токена: {format_check['error']}"
            )
        
        # Определяем домен
        domain = request.domain or token_manager.extract_domain_from_context()
        
        # Валидация через Kaiten API
        validation_result = await token_manager.validate_token(request.token, domain)
        
        if not validation_result["valid"]:
            logger.warning(f"❌ Токен невалидный: {validation_result.get('error', 'Unknown error')}")
            raise HTTPException(
                status_code=401,
                detail=validation_result.get("error", "Токен некорректен")
            )
        
        logger.info(f"✅ Токен валидный, ролей: {validation_result.get('roles_count', 0)}")
        
        # Вычисляем SHA256 хэш токена
        token_hash = hashlib.sha256(request.token.encode('utf-8')).hexdigest()
        logger.info(f"🔐 Хэш токена: {token_hash[:8]}...")
        
        # Извлекаем user_id из результата валидации
        user_info = validation_result.get('user_info', {})
        kaiten_user_id = user_info.get('id')
        
        if not kaiten_user_id:
            logger.error("❌ Не удалось получить user_id из Kaiten API")
            raise HTTPException(
                status_code=500,
                detail="Не удалось получить информацию о пользователе"
            )
        
        # Ищем или создаем пользователя в БД
        user = db.query(Users).filter(Users.kaiten_user_id == kaiten_user_id).first()
        
        if not user:
            # Создаем нового пользователя
            logger.info(f"👤 Создание нового пользователя: kaiten_user_id={kaiten_user_id}")
            user = Users(
                kaiten_user_id=kaiten_user_id,
                name=user_info.get('full_name', 'Unknown User'),
                email=user_info.get('email'),
                login=user_info.get('username'),
                token_hash=token_hash
            )
            db.add(user)
        else:
            # Обновляем существующего пользователя
            logger.info(f"🔄 Обновление пользователя: id={user.id}, kaiten_user_id={kaiten_user_id}")
            user.token_hash = token_hash
            user.name = user_info.get('full_name', user.name)
            user.email = user_info.get('email', user.email)
            user.login = user_info.get('username', user.login)
        
        db.commit()
        db.refresh(user)
        
        logger.info(f"💾 Токен hash сохранён в БД для user_id={user.id}")
        
        # Сохраняем в кэш с TTL 5 минут
        await data_cache.set_user_token_hash(token_hash, user.id, ttl_minutes=5)
        logger.info(f"⚡ Токен hash сохранён в кэш с TTL 5 мин")
        
        return {
            "valid": True,
            "message": "Токен успешно валидирован",
            "user_id": user.id,
            "kaiten_user_id": kaiten_user_id,
            "user_info": {
                "name": user.name,
                "email": user.email,
                "login": user.login
            },
            "data": validation_result
        }
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Ошибка валидации токена: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка сервера при валидации токена: {str(e)}"
        )

@router.post("/token/save")
async def save_user_token(request: TokenSaveRequest, db: Session = Depends(get_db)):
    """
    Сохранение валидного токена пользователя
    
    Args:
        request: Данные для сохранения токена
        db: Сессия БД
        
    Returns:
        Зашифрованные данные для LocalStorage
    """
    try:
        logger.info(f"💾 Получен запрос на сохранение токена:")
        logger.info(f"   - user_id: {request.user_id}")
        logger.info(f"   - domain: {request.domain}")
        logger.info(f"   - token: {request.token[:20]}...{request.token[-10:] if len(request.token) > 30 else request.token}")
        
        # Проверяем обязательные поля
        if not request.user_id:
            logger.error("❌ user_id не указан")
            raise HTTPException(status_code=422, detail="user_id обязателен")
        
        if not request.token:
            logger.error("❌ token не указан")
            raise HTTPException(status_code=422, detail="token обязателен")
            
        if not request.domain:
            logger.error("❌ domain не указан")
            raise HTTPException(status_code=422, detail="domain обязателен")
        
        # Проверяем формат токена (быстрая проверка)
        format_check = token_manager.validate_token_format(request.token)
        if not format_check["valid"]:
            logger.warning(f"❌ Неверный формат токена: {format_check.get('error')}")
            raise HTTPException(
                status_code=422,
                detail=format_check.get("error", "Неверный формат токена")
            )
        
        logger.info(f"✅ Формат токена корректен, сохраняем без повторной валидации")
        
        # СНАЧАЛА шифруем токен (чтобы получить encrypted_token)
        save_result = await token_manager.save_user_token(
            user_id=request.user_id,
            token=request.token,
            domain=request.domain
        )
        
        if not save_result["success"]:
            logger.error(f"❌ Ошибка шифрования токена: {save_result.get('error')}")
            raise HTTPException(
                status_code=500,
                detail=save_result.get("error", "Ошибка шифрования токена")
            )
        
        # Извлекаем зашифрованный токен
        encrypted_token = save_result["token_data"]["encrypted_token"]
        logger.info(f"🔐 Токен зашифрован: {encrypted_token[:20]}...")
        
        # Вычисляем хэш от ЗАШИФРОВАННОГО токена для БД
        token_hash = hashlib.sha256(encrypted_token.encode('utf-8')).hexdigest()
        logger.info(f"🔐 Хэш зашифрованного токена: {token_hash[:8]}...")
        
        # Ищем или создаем пользователя в БД по kaiten_user_id
        user = db.query(Users).filter(Users.kaiten_user_id == request.user_id).first()
        
        if not user:
            # Создаем нового пользователя
            logger.info(f"👤 Создание нового пользователя: kaiten_user_id={request.user_id}")
            user = Users(
                kaiten_user_id=request.user_id,
                name=f"User {request.user_id}",
                token_hash=token_hash
            )
            db.add(user)
        else:
            # Обновляем хэш токена
            logger.info(f"🔄 Обновление хэша токена для user_id={user.id}, kaiten_user_id={request.user_id}")
            user.token_hash = token_hash
        
        db.commit()
        db.refresh(user)
        
        logger.info(f"💾 Токен hash сохранён в БД для user_id={user.id}")
        
        # Сохраняем в кэш с TTL 5 минут
        await data_cache.set_user_token_hash(token_hash, user.id, ttl_minutes=5)
        logger.info(f"⚡ Токен hash сохранён в кэш с TTL 5 мин")
        
        # Возвращаем результат с зашифрованным токеном (уже вычислено выше)
        logger.info(f"✅ Токен успешно сохранен для пользователя: {request.user_id}")
        return {
            "success": True,
            "message": "Токен успешно сохранен",
            "storage_data": save_result["token_data"]
        }
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Ошибка при сохранении токена: {str(e)}")
        logger.exception(e)
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка сервера при сохранении токена: {str(e)}"
        )

@router.post("/token/validate-and-save")
async def validate_and_save_token(request: TokenSaveRequest):
    """
    Валидация И сохранение токена в одном запросе (оптимизированный метод)
    
    Args:
        request: Данные токена для валидации и сохранения
        
    Returns:
        Результат валидации и зашифрованные данные для LocalStorage
    """
    try:
        logger.info(f"🔄 Валидация и сохранение токена для пользователя: {request.user_id}")
        logger.info(f"   - domain: {request.domain}")
        
        # Проверяем обязательные поля
        if not request.user_id:
            raise HTTPException(status_code=422, detail="user_id обязателен")
        if not request.token:
            raise HTTPException(status_code=422, detail="token обязателен")
        if not request.domain:
            raise HTTPException(status_code=422, detail="domain обязателен")
        
        # Валидируем токен
        validation_result = await token_manager.validate_token(request.token, request.domain)
        
        if not validation_result["valid"]:
            logger.warning(f"❌ Токен не прошел валидацию: {validation_result.get('error')}")
            raise HTTPException(
                status_code=401,
                detail=validation_result.get("error", "Токен некорректен")
            )
        
        logger.info(f"✅ Токен прошел валидацию, сохраняем...")
        
        # Сохраняем валидный токен
        save_result = await token_manager.save_user_token(
            user_id=request.user_id,
            token=request.token,
            domain=request.domain
        )
        
        if save_result["success"]:
            logger.info(f"✅ Токен успешно валидирован и сохранен")
            return {
                "success": True,
                "valid": True,
                "message": "Токен успешно валидирован и сохранен",
                "validation_data": validation_result,
                "storage_data": save_result["token_data"]
            }
        else:
            logger.error(f"❌ Ошибка сохранения токена: {save_result.get('error')}")
            raise HTTPException(
                status_code=500,
                detail=save_result.get("error", "Ошибка сохранения токена")
            )
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Ошибка при валидации и сохранении токена: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка сервера: {str(e)}"
        )

@router.post("/token/check-storage")
async def check_token_from_storage(storage_data: TokenStorageData):
    """
    Проверка наличия токена в LocalStorage
    
    ВАЖНО: Kaiten токены НЕ истекают по времени - они валидны до тех пор,
    пока пользователь их не отзовёт или не сменит. Поэтому мы НЕ делаем
    автоматическую ревалидацию по времени.
    
    Если токен отозван/изменен, API вернёт 403, и фронтенд автоматически
    покажет форму авторизации.
    
    Args:
        storage_data: Данные токена из LocalStorage
        
    Returns:
        Статус токена (всегда валидный если есть в storage)
    """
    try:
        logger.info(f"🔍 Проверка токена из LocalStorage для пользователя: {storage_data.user_id}")
        
        # Проверяем обязательные поля
        if not storage_data.encrypted_token:
            logger.warning("❌ Отсутствует encrypted_token в запросе")
            raise HTTPException(
                status_code=401,
                detail="Токен отсутствует, требуется аутентификация"
            )
        
        # Проверяем что токен можно расшифровать
        decrypted_token = token_manager.get_user_token_from_storage(storage_data.dict())
        
        if not decrypted_token:
            logger.warning("❌ Не удалось расшифровать токен - возможно ключ шифрования изменился")
            raise HTTPException(
                status_code=401,
                detail="Токен поврежден, требуется повторная аутентификация"
            )
        
        logger.info("✅ Токен в storage корректен")
        return {
            "valid": True,
            "needs_revalidation": False,
            "message": "Токен валиден"
        }
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Ошибка проверки токена из storage: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка сервера при проверке токена: {str(e)}"
        )

class RevokeTokenRequest(BaseModel):
    user_id: Union[str, int]  # Может быть как строкой, так и числом

@router.delete("/token/revoke")
async def revoke_user_token(request: RevokeTokenRequest):
    """
    Отзыв токена пользователя (очистка на стороне клиента)
    
    Args:
        request: Данные запроса с user_id
        
    Returns:
        Подтверждение отзыва токена
    """
    try:
        logger.info(f"🚪 Отзыв токена для пользователя: {request.user_id}")
        
        # В нашем случае токены хранятся только в LocalStorage,
        # поэтому просто возвращаем подтверждение
        # Реальная очистка происходит на фронтенде
        
        return {
            "success": True,
            "message": "Токен отозван, LocalStorage следует очистить",
            "user_id": request.user_id
        }
        
    except Exception as e:
        logger.error(f"❌ Ошибка отзыва токена: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка сервера при отзыве токена: {str(e)}"
        )
