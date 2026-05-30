from typing import Dict, Any, Optional
from datetime import datetime, timedelta
from loguru import logger

from core.config import settings
from api.kaiten_client import KaitenClient
from emails.yandex_email_client import YandexDraftClient, YandexSendClient
from emails.email_actions import OfferEmailAction
from handlers.base_handler import BaseHandler
from handlers.card_data_parser import CardDataParser
from handlers.location_resolver import (
    LOCATION_MOSCOW,
    LOCATION_OMSK,
    LOCATION_PLANT_A,
    LOCATION_PLANT_B,
    LOCATION_REMOTE,
    resolve_location_type,
)
from services.calendar.yandex_calendar_client import YandexCalendarClient
from services.alert_system import KaitenWebhookAlerts


class PreboardingCardMoveHandler(BaseHandler):
    """Обработчик перемещения карточек в борде Прибординга"""

    def __init__(self, kaiten_client: KaitenClient):
        super().__init__(kaiten_client)
        self.board_id = settings.trigger_board_preboarding_id
        self.draft_client = YandexDraftClient()
        self.send_client = YandexSendClient()
        self.offer_emails = OfferEmailAction(self.draft_client, self.send_client)
        self.calendar_client = YandexCalendarClient()
        self.alert_service = KaitenWebhookAlerts(self.send_client)

    async def handle(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Обработчик перемещения карточки прибординга"""
        data = payload.get("data", {})
        changes = data.get("changes", {})
        
        if "column_id" not in changes:
            return None
        
        # НОВОЕ: больше не проверяем board_id здесь
        
        new_column = str(changes.get("column_id"))
        author_data = data.get("author", {})
        author_user_id = str(author_data.get("id"))
        user_id = self._resolve_sender_user_id(payload, author_user_id)
        if not user_id:
            old_data = data.get("old", {})
            card_id = str(old_data.get("id", ""))
            parsed = CardDataParser.parse_card_description(old_data.get("description", ""))
            candidate_name = CardDataParser.get_field(parsed, "candidate_name", "Кандидат")
            recruiter_emails = CardDataParser.get_email_list(parsed, "recruiter_email")
            await self.alert_service.alert_action_failed(
                kaiten_user_id=settings.alert_sender_user_id,
                card_id=card_id,
                candidate_name=candidate_name,
                action_description="определение отправителя письма (автор/рекрутер не найдены в USER_MAPPING)",
                column_name="Перемещение карточки",
                recruiter_emails=recruiter_emails,
            )
            logger.error("❌ Прерываем обработку: отправитель письма не определён")
            return {
                "status": "sender_resolution_failed",
                "card_id": card_id,
                "actions": ["sender_resolution_failed"],
            }

        logger.info(f"🎯 Обработка прибординга, новая колонка: {new_column}")
        
        if new_column == settings.preboarding_column_offerunderapproval_id:
            return await self._handle_approval_email_create(payload, user_id)
        
        elif new_column == settings.preboarding_column_offersent_id:
            return await self._handle_offer_sent(payload, user_id)
        
        elif new_column == settings.preboarding_column_offeraccepted_id:
            return await self._handle_offer_accepted(payload, user_id)
        
        elif new_column == settings.preboarding_column_offernotaccepted_id:
            return await self._handle_offer_declined(payload, user_id)
        
        else:
            logger.debug(f"⏭️ Колонка {new_column} не обрабатывается")
        
        return None
    
    async def _handle_approval_email_create(self, payload: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Логика в колонке 'Оффер на согласовании'"""
        logger.info(f"🎯 Создание письма для согласования оффера")
        
        data = payload.get("data", {})
        card_data = data.get("old", {})
        
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        # Проверяем наличие структурированного описания
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id} не содержит структурированных данных")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id, str(card_id), "Согласование оффера",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        # Парсим данные из описания карточки
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        # Извлекаем нужные данные
        candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Кандидат")
        position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
        recruiter_name = CardDataParser.get_field(parsed_data, "recruiter_name", "HR менеджер")
        start_date_raw = CardDataParser.get_field(parsed_data, "start_date")
        
        # Конвертируем дату из YYYY-MM-DD в DD.MM.YYYY
        start_date = None
        if start_date_raw:
            try:
                date_obj = datetime.strptime(start_date_raw, "%Y-%m-%d")
                start_date = date_obj.strftime("%d.%m.%Y")
            except ValueError:
                logger.warning(f"⚠️ Неверный формат даты '{start_date_raw}', ожидается YYYY-MM-DD")
        
        # Если дата не указана, ставим через 2 недели
        if not start_date:
            start_date_obj = datetime.now() + timedelta(days=14)
            start_date = start_date_obj.strftime("%d.%m.%Y")
            logger.warning(f"⚠️ Дата выхода не указана, используем: {start_date}")
        
        # Email для согласования (руководитель, HRBP)
        approval_emails = CardDataParser.get_email_list(
            parsed_data, 
            "manager_email", 
            "hrbp_email"
        )
        
        # Если email для согласования не найдены — алерт и пропуск
        if not approval_emails:
            logger.warning(f"⚠️ Email для согласования не найдены в карточке {card_id}")
            await self.alert_service.alert_approval_emails_missing(
                user_id,
                str(card_id),
                candidate_name,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None

        # URL карточки в Кайтен
        kaiten_web_base = settings.kaiten_base_url.replace("/api/latest", "").rstrip("/")
        kaiten_card_url = f"{kaiten_web_base}/card/{card_id}"
        
        logger.info(f"📧 Отправка на согласование:")
        logger.info(f"   • Кандидат: {candidate_name}")
        logger.info(f"   • Должность: {position}")
        logger.info(f"   • Дата выхода: {start_date}")
        logger.info(f"   • Рекрутер: {recruiter_name}")
        logger.info(f"   • Согласующие: {', '.join(approval_emails)}")
        
        success = await self.offer_emails.create_approval_email(
            kaiten_user_id=user_id,
            to_emails=approval_emails,
            candidate_name=candidate_name,
            position=position,
            start_date=start_date,
            recruiter_name=recruiter_name,
            kaiten_card_url=kaiten_card_url
        )
        
        if success:
            return {"status": "approval_draft_created", "card_id": card_id}
        
        logger.error(f"❌ Ошибка создания черновика письма для согласования оффера")
        await self.alert_service.alert_action_failed(
            user_id,
            str(card_id),
            candidate_name,
            "создание черновика письма для согласования оффера",
            "Согласование оффера",
            CardDataParser.get_email_list(parsed_data, "recruiter_email"),
        )
        return None
    
    async def _handle_offer_sent(self, payload: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Логика в колонке 'Оффер отправлен'"""
        logger.info(f"🎯 Создание письма кандидату")
        
        data = payload.get("data", {})
        card_data = data.get("old", {})
        
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        # Проверяем наличие структурированного описания
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id} не содержит структурированных данных")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id, str(card_id), "Оффер отправлен",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        # Парсим данные из описания карточки
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        # Извлекаем нужные данные (в position в карточке уже может быть указан отдел)
        candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Кандидат")
        position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
        hr_name = CardDataParser.get_field(parsed_data, "recruiter_name", "HR менеджер")
        start_date_raw = CardDataParser.get_field(parsed_data, "start_date")
        
        # Дата выхода из карточки (если есть) — чтобы ограничить дедлайн по офферу
        start_date_obj = None
        if start_date_raw:
            try:
                # В карточке дата хранится в формате YYYY-MM-DD
                start_date_obj = datetime.strptime(start_date_raw, "%Y-%m-%d")
            except ValueError:
                logger.warning(f"⚠️ Неверный формат даты выхода '{start_date_raw}', ожидается YYYY-MM-DD")
        
        # Email кандидата (рабочий email)
        candidate_emails = CardDataParser.get_email_list(parsed_data, "candidate_email")
        if not candidate_emails:
            logger.warning(f"⚠️ Рабочий email кандидата не найден в карточке {card_id}")
            await self.alert_service.alert_employee_email_missing(
                user_id,
                str(card_id),
                candidate_name,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None

        logger.info(f"📧 Создание письма кандидату:")
        logger.info(f"   • Кандидат: {candidate_name}")
        logger.info(f"   • Должность: {position}")
        logger.info(f"   • Email: {', '.join(candidate_emails)}")
        logger.info(f"   • HR: {hr_name}")
        if start_date_obj:
            logger.info(f"   • Дата выхода (для дедлайна оффера): {start_date_obj.strftime('%d.%m.%Y')}")
        
        success = await self.offer_emails.create_offer_email(
            kaiten_user_id=user_id,
            to_emails=candidate_emails,
            candidate_name=candidate_name,
            position=position,
            hr_name=hr_name,
            start_date_obj=start_date_obj
        )
        
        if success:
            return {"status": "draft_created", "card_id": card_id}
        
        logger.error(f"❌ Ошибка создания черновика письма с оффером кандидату")
        await self.alert_service.alert_action_failed(
            user_id,
            str(card_id),
            candidate_name,
            "создание черновика письма с оффером кандидату",
            "Оффер отправлен",
            CardDataParser.get_email_list(parsed_data, "recruiter_email"),
        )
        return None
    
    async def _handle_offer_accepted(self, payload: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Логика в колонке 'Кандидат принял оффер'"""
        logger.info(f"🎉 Обработка принятия оффера кандидатом")
        
        data = payload.get("data", {})
        card_data = data.get("old", {})
        
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        # Проверяем наличие структурированного описания
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id} не содержит структурированных данных")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id, str(card_id), "Оффер принят",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        # Парсим данные из описания карточки
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        # Извлекаем нужные данные
        candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Кандидат")
        position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
        manager_name_full = CardDataParser.get_field(parsed_data, "manager_name", "Руководитель")
        manager_name = CardDataParser.extract_first_name(manager_name_full)
        hrbp_name = CardDataParser.get_field(parsed_data, "hrbp_name", "HRBP")
        recruiter_name = CardDataParser.get_field(parsed_data, "recruiter_name", "HR менеджер")
        kdp_specialist = CardDataParser.get_field(parsed_data, "kdp_specialist", "Специалист КДП")
        phone_number = CardDataParser.get_field(parsed_data, "candidate_phone", "Телефон кандидата")
        
        # Определяем локацию для шаблона "Первые шаги"
        location = parsed_data.get("location", "").strip()
        work_mode = parsed_data.get("work_mode", "")
        
        location_type = resolve_location_type(location, work_mode)
        
        # Email кандидата (рабочий email)
        candidate_emails = CardDataParser.get_email_list(parsed_data, "candidate_email")
        if not candidate_emails:
            logger.warning(f"⚠️ Рабочий email кандидата не найден в карточке {card_id}")
            await self.alert_service.alert_employee_email_missing(
                user_id,
                str(card_id),
                candidate_name,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None

        # Email руководителя
        manager_emails = CardDataParser.get_email_list(parsed_data, "manager_email")
        if not manager_emails:
            logger.warning(f"⚠️ Email руководителя не найден в карточке {card_id}")
            await self.alert_service.alert_manager_email_missing(
                user_id,
                str(card_id),
                candidate_name,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None

        # Дата выхода
        start_date_raw = CardDataParser.get_field(parsed_data, "start_date")
        start_date_obj = None
        start_date_formatted = None
        
        if start_date_raw:
            try:
                start_date_obj = datetime.strptime(start_date_raw, "%Y-%m-%d")
                start_date_formatted = start_date_obj.strftime("%d.%m.%Y")
            except ValueError:
                logger.warning(f"⚠️ Неверный формат даты '{start_date_raw}', ожидается YYYY-MM-DD")
        
        # Если дата не указана
        if not start_date_formatted:
            tomorrow = datetime.now() + timedelta(days=1)
            start_date_obj = tomorrow
            start_date_formatted = tomorrow.strftime("%d.%m.%Y")
            logger.warning(f"⚠️ Используем завтра: {start_date_formatted}")
        
        logger.info(f"📧 Создание писем:")
        logger.info(f"   • Кандидат: {candidate_name}")
        logger.info(f"   • Должность: {position}")
        logger.info(f"   • Руководитель: {manager_name}")
        logger.info(f"   • Дата выхода: {start_date_formatted}")
        logger.info(f"   • Локация: {location_type}")
        
        results = {
            "status": "offer_accepted_processed",
            "card_id": card_id,
            "actions": []
        }
        
        # === БЛОК 1: ПИСЬМО "ПЕРВЫЕ ШАГИ" за 1 день до выхода ===
        if start_date_obj:
            # Вычисляем рекомендованную дату отправки: 1 день до выхода
            reminder_date = start_date_obj - timedelta(days=1)

            # Всегда создаём черновик письма "Первые шаги", чтобы не терять коммуникацию,
            # даже если рекомендованная дата уже прошла. Дату всё равно логируем.
            if location_type == LOCATION_REMOTE:
                first_steps_success = await self.offer_emails.create_first_steps_remote_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    recruiter_name=recruiter_name,
                    cc_emails=manager_emails if manager_emails else None
                )
            elif location_type == LOCATION_PLANT_A:
                first_steps_success = await self.offer_emails.create_first_steps_plant_a_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    recruiter_name=recruiter_name,
                    cc_emails=manager_emails if manager_emails else None
                )
            elif location_type == LOCATION_PLANT_B:
                first_steps_success = await self.offer_emails.create_first_steps_plant_b_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    recruiter_name=recruiter_name,
                    cc_emails=manager_emails if manager_emails else None
                )
            elif location_type == LOCATION_OMSK:
                first_steps_success = await self.offer_emails.create_first_steps_omsk_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    recruiter_name=recruiter_name,
                    cc_emails=manager_emails if manager_emails else None
                )
            elif location_type == LOCATION_MOSCOW:
                first_steps_success = await self.offer_emails.create_first_steps_moscow_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    recruiter_name=recruiter_name,
                    cc_emails=manager_emails if manager_emails else None
                )
            else:
                # По умолчанию - удаленный шаблон
                first_steps_success = await self.offer_emails.create_first_steps_remote_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    recruiter_name=recruiter_name,
                    cc_emails=manager_emails if manager_emails else None
                )

            if first_steps_success:
                logger.info(f"✅ Черновик письма 'Первые шаги' создан (рекомендованная дата отправки: {reminder_date.strftime('%d.%m.%Y')})")
                results["actions"].append("first_steps_email_scheduled")
                results["first_steps_send_date"] = reminder_date.strftime("%d.%m.%Y")
            else:
                logger.error(f"❌ Ошибка создания черновика письма 'Первые шаги'")
                await self.alert_service.alert_action_failed(
                    user_id,
                    str(card_id),
                    candidate_name,
                    "создание черновика письма «Первые шаги» кандидату",
                    "Оффер принят",
                    CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
        
        # === БЛОК 2: Создаем черновик письма руководителю о принятии оффера ===
        manager_email_success = await self.offer_emails.create_manager_candidate_accepted_email(
            kaiten_user_id=user_id,
            to_emails=manager_emails,
            manager_name=manager_name.split()[0] if manager_name else "Руководитель",  # Только имя
            candidate_name=candidate_name,
            position=position,
            start_date=start_date_formatted,
            hr_name=recruiter_name,
            phone_number=phone_number
        )
        
        if manager_email_success:
            logger.info(f"✅ Черновик письма руководителю создан")
            results["actions"].append("manager_email_created")
        else:
            logger.error(f"❌ Ошибка создания черновика письма руководителю")
            results["actions"].append("manager_email_failed")
            await self.alert_service.alert_action_failed(
                user_id,
                str(card_id),
                candidate_name,
                "создание черновика письма руководителю (оффер принят)",
                "Оффер принят",
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
        
        # === БЛОК 3: Собираем участников встречи для календаря ===
        meeting_attendees = CardDataParser.get_email_list(
            parsed_data,
            "manager_email",
            "hrbp_email",
            "recruiter_email"
        )
        
        logger.info(f"👥 Участники встречи: {', '.join(meeting_attendees)}")
        
        meeting_title = f"🚀 Онбординг: {candidate_name} - {position}"
        meeting_description = f"""🎯 Встреча по онбордингу нового сотрудника

👤 Кандидат: {candidate_name}
💼 Должность: {position}
📋 Статус: Новый сотрудник

👥 Участники:
• {recruiter_name} - HR менеджер
• {manager_name} - Руководитель
• {hrbp_name} - HRBP
• {candidate_name} - Новый сотрудник

📍 Цель: Обсуждение процесса адаптации и введения в должность
"""
        
        logger.info(f"📅 Дата встречи: {start_date_formatted}")
        
        # Создаем встречу в календаре
        meeting_success = await self.calendar_client.create_onboarding_meeting(
            kaiten_user_id=user_id,
            meeting_title=meeting_title,
            meeting_description=meeting_description,
            meeting_attendees=meeting_attendees,
            target_date=start_date_formatted,
            meeting_time="12:00",
            meeting_duration=30,
            flexible_scheduling=True
        )
        
        if meeting_success:
            logger.info(f"✅ Встреча в календаре создана")
            results["actions"].append("meeting_created")
        else:
            logger.error(f"❌ Ошибка создания встречи")
            results["actions"].append("meeting_failed")
            await self.alert_service.alert_meeting_failed(
                user_id,
                str(card_id),
                candidate_name,
                "онбординг после принятия оффера",
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
        if results["actions"]:
            return results
        
        logger.error(f"❌ Ни одно действие по колонке «Оффер принят» не выполнено успешно")
        await self.alert_service.alert_action_failed(
            user_id,
            str(card_id),
            candidate_name,
            "ни одно действие не выполнено (письма/встреча)",
            "Оффер принят",
            CardDataParser.get_email_list(parsed_data, "recruiter_email"),
        )
        return None
    
    async def _handle_offer_declined(self, payload: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Логика в колонке 'Кандидат не принял оффер'"""
        logger.info(f"💔 Обработка отказа кандидата от оффера")
        
        data = payload.get("data", {})
        card_data = data.get("old", {})
        
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        # Проверяем наличие структурированного описания
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id} не содержит структурированных данных")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id, str(card_id), "Кандидат не принял оффер",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        # Парсим данные из описания карточки
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        # Извлекаем нужные данные
        candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Кандидат")
        position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
        manager_name_full = CardDataParser.get_field(parsed_data, "manager_name", "Руководитель")
        manager_name = CardDataParser.extract_first_name(manager_name_full)
        hr_name = CardDataParser.get_field(parsed_data, "recruiter_name", "HR менеджер")
        decline_reason = CardDataParser.get_field(parsed_data, "decline_reason", "Не указана")
        
        # Email кандидата (рабочий email)
        candidate_emails = CardDataParser.get_email_list(parsed_data, "candidate_email")
        if not candidate_emails:
            logger.warning(f"⚠️ Рабочий email кандидата не найден в карточке {card_id}")
            await self.alert_service.alert_employee_email_missing(
                user_id,
                str(card_id),
                candidate_name,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None

        # Email руководителя
        manager_emails = CardDataParser.get_email_list(parsed_data, "manager_email")
        if not manager_emails:
            logger.warning(f"⚠️ Email руководителя не найден в карточке {card_id}")
            await self.alert_service.alert_manager_email_missing(
                user_id,
                str(card_id),
                candidate_name,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None

        logger.info(f"📧 Отправка писем по отказу:")
        logger.info(f"   • Кандидат: {candidate_name}")
        logger.info(f"   • Должность: {position}")
        logger.info(f"   • Руководитель: {manager_name}")
        logger.info(f"   • Причина отказа: {decline_reason}")
        logger.info(f"   • HR: {hr_name}")
        
        # 1. Создаем черновик письма кандидату
        candidate_email_success = await self.offer_emails.create_candidate_declined_email(
            kaiten_user_id=user_id,
            to_emails=candidate_emails,
            candidate_name=candidate_name,
            hr_name=hr_name
        )
        
        if candidate_email_success:
            logger.info(f"✅ Черновик письма кандидату создан")
        else:
            logger.error(f"❌ Ошибка создания черновика письма кандидату")
            await self.alert_service.alert_action_failed(
                user_id,
                str(card_id),
                candidate_name,
                "создание черновика письма кандидату (отказ от оффера)",
                "Кандидат не принял оффер",
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
        
        # 2. Создаем черновик письма руководителю
        manager_email_success = await self.offer_emails.create_manager_candidate_declined_email(
            kaiten_user_id=user_id,
            to_emails=manager_emails,
            manager_name=manager_name.split()[0] if manager_name else "Руководитель",  # Только имя
            candidate_name=candidate_name,
            decline_reason=decline_reason,
            hr_name=hr_name
        )
        
        if manager_email_success:
            logger.info(f"✅ Черновик письма руководителю создан")
        else:
            logger.error(f"❌ Ошибка создания черновика письма руководителю")
            await self.alert_service.alert_action_failed(
                user_id,
                str(card_id),
                candidate_name,
                "создание черновика письма руководителю (отказ от оффера)",
                "Кандидат не принял оффер",
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
        
        if candidate_email_success or manager_email_success:
            return {
                "status": "decline_emails_created", 
                "card_id": card_id,
                "candidate_email": candidate_email_success,
                "manager_email": manager_email_success
            }
        
        return None

