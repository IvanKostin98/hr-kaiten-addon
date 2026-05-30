"""
Corporate Security Middleware for Kaiten HR Addon
Защита API от несанкционированного доступа в корпоративной сети
"""

import hmac
import os
from typing import List
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from core.logging_config import get_logger

logger = get_logger(__name__)

class CorporateSecurityMiddleware(BaseHTTPMiddleware):
    """
    Middleware для защиты API в корпоративной сети.
    
    Проверяет:
    1. Referrer - запрос должен идти из Kaiten
    2. User-Agent - блокирует API клиенты (Postman, curl и т.д.)
    3. Логирует все заблокированные попытки
    """
    
    def __init__(self, app, enabled: bool = True):
        super().__init__(app)
        # Проверяем DEBUG режим из переменной окружения
        debug_mode = os.getenv('DEBUG_MODE', 'false').lower() == 'true'
        self.enabled = enabled and not debug_mode
        self.allowed_domains = self._get_allowed_domains()
        self._internal_service_token = (os.getenv("ADDON_INTERNAL_SERVICE_TOKEN") or "").strip()
        
        if debug_mode:
            logger.warning("⚠️⚠️⚠️ DEBUG_MODE ВКЛЮЧЕН - Corporate Security Middleware ОТКЛЮЧЕН!")
            logger.warning("⚠️⚠️⚠️ НЕ ИСПОЛЬЗУЙТЕ DEBUG_MODE В ПРОДАКШЕНЕ!")
        elif self.enabled:
            logger.info("🛡️ Corporate Security Middleware включен")
            logger.info(f"   Разрешенные домены: {', '.join(self.allowed_domains)}")
            if self._internal_service_token:
                logger.info("   Внутренние вызовы: X-Addon-Internal-Token (ADDON_INTERNAL_SERVICE_TOKEN)")
        else:
            logger.info("⚠️ Corporate Security Middleware отключен (enabled=False)")
    
    def _get_allowed_domains(self) -> List[str]:
        """Получаем список разрешенных доменов из переменных окружения"""
        domains_str = os.getenv('ALLOWED_KAITEN_DOMAINS', 'company.kaiten.ru,localhost,127.0.0.1')
        return [domain.strip() for domain in domains_str.split(',')]
    
    async def dispatch(self, request: Request, call_next):
        """Основная логика проверки безопасности"""
        
        # Пропускаем если middleware отключен
        if not self.enabled:
            return await call_next(request)
        
        # Проверяем только API endpoints
        if request.url.path.startswith('/api/'):
            security_check = self._check_request_security(request)
            
            if not security_check["allowed"]:
                return self._block_request(security_check["reason"], request)
        
        # Запрос прошел проверку
        return await call_next(request)
    
    def _internal_service_authorized(self, request: Request) -> bool:
        """Сервер-сервер (employee-email-filler и др.): общий секрет, без Referer/User-Agent браузера."""
        if not self._internal_service_token:
            return False
        presented = (request.headers.get("X-Addon-Internal-Token") or "").strip()
        if not presented:
            return False
        try:
            return hmac.compare_digest(
                presented.encode("utf-8"),
                self._internal_service_token.encode("utf-8"),
            )
        except Exception:
            return False
    
    def _check_request_security(self, request: Request) -> dict:
        """
        Проверяет безопасность запроса
        
        Returns:
            dict: {"allowed": bool, "reason": str}
        """
        if self._internal_service_authorized(request):
            return {"allowed": True, "reason": "Internal service token"}
        
        # ОТЛАДОЧНОЕ логирование всех заголовков
        logger.info(f"🔍 SECURITY DEBUG: проверяем запрос {request.method} {request.url.path}")
        logger.info(f"   Referrer: '{request.headers.get('referer', 'НЕТ')}'")
        logger.info(f"   Origin: '{request.headers.get('origin', 'НЕТ')}'")
        logger.info(f"   User-Agent: '{request.headers.get('user-agent', 'НЕТ')[:100]}...'")
        logger.info(f"   Accept-Language: '{request.headers.get('accept-language', 'НЕТ')}'")
        logger.info(f"   X-Forwarded-For: '{request.headers.get('x-forwarded-for', 'НЕТ')}'")
        
        # 1. Проверка Referrer
        referrer = request.headers.get('referer', '').lower()
        origin = request.headers.get('origin', '').lower()
        
        # Разрешаем запросы без referrer только для некоторых endpoints
        if not referrer and not origin:
            # Для health check и подобных системных endpoint'ов
            if request.url.path in ['/api/health', '/api/status', '/api/security/status']:
                logger.info("✅ SECURITY: системный endpoint, разрешаем")
                return {"allowed": True, "reason": "System endpoint"}
            else:
                logger.warning(f"❌ SECURITY: нет referrer/origin для {request.url.path}")
                return {"allowed": False, "reason": "Missing referrer and origin headers"}
        
        # Проверяем что referrer или origin содержит разрешенный домен
        check_header = referrer or origin
        referrer_valid = any(domain in check_header for domain in self.allowed_domains)
        
        if not referrer_valid:
            logger.warning(f"❌ SECURITY: недопустимый referrer/origin: {check_header}")
            logger.info(f"   Разрешенные домены: {self.allowed_domains}")
            return {"allowed": False, "reason": f"Invalid referrer/origin: {check_header}"}
        
        # 2. Проверка User-Agent (блокируем явные API клиенты)
        user_agent = request.headers.get('user-agent', '').lower()
        blocked_agents = [
            'postman', 'insomnia', 'curl', 'python-requests', 'httpie',
            'wget', 'python-urllib', 'python/3', 'requests/', 'http.rb'
        ]
        
        agent_blocked = any(agent in user_agent for agent in blocked_agents)
        if agent_blocked:
            return {"allowed": False, "reason": f"Blocked user-agent: {user_agent[:50]}"}
        
        # 3. Дополнительная проверка: у браузеров обычно есть Accept-Language
        if not user_agent.startswith('mozilla') and not request.headers.get('accept-language'):
            return {"allowed": False, "reason": "Missing browser headers"}
        
        return {"allowed": True, "reason": "Passed all checks"}
    
    def _block_request(self, reason: str, request: Request) -> JSONResponse:
        """Блокирует запрос и логирует информацию"""
        
        # Детальное логирование заблокированного запроса
        logger.warning("🚫 Заблокирован несанкционированный запрос к API")
        logger.info(f"   Причина: {reason}")
        logger.info(f"   URL: {request.method} {request.url}")
        logger.info(f"   IP: {request.client.host if request.client else 'Unknown'}")
        logger.info(f"   User-Agent: {request.headers.get('user-agent', 'N/A')}")
        logger.info(f"   Referrer: {request.headers.get('referer', 'N/A')}")
        logger.info(f"   Origin: {request.headers.get('origin', 'N/A')}")
        
        # Возвращаем ошибку доступа
        return JSONResponse(
            status_code=403,
            content={
                "detail": "Access denied: Corporate network security policy",
                "message": "This API is only accessible from authorized Kaiten interfaces",
                "code": "SECURITY_VIOLATION"
            },
            headers={
                "X-Security-Policy": "corporate-network",
                "X-Access-Level": "kaiten-only"
            }
        )


def create_security_middleware(app) -> CorporateSecurityMiddleware:
    """
    Фабричная функция для создания middleware с правильными настройками
    """
    
    # Проверяем настройки
    security_enabled = os.getenv('ENABLE_API_SECURITY', 'true').lower() == 'true'
    debug_mode = os.getenv('DEBUG', 'false').lower() == 'true'
    
    # В DEBUG режиме можно отключить для удобства разработки
    if debug_mode and not security_enabled:
        logger.info("🔓 Security middleware отключен в DEBUG режиме")
        enabled = False
    else:
        enabled = security_enabled
    
    return CorporateSecurityMiddleware(app, enabled=enabled)