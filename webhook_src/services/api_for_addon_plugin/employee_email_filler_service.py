"""
Сервис автоматического заполнения поля "Эл. почта новичка" в карточках онбординга
"""

import asyncio
import re
from typing import Dict, Optional, List, Set
from loguru import logger
import pandas as pd

from core.config import settings
from api.kaiten_client import KaitenClient
from handlers.card_data_parser import CardDataParser
from services.api_for_addon_plugin.addon_plugin_client import AddonPluginClient
from bd.query import QueryPG
from bd.connection import ConnectionPG_methods


class EmployeeEmailFillerService:
    """Сервис для проверки и заполнения email новичка в карточках онбординга"""
    
    # Текст вопроса в анкете
    QUESTION_TEXT = "Эл. почта новичка"
    
    def __init__(self):
        self.kaiten_client = KaitenClient()
        self.addon_client = AddonPluginClient()
        self.board_id = settings.trigger_board_onboarding_id
        self.check_interval_minutes = settings.api_for_addon_check_interval_time
        self.query_pg = QueryPG()
        
        # Кэш для question_num (чтобы не запрашивать каждый раз)
        self._question_num_cache: Dict[int, Optional[int]] = {}
    
    async def _get_question_num_for_board(self, board_id: int) -> Optional[int]:
        """
        Получить question_num для поля "Эл. почта новичка" для доски
        
        Args:
            board_id: ID доски
            
        Returns:
            question_num или None если не найден
        """
        # Проверяем кэш
        if board_id in self._question_num_cache:
            cached_value = self._question_num_cache[board_id]
            if cached_value is not None:
                return cached_value
        
        try:
            # Пробуем найти через bundle/complete (более надежный способ)
            question_num = await self.addon_client.find_question_num_by_text_from_board(
                board_id,
                self.QUESTION_TEXT
            )
            
            if question_num:
                # Сохраняем в кэш только если успешно нашли
                self._question_num_cache[board_id] = question_num
                return question_num
            
            # Fallback: пробуем через questionnaire_id
            questionnaire_id = await self.addon_client.get_board_questionnaire_id(board_id)
            if questionnaire_id:
                question_num = await self.addon_client.find_question_num_by_text(
                    questionnaire_id,
                    self.QUESTION_TEXT
                )
                if question_num:
                    self._question_num_cache[board_id] = question_num
                    return question_num
            
            logger.error(f"❌ Не найден question_num для '{self.QUESTION_TEXT}' в доске {board_id}")
            self._question_num_cache[board_id] = None
            return None
                
        except Exception as e:
            logger.error(f"❌ Ошибка подключения к addon_plugin: {e}")
            self._question_num_cache[board_id] = None
            return None
    
    def _normalize_fio_words(self, fio: str) -> Set[str]:
        """
        Нормализовать ФИО: разбить на слова, привести к нижнему регистру, убрать пустые
        
        Args:
            fio: ФИО строка
            
        Returns:
            Множество нормализованных слов
        """
        if not fio:
            return set()
        
        # Разбиваем на слова, убираем лишние пробелы и знаки препинания
        words = re.findall(r'\b\w+\b', fio.lower())
        # Убираем пустые строки и возвращаем множество
        return {w for w in words if w}
    
    def _fio_words_match(self, fio1: str, fio2: str) -> bool:
        """
        Проверить, совпадают ли ФИО по словам (без учета порядка)
        
        Args:
            fio1: Первое ФИО
            fio2: Второе ФИО
            
        Returns:
            True если все слова из обоих ФИО совпадают
        """
        words1 = self._normalize_fio_words(fio1)
        words2 = self._normalize_fio_words(fio2)
        
        # Если одно из множеств пустое - не совпадают
        if not words1 or not words2:
            return False
        
        # Все слова должны совпадать (множества равны)
        return words1 == words2
    
    def _manager_contains_fio(self, manager_string: str, manager_fio: str) -> bool:
        """
        Проверить, содержит ли строка manager все слова ФИО руководителя
        
        Args:
            manager_string: Строка типа "CN=Иванов Иван Иванович,OU=..."
            manager_fio: ФИО руководителя из карточки
            
        Returns:
            True если все слова ФИО найдены в строке manager
        """
        if not manager_string or not manager_fio:
            return False
        
        # Нормализуем ФИО руководителя
        fio_words = self._normalize_fio_words(manager_fio)
        if not fio_words:
            return False
        
        # Приводим строку manager к нижнему регистру для поиска
        manager_lower = manager_string.lower()
        
        # Проверяем, что все слова ФИО присутствуют в строке manager
        return all(word in manager_lower for word in fio_words)
    
    async def _find_employee_email_in_db(self, candidate_fio: str, manager_fio: Optional[str] = None) -> Optional[str]:
        """
        Найти email сотрудника в базе данных по ФИО кандидата и ФИО руководителя
        
        Логика поиска:
        1. Сначала ищем по name (ФИО кандидата) + manager (ФИО руководителя в строке)
        2. Если не найдено, ищем только по name (ФИО кандидата)
        3. Если и так не найдено, возвращаем None
        
        Args:
            candidate_fio: ФИО кандидата из карточки
            manager_fio: ФИО руководителя из карточки (опционально)
            
        Returns:
            Email адрес или None если не найден
        """
        if not candidate_fio:
            logger.warning("⚠️ ФИО кандидата не указано, поиск в БД невозможен")
            return None
        
        try:
            # Получаем данные из БД
            df = await ConnectionPG_methods.PG_dql(self.query_pg.query_employees_emails)
            
            if df.empty:
                logger.warning("⚠️ База данных не вернула результатов")
                return None
            
            # Вариант 1: Поиск по name + manager (если manager_fio указан)
            if manager_fio:
                for _, row in df.iterrows():
                    db_name = str(row.get('name', '')).strip()
                    db_manager = str(row.get('manager', '')).strip()
                    db_mail = str(row.get('mail', '')).strip()
                    
                    # Проверяем совпадение ФИО кандидата
                    if not self._fio_words_match(candidate_fio, db_name):
                        continue
                    
                    # Проверяем вхождение ФИО руководителя в строку manager
                    if not self._manager_contains_fio(db_manager, manager_fio):
                        continue
                    
                    # Найдено совпадение по name + manager
                    if db_mail and CardDataParser.validate_email(db_mail):
                        logger.info(f"✅ Найден email по name+manager: {db_mail} (кандидат: {candidate_fio}, руководитель: {manager_fio})")
                        return db_mail
            
            # Вариант 2: Поиск только по name (если не нашли по name+manager или manager_fio не указан)
            for _, row in df.iterrows():
                db_name = str(row.get('name', '')).strip()
                db_mail = str(row.get('mail', '')).strip()
                
                # Проверяем совпадение ФИО кандидата
                if self._fio_words_match(candidate_fio, db_name):
                    if db_mail and CardDataParser.validate_email(db_mail):
                        logger.info(f"✅ Найден email по name: {db_mail} (кандидат: {candidate_fio})")
                        return db_mail
            
            logger.warning(f"⚠️ Email не найден в БД для кандидата: {candidate_fio}" + (f", руководитель: {manager_fio}" if manager_fio else ""))
            return None
            
        except Exception as e:
            logger.error(f"❌ Ошибка поиска email в БД: {e}")
            logger.exception(e)
            return None
    
    def _is_email_empty(self, email: str) -> bool:
        """
        Проверить, является ли email пустым или невалидным
        
        Args:
            email: Email адрес
            
        Returns:
            True если email пустой или невалидный
        """
        if not email:
            return True
        
        email = email.strip().lower()
        if not email:
            return True
        
        # Обрабатываем значения типа "еще нет", "нет", "не указано" и т.д.
        empty_values = ["еще нет", "нет", "не указано", "не заполнено", "пусто", "n/a", "na"]
        if email in empty_values:
            return True
        
        # Проверяем валидность email
        if not CardDataParser.validate_email(email):
            return True
        
        return False
    
    async def _process_card(self, card: Dict) -> bool:
        """
        Обработать одну карточку: проверить и заполнить email если нужно
        
        Args:
            card: Данные карточки из Kaiten API
            
        Returns:
            True если карточка обработана (заполнена), False если пропущена (email не найден в БД)
        """
        card_id = card.get("id")
        card_title = card.get("title", "Без названия")
        description = card.get("description", "")
        
        if not card_id:
            logger.warning(f"⚠️ Карточка без ID пропущена")
            return False
        
        logger.debug(f"🔍 Обработка карточки {card_id}: {card_title}")
        
        # Парсим данные карточки для получения ФИО
        parsed_data = CardDataParser.parse_card_description(description)
        candidate_fio = CardDataParser.get_field(parsed_data, "candidate_name", "")
        manager_fio = CardDataParser.get_field(parsed_data, "manager_name", "")
        
        if not candidate_fio:
            logger.warning(f"⚠️ Карточка {card_id}: ФИО кандидата не найдено, пропускаем")
            return False
        
        # Ищем email в БД
        employee_email = await self._find_employee_email_in_db(candidate_fio, manager_fio if manager_fio else None)
        
        if not employee_email:
            logger.warning(f"⚠️ Карточка {card_id}: email не найден в БД, пропускаем")
            return False
        
        logger.info(f"📝 Карточка {card_id} ({card_title}): заполняем email {employee_email}")
        
        # Получаем question_num для доски
        question_num = await self._get_question_num_for_board(self.board_id)
        if not question_num:
            logger.error(f"❌ Не удалось найти question_num для поля '{self.QUESTION_TEXT}' в доске {self.board_id}")
            return False
        
        # Сохраняем ответ через addon_plugin API
        success = await self.addon_client.save_questionnaire_answer(
            card_id=card_id,
            board_id=self.board_id,
            question_num=question_num,
            answer_value=employee_email,
            kaiten_user_id=1,  # Системный пользователь
            current_step=1
        )
        
        if success:
            logger.info(f"✅ Email {employee_email} успешно заполнен для карточки {card_id}")
            return True
        else:
            logger.error(f"❌ Не удалось заполнить email для карточки {card_id}")
            return False
    
    def _get_onboarding_columns(self) -> List[str]:
        """
        Получить список ID колонок онбординга для проверки
        
        Returns:
            Список ID колонок
        """
        columns = []
        if settings.onboarding_column_preboarding_id:
            columns.append(settings.onboarding_column_preboarding_id)
        if settings.onboarding_column_firstday_id:
            columns.append(settings.onboarding_column_firstday_id)
        if settings.onboarding_column_firstweek_id:
            columns.append(settings.onboarding_column_firstweek_id)
        if settings.onboarding_column_firstmonth_id:
            columns.append(settings.onboarding_column_firstmonth_id)
        if settings.onboarding_column_secondmonth_id:
            columns.append(settings.onboarding_column_secondmonth_id)
        if settings.onboarding_column_passed_id:
            columns.append(settings.onboarding_column_passed_id)
        if settings.onboarding_column_notpassed_id:
            columns.append(settings.onboarding_column_notpassed_id)
        return columns
    
    async def check_and_fill_emails(self) -> Dict[str, int]:
        """
        Проверить все карточки в колонках онбординга и заполнить пустые email
        
        Returns:
            Словарь со статистикой: {"checked": int, "filled": int, "skipped": int}
        """
        if not self.board_id:
            logger.error("❌ TRIGGER_BOARD_ONBOARDING_ID не установлен")
            return {"checked": 0, "filled": 0, "skipped": 0, "errors": 0}
        
        # Получаем список колонок для проверки
        columns = self._get_onboarding_columns()
        if not columns:
            logger.warning("⚠️ Не найдено колонок онбординга для проверки")
            return {"checked": 0, "filled": 0, "skipped": 0, "errors": 0}
        
        logger.info(f"🔍 Начинаем проверку карточек в {len(columns)} колонках онбординга")
        
        # Собираем все карточки из всех колонок
        all_cards = []
        for column_id in columns:
            cards = await self.kaiten_client.get_cards_in_column(column_id, limit=200)
            if cards:
                all_cards.extend(cards)
                logger.debug(f"📋 Колонка {column_id}: найдено {len(cards)} карточек")
        
        if not all_cards:
            logger.warning(f"⚠️ Не найдено карточек в колонках онбординга")
            return {"checked": 0, "filled": 0, "skipped": 0, "errors": 0}
        
        logger.info(f"📋 Всего найдено {len(all_cards)} карточек для проверки")
        
        stats = {
            "checked": 0,
            "filled": 0,
            "skipped": 0,
            "errors": 0
        }
        
        # Обрабатываем каждую карточку
        for card in all_cards:
            try:
                stats["checked"] += 1
                
                # Проверяем email до обработки
                parsed_data = CardDataParser.parse_card_description(card.get("description", ""))
                employee_email = CardDataParser.get_field(parsed_data, "employee_email", "")
                
                # Проверяем: если поле отсутствует в parsed_data или пустое - нужно заполнить
                if "employee_email" not in parsed_data:
                    # Поле отсутствует в таблице - нужно добавить через addon_plugin
                    logger.info(f"📝 Карточка {card.get('id')}: поле 'Эл. почта новичка' отсутствует в таблице, добавляем через addon_plugin")
                    result = await self._process_card(card)
                elif self._is_email_empty(employee_email):
                    # Поле есть, но пустое или невалидное - заполняем через addon_plugin
                    logger.info(f"📝 Карточка {card.get('id')}: поле 'Эл. почта новичка' пустое или невалидное ('{employee_email}'), заполняем")
                    result = await self._process_card(card)
                else:
                    # Email уже заполнен валидным значением, пропускаем
                    stats["skipped"] += 1
                    logger.debug(f"⏭️ Карточка {card.get('id')} пропущена (email уже заполнен: {employee_email})")
                    continue
                
                if result:
                    stats["filled"] += 1
                else:
                    stats["errors"] += 1
                
                # Небольшая задержка между запросами чтобы не перегружать API
                await asyncio.sleep(0.5)
                
            except Exception as e:
                logger.error(f"❌ Ошибка обработки карточки {card.get('id')}: {e}")
                stats["errors"] += 1
        
        logger.info(
            f"✅ Проверка завершена: проверено={stats['checked']}, "
            f"заполнено={stats['filled']}, пропущено={stats['skipped']}, ошибок={stats['errors']}"
        )
        
        return stats
    
    async def start_monitoring(self):
        """Запустить мониторинг с интервалом проверки"""
        logger.info(f"🚀 Запуск EmployeeEmailFillerService")
        logger.info(f"   • Доска: {self.board_id}")
        logger.info(f"   • Интервал проверки: {self.check_interval_minutes} минут")
        logger.info(f"   • Поиск email: из БД по ФИО кандидата и руководителя")
        logger.info(f"   • Addon Plugin URL: {self.addon_client.base_url}")
        
        while True:
            try:
                await self.check_and_fill_emails()
            except Exception as e:
                logger.error(f"❌ Ошибка в цикле проверки: {e}")
                logger.exception(e)
            
            # Ждем перед следующей проверкой
            wait_seconds = self.check_interval_minutes * 60
            logger.info(f"⏳ Следующая проверка через {self.check_interval_minutes} минут")
            await asyncio.sleep(wait_seconds)
