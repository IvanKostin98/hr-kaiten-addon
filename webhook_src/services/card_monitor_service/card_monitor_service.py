import asyncio
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
from loguru import logger

from core.config import settings
from api.kaiten_client import KaitenClient
from emails.email_actions import OfferEmailAction
from emails.yandex_email_client import YandexDraftClient, YandexSendClient
from handlers.card_data_parser import CardDataParser
from services.alert_system import AlertContext


class CardMonitorService:
    def __init__(self):
        self.kaiten_client = KaitenClient()
        self.draft_client = YandexDraftClient()
        self.send_client = YandexSendClient()
        self.offer_emails = OfferEmailAction(self.draft_client, self.send_client)
        self.target_column_id = settings.preboarding_column_offerunderapproval_id
        self.check_interval_hours = 24
        self.stale_threshold_days = 5

        # Используем пользователя "MONITOR"
        self.monitor_user_id = "MONITOR"
        if self.monitor_user_id not in settings.user_mapping:
            logger.warning(f"⚠️ Нет пользователя MONITOR в настройках!")
            # Используем первого пользователя как fallback
            if settings.user_mapping:
                self.monitor_user_id = list(settings.user_mapping.keys())[0]
                logger.info(f"📧 Будет использован пользователь: {self.monitor_user_id}")
            else:
                logger.error("❌ Нет пользователей в настройках!")
    
    async def get_cards_in_column(self) -> List[Dict[str, Any]]:
        """Получить все карточки из колонки через общий endpoint /cards"""
        try:
            # Используем общий endpoint для списка карточек с фильтром по column_id
            endpoint = "/cards"
            
            # Параметры запроса: фильтруем по ID колонки и запрашиваем описание
            params = {
                "column_id": self.target_column_id,
                "additional_card_fields": "description",  # Чтобы получить description
                "limit": 100  # Максимум за один запрос
            }
            
            logger.info(f"🔍 Запрос карточек из колонки {self.target_column_id} через /cards")
            
            # Делаем запрос
            cards_data = await self.kaiten_client._make_request("GET", endpoint, params=params)
            
            if cards_data:
                # Фильтруем архивные карточки (как в card_automove_service)
                active_cards = [
                    card for card in cards_data
                    if not card.get("archived", False)
                ]
                archived_count = len(cards_data) - len(active_cards)

                logger.info(f"✅ Найдено карточек в колонке: {len(active_cards)}")
                if archived_count > 0:
                    logger.debug(
                        f"📦 Исключено {archived_count} архивных карточек из колонки {self.target_column_id}"
                    )

                # Логируем найденные карточки
                for i, card in enumerate(active_cards[:5]):
                    card_title = card.get('title', 'Без названия')
                    card_id = card.get('id', 'N/A')
                    last_moved = card.get('last_moved_at', 'N/A')
                    logger.info(f"   {i+1}. {card_title} (ID: {card_id}) - last_moved: {last_moved}")
                
                return active_cards
            else:
                logger.info("📊 В колонке нет карточек")
                return []
                    
        except Exception as e:
            logger.error(f"❌ Ошибка получения карточек через /cards: {e}")
            return []
    
    async def check_card_last_move(self, card: Dict[str, Any]) -> Optional[datetime]:
        try:
            last_moved_at = card.get("last_moved_at")
            if not last_moved_at:
                return None
            
            # Парсим как aware, но убираем часовой пояс (делаем naive)
            aware_date = datetime.fromisoformat(last_moved_at.replace('Z', '+00:00'))
            naive_date = aware_date.replace(tzinfo=None)  # Убираем часовой пояс
            
            return naive_date
            
        except Exception as e:
            logger.error(f"❌ Ошибка парсинга last_moved_at: {e}")
            return None
    
    async def process_stale_card(self, card: Dict[str, Any]) -> bool:
        """Обработать старую карточку"""
        try:
            card_id = card.get("id", "")
            card_title = card.get("title", "Без названия")
            
            # Получаем детали карточки для парсинга
            card_details = await self.kaiten_client.get_card(str(card_id))
            if not card_details:
                return False
            
            # Получаем данные для формирования правильной ссылки
            space_id = settings.source_space_id
            board_id = card_details.get("board_id") or settings.trigger_board_preboarding_id
            
            # Формируем ПРАВИЛЬНУЮ ссылку
            kaiten_web_base = settings.kaiten_base_url.replace("/api/latest", "").rstrip("/")
            if space_id and board_id:
                kaiten_card_url = f"{kaiten_web_base}/space/{space_id}/boards/card/{card_id}"
            else:
                kaiten_card_url = f"{kaiten_web_base}/card/{card_id}"
            
            card_description = card_details.get("description", "")
            if not card_description:
                return False
            
            parsed_data = CardDataParser.parse_card_description(card_description)
            
            candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Кандидат")
            position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
            recruiter_email = CardDataParser.get_email_list(parsed_data, "recruiter_email")
            hrbp_email = CardDataParser.get_email_list(parsed_data, "hrbp_email")
            
            recipients = []
            if recruiter_email:
                recipients.extend(recruiter_email)
            if hrbp_email:
                recipients.extend(hrbp_email)
            
            if not recipients:
                return False
            
            template_vars = {
                "candidate_name": candidate_name,
                "position": position,
                "card_title": card_title,
                "kaiten_card_url": kaiten_card_url,  # Теперь правильная ссылка
                "days_in_column": str(self.stale_threshold_days)
            }
            
            logger.info(f"📧 Отправка уведомления для карточки {card_id}")
            logger.info(f"   🔗 Ссылка: {kaiten_card_url}")
            logger.info(f"   📨 Кому: {', '.join(recipients)}")
            
            success = await self.offer_emails.send_email(
                kaiten_user_id=self.monitor_user_id,
                to_emails=recipients,
                template_name="monitoring/stale_offer_approval.html",
                template_vars=template_vars,
                is_html=True
            )

            if success:
                logger.info(f"✅ Уведомление отправлено")
            else:
                logger.error(f"❌ Ошибка отправки")
                await self.offer_emails.alert_service.send_alert(
                    kaiten_user_id=self.monitor_user_id,
                    title="Письмо мониторинга не отправлено",
                    human_message="Не удалось отправить напоминание о зависшей карточке (оффер на согласовании). Проверьте почту и шаблон.",
                    context=AlertContext(
                        service="card-monitor",
                        operation="send_email",
                        kaiten_card_id=str(card_id),
                        extra={"template": "stale_offer_approval", "to": recipients},
                    ),
                )
            return success

        except Exception as e:
            logger.error(f"❌ Ошибка обработки карточки: {e}")
            await self.offer_emails.alert_service.send_alert(
                kaiten_user_id=self.monitor_user_id,
                title="Ошибка мониторинга карточки",
                human_message="При обработке зависшей карточки (отправка напоминания) произошла ошибка.",
                exc=e,
                context=AlertContext(
                    service="card-monitor",
                    operation="process_stale_card",
                    kaiten_card_id=str(card.get("id", "")),
                    extra={"card_title": card.get("title", "")},
                ),
            )
            return False
    
    async def run_daily_check(self):
        logger.info(f"🔄 Проверка карточек в колонке")
        
        try:
            cards = await self.get_cards_in_column()
            
            if not cards:
                logger.info("✅ Нет карточек для проверки")
                return
            
            logger.info(f"📊 Найдено карточек для проверки: {len(cards)}")
            
            stale_cards_count = 0
            for card in cards:
                card_id = card.get("id")
                card_title = card.get("title", "Без названия")
                last_moved_at = card.get("last_moved_at")
                
                logger.debug(f"🔍 Карточка: {card_title} (ID: {card_id})")
                logger.debug(f"   • last_moved_at из ответа: {last_moved_at}")
                
                last_move_date = await self.check_card_last_move(card)
                
                if not last_move_date:
                    logger.warning(f"⚠️ Нет даты перемещения для {card_id}")
                    continue
                
                days_in_column = (datetime.now() - last_move_date).days
                
                logger.info(f"   📅 Карточка '{card_title}': {days_in_column} дней в колонке")
                
                if days_in_column >= self.stale_threshold_days:
                    logger.warning(f"⚠️ Карточка '{card_title}' в колонке {days_in_column} дней! (порог: {self.stale_threshold_days})")
                    
                    await self.process_stale_card(card)
                    stale_cards_count += 1
            
            logger.info(f"📊 Проверка завершена. Старых: {stale_cards_count}/{len(cards)}")
            
        except Exception as e:
            logger.error(f"❌ Ошибка при проверке: {e}")
    
    async def start_monitoring(self):
        logger.info(f"🚀 Мониторинг запущен")
        logger.info(f"📋 Колонка: {self.target_column_id}")
        logger.info(f"⏰ Интервал: каждые {self.check_interval_hours} часов")
        
        while True:
            try:
                await self.run_daily_check()
                logger.info(f"⏳ Следующая проверка через {self.check_interval_hours} часов")
                await asyncio.sleep(self.check_interval_hours * 3600)
                
            except KeyboardInterrupt:
                logger.info("🛑 Остановка")
                break
            except Exception as e:
                logger.error(f"❌ Ошибка: {e}")
                await asyncio.sleep(3600)