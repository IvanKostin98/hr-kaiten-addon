"""
Authentication Dependency для FastAPI
Проверяет наличие и валидность Kaiten токена в заголовке X-Kaiten-Token
"""
import hashlib
import hmac
import os
from fastapi import Header, HTTPException, Depends
from sqlalchemy.orm import Session
from typing import Optional

from models.database import get_db, Users
from services.data_cache_service import data_cache
from core.logging_config import get_logger

log = get_logger(__name__)


def _valid_addon_internal_token(presented: Optional[str]) -> bool:
    """Тот же секрет, что в CorporateSecurityMiddleware (employee-email-filler → addon)."""
    secret = (os.getenv("ADDON_INTERNAL_SERVICE_TOKEN") or "").strip()
    if not secret or not presented:
        return False
    presented = presented.strip()
    try:
        return hmac.compare_digest(
            presented.encode("utf-8"),
            secret.encode("utf-8"),
        )
    except Exception:
        return False


def _internal_service_user() -> Users:
    """Не сохраняется в БД; для Depends. Реальный user_id в журнале берётся из тела запроса (get_or_create_user)."""
    return Users(
        id=999,
        kaiten_user_id=1,
        name="INTERNAL_SERVICE",
        token_hash="internal_service",
    )


async def _user_from_session_token(x_kaiten_token: str, db: Session) -> Optional[Users]:
    """Пользовательская сессия из UI (хэш токена в БД). API-ключ Kaiten сюда не подходит."""
    token_hash = hashlib.sha256(x_kaiten_token.encode("utf-8")).hexdigest()
    log.debug(f"🔍 Проверка токена: {token_hash[:8]}...")

    user_id = await data_cache.get_user_by_token_hash(token_hash)

    if user_id:
        log.debug(f"⚡ Токен найден в кэше: user_id={user_id}")
        user = db.query(Users).filter(Users.id == user_id).first()
        if user:
            log.debug(f"✅ Аутентификация успешна: user_id={user.id}, name={user.name}")
            return user
        log.warning(f"⚠️ Пользователь user_id={user_id} в кэше но отсутствует в БД")
        await data_cache.invalidate_user_token(user_id)

    log.debug(f"🔍 Поиск токена в БД: {token_hash[:8]}...")
    user = db.query(Users).filter(Users.token_hash == token_hash).first()

    if user:
        log.info(f"💾 Токен найден в БД, добавляем в кэш: user_id={user.id}")
        await data_cache.set_user_token_hash(token_hash, user.id, ttl_minutes=5)
        log.info(f"✅ Аутентификация успешна: user_id={user.id}, kaiten_user_id={user.kaiten_user_id}, name={user.name}")
    return user


async def verify_kaiten_token(
    x_kaiten_token: Optional[str] = Header(None),
    x_addon_internal_token: Optional[str] = Header(None, alias="X-Addon-Internal-Token"),
    db: Session = Depends(get_db),
) -> Users:
    """
    Проверка токена Kaiten для защиты API эндпоинтов.

    Дополнительно: заголовок X-Addon-Internal-Token + ADDON_INTERNAL_SERVICE_TOKEN —
    вызовы сервисов (employee-email-filler) с KAITEN_API_KEY в X-Kaiten-Token для Kaiten API,
    без пользовательской сессии в БД аддона.
    """
    debug_mode = os.getenv("DEBUG_MODE", "false").lower() == "true"
    if debug_mode:
        log.warning("⚠️ DEBUG_MODE: Проверка токена пропущена - возвращаем фиктивного пользователя")
        return Users(id=999, kaiten_user_id=1, name="DEBUG_USER", token_hash="debug")

    if _valid_addon_internal_token(x_addon_internal_token):
        log.info("✅ Аутентификация: внутренний сервис (X-Addon-Internal-Token)")
        return _internal_service_user()

    if not x_kaiten_token:
        log.warning("🚫 Доступ запрещён")
        raise HTTPException(
            status_code=403,
            detail={
                "error": "authentication_required",
                "message": "Требуется аутентификация.",
            },
        )

    user = await _user_from_session_token(x_kaiten_token, db)
    if not user:
        log.warning("🚫 Токен не найден в БД (ожидается сессия из UI или X-Addon-Internal-Token для сервисов)")
        raise HTTPException(
            status_code=403,
            detail={
                "error": "invalid_token",
                "message": "Токен недействителен или истёк. Пожалуйста, войдите заново через /api/auth/token/validate",
            },
        )
    return user


async def get_optional_user(
    x_kaiten_token: Optional[str] = Header(None),
    x_addon_internal_token: Optional[str] = Header(None, alias="X-Addon-Internal-Token"),
    db: Session = Depends(get_db),
) -> Optional[Users]:
    """
    Опциональная аутентификация - не требует токен обязательно.
    """
    debug_mode = os.getenv("DEBUG_MODE", "false").lower() == "true"
    if debug_mode:
        return Users(id=999, kaiten_user_id=1, name="DEBUG_USER", token_hash="debug")

    if _valid_addon_internal_token(x_addon_internal_token):
        return _internal_service_user()

    if not x_kaiten_token:
        return None

    return await _user_from_session_token(x_kaiten_token, db)
