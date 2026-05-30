"""
Main module for HR addon for Kaiten
FastAPI server setup, routing and integrations
"""

import os
import json
import time
import uvicorn
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from dotenv import load_dotenv
from services.background_data_loader import background_loader
from core.logging_config import setup_logging, get_logger
from pathlib import Path

# Загрузка переменных окружения
load_dotenv()

# Создаем директорию для логов, если её нет
logs_dir = Path("/app/logs")
logs_dir.mkdir(parents=True, exist_ok=True)

# Единое логирование через стандартный logging
setup_logging()
log = get_logger(__name__)

# Middleware для предотвращения кэширования во время разработки
class NoCacheMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        
        # Добавляем заголовки для предотвращения кэширования
        # только для HTML файлов и во время разработки
        if (request.url.path.endswith('.html') or 
            request.url.path in ['/', '/hr-questionnaire.html', '/settings.html']):
            
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
            response.headers["X-Cache-Busting"] = "enabled"
            response.headers["ETag"] = f'"v2.0.0-{int(time.time())}"'
            response.headers["Last-Modified"] = time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime())
            
        return response

# УДАЛЕНО: Дублированная функция lifespan - используем единственную версию ниже

# Дублированные импорты удалены - используем импорты ниже

# Lifespan: инициализация и завершение приложения
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Управление жизненным циклом приложения"""
    try:
        log.info("Инициализация приложения...")
        
        # Запускаем фоновый загрузчик данных
        await background_loader.start()
        
        log.info("Фоновый загрузчик данных запущен")
        log.info("Приложение инициализировано успешно")
        
        yield  # Приложение работает
        
    except Exception as e:
        log.error(f"Ошибка инициализации: {e}")
        log.error("Traceback:", exc_info=True)
        raise
    finally:
        # Завершение работы
        try:
            log.info("Завершение работы приложения...")
            await background_loader.stop()
            log.info("Приложение корректно завершено")
        except Exception as e:
            log.warning(f"Ошибка при завершении: {e}")

# Создание приложения FastAPI
app = FastAPI(
    title="Kaiten HR Addon",
    description="HR questionnaire for Kaiten with custom fields",
    version="1.0.0",
    docs_url="/docs" if os.getenv("DEBUG", "false").lower() == "true" else None,
    lifespan=lifespan
)

# CORS для интеграции с Kaiten
allowed_origins = [
    "https://company.kaiten.ru",
    "http://localhost:*",
    "https://localhost:*",
    "https://hr-addon.example.com",
    "http://127.0.0.1:*",
]

# В DEBUG режиме разрешаем все для удобства разработки
if os.getenv("DEBUG", "false").lower() == "true":
    log.info("🔓 DEBUG режим: CORS открыт для всех доменов")
    allowed_origins = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Подключаем корпоративный security middleware
from core.security_middleware import CorporateSecurityMiddleware
security_enabled = os.getenv('ENABLE_API_SECURITY', 'true').lower() == 'true'
debug_mode = os.getenv('DEBUG', 'false').lower() == 'true'

# Включаем security middleware с отладочным режимом
if debug_mode and not security_enabled:
    log.info("🔓 Security middleware отключен в DEBUG режиме")
else:
    app.add_middleware(CorporateSecurityMiddleware, enabled=security_enabled)
    log.info("🛡️ Corporate Security Middleware подключен")

# Добавляем middleware для предотвращения кэширования во время разработки
if os.getenv("DEBUG", "false").lower() == "true":
    app.add_middleware(NoCacheMiddleware)

# Системные API endpoints (доступны без security middleware)
@app.get("/api/health")
async def health_check():
    """Health check endpoint для мониторинга"""
    return {
        "status": "healthy",
        "service": "kaiten-hr-addon", 
        "version": "1.0.0",
        "security": "corporate-network"
    }

@app.get("/api/security/status")
async def security_status():
    """Информация о настройках безопасности"""
    return {
        "security_enabled": os.getenv('ENABLE_API_SECURITY', 'true').lower() == 'true',
        "allowed_domains": os.getenv('ALLOWED_KAITEN_DOMAINS', 'company.kaiten.ru'),
        "cors_mode": "restricted" if not os.getenv("DEBUG", "false").lower() == "true" else "open",
        "environment": os.getenv('ENVIRONMENT', 'production')
    }

# Маршруты API
from api.auth_routes import router as auth_router
from api.questionnaire_routes import router as questionnaire_router
from api.form_routes import router as form_router
from api.reference_routes import router as reference_router
from api.board_settings_routes import router as board_settings_router
from api.kaiten_routes import router as kaiten_router
from api.cache_routes import router as cache_router

app.include_router(auth_router, prefix="/api/auth", tags=["authentication"])
app.include_router(questionnaire_router)
app.include_router(form_router)
app.include_router(reference_router, prefix="/api/reference", tags=["reference-data"])
app.include_router(board_settings_router)  # Board settings endpoints
app.include_router(kaiten_router)  # Kaiten API integration endpoints
app.include_router(cache_router, tags=["cache-management"])  # Cache management endpoints


@app.post("/api/cache/reload")
async def cache_reload():
    """Принудительно перезагрузить кэш"""
    try:
        await background_loader.force_reload()
        
        return {
            "status": "success",
            "message": "Кэш перезагружен"
        }
    except Exception as e:
        return {
            "status": "error",
            "error": str(e)
        }

# Отдельный endpoint для addon.json
@app.get("/addon.json")
async def get_addon_config(request: Request):
    """Return addon configuration with cache busting"""
    try:
        with open("frontend/addon.json", "r", encoding="utf-8") as f:
            config = json.load(f)
            
        # Добавляем timestamp для cache busting
        timestamp = int(time.time() * 1000)  # Миллисекунды

        # Base URL (scheme://host[:port]) - можно переопределить переменной окружения
        # Если ADDON_BASE_URL задан, используем его (например: https://hr-addon.example.com)
        base_env = os.getenv('ADDON_BASE_URL')
        if base_env:
            base = base_env.rstrip('/')
        else:
            # fallback к base_url запроса
            base = str(request.base_url).rstrip('/')

        def make_absolute(url: str) -> str:
            # Если уже абсолютный - не менять
            if url.startswith('http://') or url.startswith('https://'):
                return url
            # Относительный путь — склеиваем с base
            return f"{base}{url if url.startswith('/') else '/' + url}"

        # Обновляем settings.url если есть
        if isinstance(config.get('settings'), dict) and 'url' in config['settings']:
            orig = config['settings']['url']
            abs_url = make_absolute(orig)
            separator = '&' if '?' in abs_url else '?'
            config['settings']['url'] = f"{abs_url}{separator}cb={timestamp}"

        # Определяем Kaiten домен из заголовков запроса
        kaiten_domain = None
        referer = request.headers.get('referer') or request.headers.get('referrer')
        if referer:
            try:
                from urllib.parse import urlparse
                referer_parsed = urlparse(referer)
                if 'kaiten.ru' in referer_parsed.hostname:
                    kaiten_domain = referer_parsed.hostname
                    log.info(f"Определен Kaiten домен из referer: {kaiten_domain}")
            except Exception as e:
                log.warning(f"Не удалось извлечь домен из referer: {e}")

        # Обновляем customFields URL-ы с абсолютными адресами и cache-busting
        for field in config.get("customFields", []):
            if "url" in field and field["url"]:
                orig = field['url']
                abs_url = make_absolute(orig)
                separator = '&' if '?' in abs_url else '?'
                
                # Добавляем cache-busting
                field["url"] = f"{abs_url}{separator}cb={timestamp}"
                
                # Добавляем kaiten_domain если определен
                if kaiten_domain:
                    field["url"] += f"&kaiten_domain={kaiten_domain}"
        
        # Возвращаем с заголовками no-cache
        response = JSONResponse(content=config)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        
        return response
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Addon configuration not found")

@app.get("/force-refresh")
async def force_refresh(request: Request):
    """Endpoint для принудительного сброса кэша"""
    timestamp = int(time.time() * 1000)
    
    # Base URL - можно переопределить переменной окружения (такая же логика как в addon.json)
    base_env = os.getenv('ADDON_BASE_URL')
    if base_env:
        base = base_env.rstrip('/')
    else:
        base = str(request.base_url).rstrip('/')
    
    addon_url = f"{base}/addon.json?cb={timestamp}"
    questionnaire_url = f"{base}/hr-questionnaire.html?v=2.0.0&cb={timestamp}"

    return {
        "message": "Cache busting activated",
        "timestamp": timestamp,
        "version": "2.0.0",
        "instructions": [
            "1. Перезагрузите Kaiten страницу (Ctrl+F5)",
            "2. Очистите кэш браузера", 
            "3. Переустановите аддон в Kaiten",
            "4. Используйте новый URL с timestamp"
        ],
        "addon_url": addon_url,
        "questionnaire_url": questionnaire_url
    }

# Статические файлы — JavaScript и конфигурация
app.mount("/js", StaticFiles(directory="frontend/js"), name="js")

# Тестовые файлы в корне
app.mount("/test", StaticFiles(directory=".", html=True), name="test_files")

# HTML-страницы и формы (в конце — для корректной маршрутизации)
app.mount("/", StaticFiles(directory="frontend/views", html=True), name="views")

if __name__ == "__main__":
    port = int(os.getenv('ADDON_PORT', 1111))
    debug = os.getenv('DEBUG', 'false').lower() == 'true'
    
    log.info(f"Starting Kaiten HR Addon server on port {port}")
    log.debug(f"Debug mode: {'enabled' if debug else 'disabled'}")
    if debug:
        log.info(f"API documentation: http://localhost:{port}/docs")
    log.info(f"Addon configuration: http://localhost:{port}/addon.json")
    
    uvicorn.run(
        "app:app",
        host="0.0.0.0",
        port=port,
        reload=False,  # Отключаем reload чтобы избежать проблем с multiprocessing
        log_level="warning",  # Минимальный уровень логирования uvicorn
        access_log=False,  # Disable access logs to prevent conflicts
        use_colors=True,
    )
