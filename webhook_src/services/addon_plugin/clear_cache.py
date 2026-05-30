#!/usr/bin/env python3
"""
Утилита для очистки кэша браузера - добавляет версию к статическим файлам
"""
import time
import os
from core.logging_config import setup_loguru_logging, get_logger

# Setup loguru
setup_loguru_logging()
log = get_logger(__name__)

def clear_browser_cache():
    """Принудительно очищаем кэш браузера"""
    
    # Добавляем временную метку к файлам
    timestamp = int(time.time())
    log.info(f"🧹 Очистка кэша браузера, временная метка: {timestamp}")
    
    # Создаем URL с версией для принудительной перезагрузки
    cache_clear_url = f"http://localhost:1111/hr-questionnaire.html?v={timestamp}&bust=1"
    
    log.info("🔄 Для очистки кэша:")
    log.info(f"1. Откройте: {cache_clear_url}")
    log.info("2. Или нажмите Ctrl+Shift+R в браузере")
    log.info("3. Или откройте DevTools (F12) и зажмите Обновить -> Empty Cache and Hard Reload")
    
    return cache_clear_url

if __name__ == "__main__":
    clear_browser_cache()