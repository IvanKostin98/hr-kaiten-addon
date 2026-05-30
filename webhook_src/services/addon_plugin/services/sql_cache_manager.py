"""
Система кэширования SQL результатов для оптимизации производительности
"""
import asyncio
import logging
import hashlib
import json
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict
from sqlalchemy import text
from models.database import get_session

logger = logging.getLogger(__name__)

@dataclass
class CacheEntry:
    """Запись в кэше"""
    data: List[Dict[str, Any]]
    created_at: datetime
    expires_at: datetime
    query_hash: str
    
    def is_expired(self) -> bool:
        """Проверить, истек ли срок действия кэша"""
        return datetime.utcnow() >= self.expires_at
    
    def to_dict(self) -> Dict:
        """Преобразовать в словарь для сериализации"""
        result = asdict(self)
        result['created_at'] = self.created_at.isoformat()
        result['expires_at'] = self.expires_at.isoformat()
        return result

class SQLCacheManager:
    """
    Менеджер кэширования SQL результатов
    
    Обновляет кэш при старте приложения и каждые 10 минут.
    Обеспечивает мгновенную загрузку справочников без обращения к БД.
    """
    
    def __init__(self, cache_duration_minutes: int = 10):
        self.cache_duration = timedelta(minutes=cache_duration_minutes)
        self.cache: Dict[str, CacheEntry] = {}
        self.known_queries: Dict[str, str] = {}  # question_id -> sql_query
        self.background_task: Optional[asyncio.Task] = None
        self._running = False
        
    def _generate_cache_key(self, sql_query: str, filter_value: str = None) -> str:
        """Генерировать ключ кэша на основе SQL запроса и фильтра"""
        # Нормализуем запрос (убираем лишние пробелы)
        normalized_query = ' '.join(sql_query.split())
        
        # Создаем уникальный ключ
        cache_content = f"{normalized_query}|{filter_value or ''}"
        return hashlib.md5(cache_content.encode()).hexdigest()
    
    def register_sql_query(self, question_id: int, sql_query: str):
        """Регистрировать SQL запрос для вопроса"""
        if sql_query and sql_query.strip():
            self.known_queries[str(question_id)] = sql_query.strip()
            logger.info(f"📝 Зарегистрирован SQL запрос для вопроса {question_id}")
    
    def _execute_sql_query(self, sql_query: str, filter_value: str = None) -> List[Dict[str, Any]]:
        """Выполнить SQL запрос и вернуть результат"""
        try:
            session = get_session()
            
            # Подготавливаем параметры для запроса
            params = {}
            if filter_value is not None:
                params['filter_value'] = filter_value
            
            # Выполняем запрос
            result = session.execute(text(sql_query), params)
            
            # Формируем список опций
            options = []
            for row in result:
                # УМНЫЙ ФОРМАТ: читаем по алиасам колонок, а не по позициям
                row_dict = dict(row._mapping)  # Преобразуем row в словарь по именам колонок
                
                option = {
                    'value': str(row_dict.get('value', '')) if row_dict.get('value') is not None else '',
                    'guid': str(row_dict.get('guid', '')) if row_dict.get('guid') is not None else '',
                }
                
                # Добавляем parent_value если есть (для зависимых полей)
                if 'parent_value' in row_dict and row_dict['parent_value'] is not None:
                    option['parent_value'] = str(row_dict['parent_value'])
                
                options.append(option)
                
                options.append(option)
            
            session.close()
            logger.info(f"✅ SQL запрос выполнен успешно, получено {len(options)} опций")
            return options
            
        except Exception as e:
            logger.error(f"❌ Ошибка выполнения SQL запроса: {str(e)}")
            if 'session' in locals():
                session.close()
            return []
    
    def get_cached_result(self, sql_query: str, filter_value: str = None) -> Optional[List[Dict[str, Any]]]:
        """Получить результат из кэша"""
        cache_key = self._generate_cache_key(sql_query, filter_value)
        
        if cache_key in self.cache:
            entry = self.cache[cache_key]
            if not entry.is_expired():
                logger.info(f"🚀 Результат получен из кэша: {len(entry.data)} записей")
                return entry.data
            else:
                # Удаляем устаревшую запись
                del self.cache[cache_key]
                logger.info(f"🗑️ Удалена устаревшая запись из кэша")
        
        return None
    
    def cache_result(self, sql_query: str, data: List[Dict[str, Any]], filter_value: str = None):
        """Сохранить результат в кэш"""
        cache_key = self._generate_cache_key(sql_query, filter_value)
        expires_at = datetime.utcnow() + self.cache_duration
        
        entry = CacheEntry(
            data=data,
            created_at=datetime.utcnow(),
            expires_at=expires_at,
            query_hash=cache_key
        )
        
        self.cache[cache_key] = entry
        logger.info(f"💾 Результат сохранен в кэш: {len(data)} записей, истекает {expires_at}")
    
    def get_reference_data_by_source(self, source: str, filter_value: str = None) -> List[Dict[str, Any]]:
        """Получить справочные данные по source коду"""
        cache_key = f"reference_data_{source}"
        
        if cache_key in self.cache:
            entry = self.cache[cache_key]
            if not entry.is_expired():
                data = entry.data
                
                # Применяем фильтрацию если нужно
                if filter_value:
                    filtered_data = self._filter_reference_data(data, filter_value)
                    logger.info(f"🔍 Отфильтровано {len(filtered_data)} записей по значению '{filter_value}' для '{source}'")
                    return filtered_data
                
                logger.info(f"🚀 Данные получены из кэша для '{source}': {len(data)} записей")
                return data
        
        logger.warning(f"⚠️ Данные для источника '{source}' не найдены в кэше")
        return []
    
    def _filter_reference_data(self, data: List[Dict[str, Any]], filter_value: str) -> List[Dict[str, Any]]:
        """Фильтровать справочные данные по parent_value"""
        filtered = []
        for item in data:
            parent_value = item.get('parent_value')
            if parent_value and parent_value == filter_value:
                filtered.append(item)
            elif not parent_value and not filter_value:
                # Если нет parent_value и нет фильтра - добавляем элемент
                filtered.append(item)
        
        return filtered
    
    async def preload_all_known_queries(self):
        """Предзагрузить все известные SQL запросы в кэш"""
        logger.info(f"🚀 Начинаем предзагрузку {len(self.known_queries)} SQL запросов...")
        
        loaded_count = 0
        for question_id, sql_query in self.known_queries.items():
            try:
                # Загружаем основной запрос (без фильтра)
                result = self._execute_sql_query(sql_query)
                if result:
                    self.cache_result(sql_query, result)
                    loaded_count += 1
                    logger.info(f"✅ Предзагружен запрос для вопроса {question_id}: {len(result)} записей")
                else:
                    logger.warning(f"⚠️ Пустой результат для вопроса {question_id}")
                    
            except Exception as e:
                logger.error(f"❌ Ошибка предзагрузки запроса для вопроса {question_id}: {str(e)}")
        
        logger.info(f"🎉 Предзагрузка завершена: {loaded_count}/{len(self.known_queries)} запросов")
    
    async def _background_cache_updater(self):
        """Фоновая задача обновления кэша каждые 10 минут"""
        while self._running:
            try:
                await asyncio.sleep(600)  # 10 минут
                if self._running:  # Проверяем еще раз после ожидания
                    logger.info("🔄 Плановое обновление кэша...")
                    await self.preload_all_known_queries()
                    
            except asyncio.CancelledError:
                logger.info("📴 Фоновое обновление кэша остановлено")
                break
            except Exception as e:
                logger.error(f"❌ Ошибка в фоновом обновлении кэша: {str(e)}")
    
    async def start_background_updates(self):
        """Запустить фоновое обновление кэша"""
        if self.background_task is None or self.background_task.done():
            self._running = True
            self.background_task = asyncio.create_task(self._background_cache_updater())
            logger.info("🚀 Фоновое обновление кэша запущено")
    
    async def stop_background_updates(self):
        """Остановить фоновое обновление кэша"""
        self._running = False
        if self.background_task and not self.background_task.done():
            self.background_task.cancel()
            try:
                await self.background_task
            except asyncio.CancelledError:
                pass
            logger.info("📴 Фоновое обновление кэша остановлено")
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Получить статистику кэша"""
        total_entries = len(self.cache)
        expired_entries = sum(1 for entry in self.cache.values() if entry.is_expired())
        active_entries = total_entries - expired_entries
        
        return {
            'total_entries': total_entries,
            'active_entries': active_entries,
            'expired_entries': expired_entries,
            'known_queries': len(self.known_queries),
            'cache_duration_minutes': self.cache_duration.total_seconds() / 60,
            'background_running': self._running
        }

    def clear_cache(self):
        """Очистить весь кэш"""
        cleared_count = len(self.cache)
        self.cache.clear()
        logger.info(f"🗑️ Кэш очищен: удалено {cleared_count} записей")

# Глобальный экземпляр кэш-менеджера
sql_cache_manager = SQLCacheManager()