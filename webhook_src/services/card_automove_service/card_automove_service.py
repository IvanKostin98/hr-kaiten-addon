"""
Сервис автоматического перемещения карточек онбординга
на основе даты выхода сотрудника
"""

import asyncio
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from loguru import logger
from dateutil.relativedelta import relativedelta

from core.config import settings
from api.kaiten_client import KaitenClient
from handlers.card_data_parser import CardDataParser


class CardAutoMoveService:
    """Сервис автоматического перемещения карточек между колонками онбординга"""
    
    def __init__(self):
        self.kaiten_client = KaitenClient()
        
        # Маппинг колонок и условий перемещения
        # Формат: (source_column_id, target_column_id, threshold_type, threshold_value)
        # threshold_type: "days" для дней, "months" для месяцев
        # threshold_value: количество дней/месяцев
        self.move_rules = [
            # Pre-boarding → Первый день (если дата выхода >= сегодня)
            (
                settings.onboarding_column_preboarding_id,
                settings.onboarding_column_firstday_id,
                "days",
                0  # сегодня или позже
            ),
            # Первый день → Первая неделя (если дата выхода >= вчера)
            (
                settings.onboarding_column_firstday_id,
                settings.onboarding_column_firstweek_id,
                "days",
                1  # вчера или позже (прошло >= 1 день)
            ),
            # Первая неделя → Первый месяц (если дата выхода >= 7 дней назад)
            (
                settings.onboarding_column_firstweek_id,
                settings.onboarding_column_firstmonth_id,
                "days",
                7  # прошло >= 7 дней
            ),
            # Первый месяц → Второй месяц (если прошел 1 месяц)
            (
                settings.onboarding_column_firstmonth_id,
                settings.onboarding_column_secondmonth_id,
                "months",
                1  # прошел >= 1 месяц
            ),
            # Второй месяц - не перемещаем дальше
        ]
        
        # Интервал проверки в минутах
        self.check_interval_minutes = settings.card_automove_refresh_time
    
    async def get_cards_in_column(self, column_id: str) -> List[Dict[str, Any]]:
        """Получить все активные (не архивные) карточки из указанной колонки"""
        try:
            endpoint = "/cards"
            params = {
                "column_id": column_id,
                "additional_card_fields": "description",
                "limit": 100
            }
            
            cards_data = await self.kaiten_client._make_request("GET", endpoint, params=params)
            
            if cards_data:
                # Фильтруем архивные карточки (исключаем только archived)
                active_cards = [
                    card for card in cards_data 
                    if not card.get("archived", False)
                ]
                
                archived_count = len(cards_data) - len(active_cards)
                if archived_count > 0:
                    logger.debug(f"📦 Исключено {archived_count} архивных карточек из колонки {column_id}")
                
                logger.debug(f"✅ Найдено {len(active_cards)} активных карточек в колонке {column_id}")
                return active_cards
            else:
                return []
                
        except Exception as e:
            logger.error(f"❌ Ошибка получения карточек из колонки {column_id}: {e}")
            return []
    
    def parse_start_date(self, card_description: str) -> Optional[datetime]:
        """Парсит дату выхода из описания карточки"""
        try:
            parsed_data = CardDataParser.parse_card_description(card_description)
            start_date_str = CardDataParser.get_field(parsed_data, "start_date")
            
            if not start_date_str:
                return None
            
            # Парсим дату в формате YYYY-MM-DD
            start_date = datetime.strptime(start_date_str, "%Y-%m-%d")
            return start_date
            
        except ValueError as e:
            logger.debug(f"⚠️ Неверный формат даты '{start_date_str}': {e}")
            return None
        except Exception as e:
            logger.error(f"❌ Ошибка парсинга даты выхода: {e}")
            return None
    
    def should_move_card(self, start_date: datetime, threshold_type: str, threshold_value: int) -> bool:
        """
        Проверяет, нужно ли перемещать карточку
        
        Args:
            start_date: Дата выхода сотрудника
            threshold_type: Тип порога - "days" или "months"
            threshold_value: Значение порога (количество дней или месяцев)
            
        Returns:
            True если карточку нужно переместить
        """
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        start_date_normalized = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
        
        if threshold_type == "days":
            # Для дней: проверяем, прошло ли достаточно дней
            threshold_date = today - timedelta(days=threshold_value)
            return start_date_normalized <= threshold_date
        elif threshold_type == "months":
            # Для месяцев: проверяем, прошел ли месяц (используем relativedelta для корректного расчета)
            # Вычисляем дату, когда должен пройти месяц
            threshold_date = start_date_normalized + relativedelta(months=threshold_value)
            # Перемещаем если сегодня >= дата выхода + N месяцев
            return today >= threshold_date
        else:
            logger.warning(f"⚠️ Неизвестный тип порога: {threshold_type}")
            return False
    
    async def move_card(self, card_id: str, target_column_id: str, card_title: str) -> bool:
        """Перемещает карточку в целевую колонку"""
        try:
            update_data = {
                "column_id": int(target_column_id),
                "notify": False  # Не отправляем уведомления при автоматическом перемещении
            }
            
            result = await self.kaiten_client.update_card(str(card_id), update_data)
            
            if result:
                logger.info(f"✅ Карточка '{card_title}' (ID: {card_id}) перемещена в колонку {target_column_id}")
                return True
            else:
                logger.error(f"❌ Ошибка перемещения карточки {card_id}")
                return False
                
        except Exception as e:
            logger.error(f"❌ Ошибка перемещения карточки {card_id}: {e}")
            return False
    
    async def process_column(self, source_column_id: str, target_column_id: str, threshold_type: str, threshold_value: int) -> int:
        """
        Обрабатывает карточки в исходной колонке и перемещает их при необходимости
        
        Returns:
            Количество перемещенных карточек
        """
        moved_count = 0
        
        # Получаем все карточки из исходной колонки
        cards = await self.get_cards_in_column(source_column_id)
        
        if not cards:
            logger.debug(f"📊 В колонке {source_column_id} нет карточек")
            return 0
        
        logger.info(f"🔍 Проверка {len(cards)} карточек в колонке {source_column_id}")
        
        for card in cards:
            card_id = card.get("id")
            card_title = card.get("title", "Без названия")
            card_description = card.get("description", "")
            
            if not card_description:
                logger.debug(f"⏭️ Карточка '{card_title}' (ID: {card_id}) без описания, пропускаем")
                continue
            
            # Парсим дату выхода
            start_date = self.parse_start_date(card_description)
            
            if not start_date:
                logger.debug(f"⏭️ Карточка '{card_title}' (ID: {card_id}) без даты выхода, пропускаем")
                continue
            
            # Проверяем, нужно ли перемещать
            if self.should_move_card(start_date, threshold_type, threshold_value):
                threshold_str = f"{threshold_value} {threshold_type}"
                logger.info(
                    f"📅 Карточка '{card_title}' (ID: {card_id}): "
                    f"дата выхода {start_date.strftime('%d.%m.%Y')}, "
                    f"порог {threshold_str} - перемещаем"
                )
                
                # Перемещаем карточку
                if await self.move_card(card_id, target_column_id, card_title):
                    moved_count += 1
            else:
                threshold_str = f"{threshold_value} {threshold_type}"
                logger.debug(
                    f"⏭️ Карточка '{card_title}' (ID: {card_id}): "
                    f"дата выхода {start_date.strftime('%d.%m.%Y')}, "
                    f"порог {threshold_str} - не перемещаем"
                )
        
        return moved_count
    
    async def process_all_columns(self) -> Dict[str, int]:
        """
        Обрабатывает все колонки онбординга согласно правилам перемещения
        
        Returns:
            Словарь с количеством перемещенных карточек по каждой колонке
        """
        results = {}
        total_moved = 0
        
        logger.info("🚀 Начало проверки карточек онбординга")
        
        for source_column_id, target_column_id, threshold_type, threshold_value in self.move_rules:
            if not source_column_id or not target_column_id:
                logger.warning(f"⚠️ Пропуск правила: source={source_column_id}, target={target_column_id}")
                continue
            
            column_key = f"{source_column_id}→{target_column_id}"
            moved = await self.process_column(source_column_id, target_column_id, threshold_type, threshold_value)
            results[column_key] = moved
            total_moved += moved
            
            # Небольшая задержка между обработкой колонок
            await asyncio.sleep(1)
        
        logger.info(f"✅ Проверка завершена. Всего перемещено карточек: {total_moved}")
        return results
    
    async def start_monitoring(self):
        """Запускает периодический мониторинг и перемещение карточек"""
        logger.info("🚀 Запуск Card AutoMove Service")
        logger.info(f"⏰ Интервал проверки: {self.check_interval_minutes} минут (10 раз в день)")
        
        while True:
            try:
                await self.process_all_columns()
                
                # Ждем до следующей проверки
                logger.info(f"⏳ Следующая проверка через {self.check_interval_minutes} минут")
                await asyncio.sleep(self.check_interval_minutes * 60)
                
            except KeyboardInterrupt:
                logger.info("🛑 Остановка сервиса по запросу пользователя")
                break
            except Exception as e:
                logger.error(f"❌ Критическая ошибка в цикле мониторинга: {e}")
                logger.exception(e)
                # Ждем перед повторной попыткой
                await asyncio.sleep(60)
