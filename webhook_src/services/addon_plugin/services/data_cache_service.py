"""
DataCacheService - сервис для кэширования данных анкет в памяти.
Хранит все данные из БД в памяти для мгновенного доступа без обращения к БД при каждом запросе.
"""
import asyncio
from typing import Dict, List, Optional, Any
from datetime import datetime
import json
from core.logging_config import get_logger

log = get_logger(__name__)

class DataCacheService:
    """
    Сервис для кэширования данных анкет в памяти.
    Предоставляет мгновенный доступ к данным без обращения к БД.
    """
    
    def __init__(self):
        # Кэш данных анкет по board_id -> questionnaire_id -> данные
        self._questionnaires_cache: Dict[int, Dict[int, Dict[str, Any]]] = {}
        
        # Кэш настроек досок
        self._board_settings_cache: Dict[int, Dict[str, Any]] = {}
        
        # Кэш меток времени ответов: {kaiten_card_id: last_updated}
        self._card_answers_timestamps: Dict[int, datetime] = {}
        
        # Кэш токенов: token_hash -> user_id
        self._token_hash_cache: Dict[str, int] = {}
        
        # TTL для токенов: token_hash -> expiration_time
        self._token_cache_ttl: Dict[str, datetime] = {}
        
        # Метаданные кэша
        self._last_updated: Optional[datetime] = None
        self._cache_lock = asyncio.Lock()
        
        log.info("DataCacheService инициализирован")
    
    async def get_questionnaire_data(self, board_id: int, questionnaire_id: int) -> Optional[Dict[str, Any]]:
        """
        Получить данные анкеты из кэша.
        
        Args:
            board_id: ID доски
            questionnaire_id: ID анкеты
            
        Returns:
            Данные анкеты или None если не найдено
        """
        log.info(f"DEBUG GET_CACHE: Запрос данных board_id={board_id}, questionnaire_id={questionnaire_id}")
        async with self._cache_lock:
            # Отладочная информация о состоянии кэша
            log.info(f"DEBUG GET_CACHE: Всего досок в кэше: {len(self._questionnaires_cache)}")
            log.info(f"DEBUG GET_CACHE: Доски в кэше: {list(self._questionnaires_cache.keys())}")
            
            board_cache = self._questionnaires_cache.get(board_id, {})
            log.info(f"DEBUG GET_CACHE: Анкет для доски {board_id}: {len(board_cache)}")
            if board_cache:
                log.info(f"DEBUG GET_CACHE: ID анкет в доске {board_id}: {list(board_cache.keys())}")
            
            questionnaire_data = board_cache.get(questionnaire_id)
            
            if questionnaire_data:
                log.info(f"Данные анкеты {questionnaire_id} для доски {board_id} найдены в кэше")
                
                # Проверяем наличие preloaded_options
                preloaded_options = questionnaire_data.get('preloaded_options', {})
                log.info(f"DEBUG GET_CACHE: preloaded_options в найденных данных: {len(preloaded_options) if isinstance(preloaded_options, dict) else 'НЕ DICT'}")
                
                return questionnaire_data.copy()  # Возвращаем копию для безопасности
            else:
                log.warning(f"Данные анкеты {questionnaire_id} для доски {board_id} не найдены в кэше")
                return None
    

    
    async def set_questionnaire_data(self, board_id: int, questionnaire_id: int, data: Dict[str, Any]):
        """
        Сохранить данные анкеты в кэш.
        
        Args:
            board_id: ID доски
            questionnaire_id: ID анкеты
            data: Данные анкеты
        """
        # DEBUG: Проверим что сохраняется в кэш
        log.info(f"DEBUG CACHE: Сохраняем в кэш board_id={board_id}, questionnaire_id={questionnaire_id}")
        log.info(f"DEBUG CACHE: Данные есть: {data is not None}, тип: {type(data)}")
        if data and isinstance(data, dict):
            log.info(f"DEBUG CACHE: Ключи данных: {list(data.keys())}")
            preloaded_options = data.get('preloaded_options', {})
            log.info(f"DEBUG CACHE: preloaded_options есть: {preloaded_options is not None}, размер: {len(preloaded_options) if isinstance(preloaded_options, dict) else 'НЕ DICT'}")
        
    # breakpoint removed
        
        async with self._cache_lock:
            if board_id not in self._questionnaires_cache:
                self._questionnaires_cache[board_id] = {}
                log.info(f"DEBUG CACHE: Создана новая запись для board_id={board_id}")
            
            self._questionnaires_cache[board_id][questionnaire_id] = data.copy()
            log.info(f"Данные анкеты {questionnaire_id} для доски {board_id} сохранены в кэше")
            
            # Проверяем что данные действительно сохранились
            saved_data = self._questionnaires_cache[board_id][questionnaire_id]
            saved_preloaded = saved_data.get('preloaded_options', {}) if saved_data else {}
            log.info(f"ПРОВЕРКА: Сохранённые preloaded_options размер: {len(saved_preloaded) if isinstance(saved_preloaded, dict) else 'НЕ DICT'}")
    

    async def clear_cache(self):
        """Очистить весь кэш."""
        async with self._cache_lock:
            self._questionnaires_cache.clear()
            self._board_settings_cache.clear()
            self._token_hash_cache.clear()
            self._token_cache_ttl.clear()
            self._last_updated = None
            log.info("Кэш полностью очищен")
    
    async def get_cache_stats(self) -> Dict[str, Any]:
        """
        Получить статистику кэша.
        
        Returns:
            Статистика кэша
        """
        async with self._cache_lock:
            total_questionnaires = sum(len(board_cache) for board_cache in self._questionnaires_cache.values())
            
            return {
                "last_updated": self._last_updated.isoformat() if self._last_updated else None,
                "boards_count": len(self._questionnaires_cache),
                "questionnaires_count": total_questionnaires,
                "board_settings_count": len(self._board_settings_cache),
                "card_timestamps_count": len(self._card_answers_timestamps),
                "boards": list(self._questionnaires_cache.keys()),
                "board_settings": list(self._board_settings_cache.keys())
            }
    
    async def get_all_board_ids(self) -> List[int]:
        """Получить все доступные board_id из кэша"""
        async with self._cache_lock:
            return list(self._board_settings_cache.keys())
    
    async def set_card_answers_timestamp(self, kaiten_card_id: int, last_updated: datetime):
        """Сохранить метку времени последнего изменения ответов по карточке."""
        async with self._cache_lock:
            self._card_answers_timestamps[kaiten_card_id] = last_updated
            log.debug(f"Метка времени для карточки {kaiten_card_id}: {last_updated}")
    
    async def get_card_answers_timestamp(self, kaiten_card_id: int) -> Optional[datetime]:
        """Получить метку времени последнего изменения ответов по карточке."""
        async with self._cache_lock:
            return self._card_answers_timestamps.get(kaiten_card_id)
    
    async def check_card_answers_freshness(self, kaiten_card_id: int, current_timestamp: datetime) -> bool:
        """
        Проверить актуальность ответов по карточке.
        
        Args:
            kaiten_card_id: ID карточки
            current_timestamp: Текущая метка времени из БД
            
        Returns:
            True если данные в кэше актуальные, False если нужно обновить
        """
        async with self._cache_lock:
            cached_timestamp = self._card_answers_timestamps.get(kaiten_card_id)
            
            if cached_timestamp is None:
                # Нет данных в кэше
                log.debug(f"Нет меток времени для карточки {kaiten_card_id}")
                return False
            
            # Сравниваем метки времени
            is_fresh = cached_timestamp >= current_timestamp
            
            if not is_fresh:
                log.debug(f"Карточка {kaiten_card_id} требует обновления: кэш={cached_timestamp}, БД={current_timestamp}")
            
            return is_fresh
    
    async def set_last_updated(self, timestamp: datetime):
        """Установить время последнего обновления кэша."""
        async with self._cache_lock:
            self._last_updated = timestamp
            log.info(f"Время последнего обновления кэша установлено: {timestamp}")
    
    async def get_all_questionnaires_for_board(self, board_id: int) -> Dict[int, Dict[str, Any]]:
        """
        Получить все анкеты для доски.
        
        Args:
            board_id: ID доски
            
        Returns:
            Словарь questionnaire_id -> данные анкеты
        """
        async with self._cache_lock:
            board_cache = self._questionnaires_cache.get(board_id, {})
            log.info(f"Для доски {board_id} найдено {len(board_cache)} анкет в кэше")
            return {qid: data.copy() for qid, data in board_cache.items()}

    # NEW BOARD-BASED METHODS
    async def set_board_settings(self, board_id: int, settings: Dict[str, Any]):
        """
        Сохранить настройки доски в кэш.
        
        Args:
            board_id: ID доски
            settings: Настройки доски
        """
        async with self._cache_lock:
            if not hasattr(self, '_board_settings_cache'):
                self._board_settings_cache = {}
            self._board_settings_cache[board_id] = settings.copy()
            log.info(f"Настройки доски {board_id} сохранены в кэше")
    
    async def get_board_settings(self, board_id: int) -> Optional[Dict[str, Any]]:
        """
        Получить настройки доски из кэша.
        
        Args:
            board_id: ID доски
            
        Returns:
            Настройки доски или None если не найдено
        """
        async with self._cache_lock:
            if not hasattr(self, '_board_settings_cache'):
                self._board_settings_cache = {}
            settings = self._board_settings_cache.get(board_id)
            
            if settings:
                log.info(f"Настройки доски {board_id} найдены в кэше")
                return settings.copy()
            else:
                log.warning(f"Настройки доски {board_id} не найдены в кэше")
                return None
    
    async def get_questionnaire_data_by_id(self, questionnaire_id: int) -> Optional[Dict[str, Any]]:
        """
        Получить данные анкеты по ID (для board-based архитектуры).
        
        Args:
            questionnaire_id: ID анкеты
            
        Returns:
            Данные анкеты или None если не найдено
        """
        async with self._cache_lock:
            # Ищем анкету во всех досках
            for board_id, board_cache in self._questionnaires_cache.items():
                if questionnaire_id in board_cache:
                    log.info(f"Анкета {questionnaire_id} найдена в кэше доски {board_id}")
                    return board_cache[questionnaire_id].copy()
            
            log.warning(f"Анкета {questionnaire_id} не найдена в кэше")
            return None
    
    # TOKEN AUTHENTICATION CACHE METHODS
    async def get_user_by_token_hash(self, token_hash: str) -> Optional[int]:
        """
        Получить user_id по хэшу токена из кэша.
        
        Args:
            token_hash: SHA256 хэш токена
            
        Returns:
            user_id если токен найден и не истёк, иначе None
        """
        from datetime import datetime
        
        async with self._cache_lock:
            # Проверяем наличие токена в кэше
            if token_hash not in self._token_hash_cache:
                log.debug(f"Токен {token_hash[:8]}... не найден в кэше")
                return None
            
            # Проверяем TTL
            expiration_time = self._token_cache_ttl.get(token_hash)
            if expiration_time and datetime.utcnow() > expiration_time:
                # Токен истёк - удаляем из кэша
                log.info(f"Токен {token_hash[:8]}... истёк, удаляем из кэша")
                del self._token_hash_cache[token_hash]
                del self._token_cache_ttl[token_hash]
                return None
            
            user_id = self._token_hash_cache[token_hash]
            log.debug(f"Токен {token_hash[:8]}... найден в кэше для user_id={user_id}")
            return user_id
    
    async def set_user_token_hash(self, token_hash: str, user_id: int, ttl_minutes: int = 5):
        """
        Сохранить хэш токена в кэш с TTL.
        
        Args:
            token_hash: SHA256 хэш токена
            user_id: ID пользователя
            ttl_minutes: Время жизни кэша в минутах (по умолчанию 5)
        """
        from datetime import datetime, timedelta
        
        async with self._cache_lock:
            self._token_hash_cache[token_hash] = user_id
            self._token_cache_ttl[token_hash] = datetime.utcnow() + timedelta(minutes=ttl_minutes)
            log.info(f"Токен {token_hash[:8]}... сохранён в кэше для user_id={user_id}, TTL={ttl_minutes} мин")
    
    async def invalidate_user_token(self, user_id: int):
        """
        Инвалидировать все токены пользователя из кэша.
        Используется при изменении токена или выходе пользователя.
        
        Args:
            user_id: ID пользователя
        """
        async with self._cache_lock:
            # Находим все токены пользователя
            tokens_to_remove = [
                token_hash for token_hash, uid in self._token_hash_cache.items()
                if uid == user_id
            ]
            
            # Удаляем токены из кэша
            for token_hash in tokens_to_remove:
                del self._token_hash_cache[token_hash]
                if token_hash in self._token_cache_ttl:
                    del self._token_cache_ttl[token_hash]
                log.info(f"Токен {token_hash[:8]}... удалён из кэша для user_id={user_id}")
            
            if tokens_to_remove:
                log.info(f"Инвалидировано {len(tokens_to_remove)} токенов для user_id={user_id}")
            else:
                log.debug(f"Нет токенов для инвалидации для user_id={user_id}")

# Глобальный экземпляр кэша
data_cache = DataCacheService()
