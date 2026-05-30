import json
import os
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta, timezone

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
from services.itsm_client.itsm_actions import ITSMActions
from services.changing_files.word_template_filler import WordTemplateFiller
from services.alert_system import KaitenWebhookAlerts


class OnboardingCardMoveHandler(BaseHandler):
    """Обработчик перемещения карточек в борде Онбординга"""

    @staticmethod
    def _schedule_at_local_time(date: datetime, hour: int, utc_offset_hours: int) -> datetime:
        """Вернуть UTC datetime для `date` в указанный `hour` по местному времени."""
        local_tz = timezone(timedelta(hours=utc_offset_hours))
        local_dt = date.replace(
            hour=hour, minute=0, second=0, microsecond=0, tzinfo=local_tz
        )
        return local_dt.astimezone(timezone.utc)

    async def _resolve_candidate_utc_offset(
        self,
        employee_emails: List[str],
        location: str,
    ) -> int:
        """
        Определить UTC-смещение кандидата для расчёта времени отправки писем.

        Приоритет:
        1. По email сотрудника из DWH (тот же источник, что использует сервис календаря).
        2. По строке локации из карточки через геокодинг.
        3. Fallback +3 (Московское время).
        """
        tz_service = self.calendar_client.timezone_service

        for email in employee_emails:
            try:
                offset_str = await tz_service.get_timezone_for_email(email)
                if offset_str is not None:
                    return int(offset_str)
            except Exception as e:
                logger.warning(f"⚠️ Ошибка определения tz по email {email}: {e}")

        if location:
            try:
                offset_str = await tz_service.get_utc_offset_for_location(location)
                if offset_str is not None:
                    logger.info(f"🕐 Часовой пояс по локации '{location}': UTC{offset_str}")
                    return int(offset_str)
            except Exception as e:
                logger.warning(f"⚠️ Ошибка геокодинга локации '{location}': {e}")

        logger.warning(
            f"⚠️ Не удалось определить часовой пояс кандидата "
            f"(emails={employee_emails}, location='{location}'), используем UTC+3"
        )
        return 3

    def __init__(self, kaiten_client: KaitenClient):
        super().__init__(kaiten_client)
        self.board_id = settings.trigger_board_onboarding_id
        self.draft_client = YandexDraftClient()
        self.send_client = YandexSendClient()
        self.offer_emails = OfferEmailAction(self.draft_client, self.send_client)
        self.calendar_client = YandexCalendarClient()
        self.itsm_client = ITSMActions()
        self.alert_service = KaitenWebhookAlerts(self.send_client)
        self._city_to_itsm_location = self._load_city_to_itsm_location()

    @staticmethod
    def _load_city_to_itsm_location() -> Dict[str, str]:
        """Загрузить маппинг 'Локация из карточки' -> 'код местоположения ITSM'."""
        base_dir = os.path.dirname(os.path.dirname(__file__))
        mapping_path = os.path.join(base_dir, "services", "itsm_client", "city.json")
        try:
            with open(mapping_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return {str(k).strip().lower(): str(v).strip() for k, v in data.items()}
        except Exception as e:
            logger.warning(f"⚠️ Не удалось загрузить city.json ({mapping_path}): {e}")
        return {}

    def _resolve_itsm_location_code(self, location: str, location_type: str):
        """
        Определить код местоположения для ITSM.

        Приоритет:
        1) Точный маппинг по выбранной в карточке локации (city.json).
        2) Fallback по типу локации (Москва/Plant B -> MSK, Omsk/Plant A -> OMSK).
        3) Для удаленных/прочих — False.
        """
        location_clean = (location or "").strip()
        if location_clean:
            mapped_code = self._city_to_itsm_location.get(location_clean.lower())
            if mapped_code and mapped_code.startswith("Mestopolojenie$"):
                return mapped_code

        if location_type in (LOCATION_MOSCOW, LOCATION_PLANT_B):
            return settings.itsm_default_location_msk
        if location_type in (LOCATION_OMSK, LOCATION_PLANT_A):
            return settings.itsm_default_location_omsk
        return False

    async def handle(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Обработчик перемещения карточки онбординга"""
        data = payload.get("data", {})
        changes = data.get("changes", {})
        
        if "column_id" not in changes:
            return None
        
        # Получаем новую колонку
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

        logger.info(f"🎯 Обработка онбординга, новая колонка: {new_column}")
        
        # Проверяем ID колонок
        if new_column == settings.onboarding_column_preboarding_id:
            return await self._handle_preboarding(payload, user_id, author_user_id)
        elif new_column == settings.onboarding_column_firstday_id:
            return await self._handle_first_day(payload, user_id)
        elif new_column == settings.onboarding_column_firstweek_id:
            return await self._handle_first_week(payload, user_id)
        elif new_column == settings.onboarding_column_firstmonth_id:
            return await self._handle_first_month(payload, user_id)
        elif new_column == settings.onboarding_column_secondmonth_id:
            return await self._handle_second_month(payload, user_id)
        elif new_column == settings.onboarding_column_passed_id:
            return await self._handle_passed_probation(payload, user_id)
        
        logger.info(f"📝 Колонка {new_column} не обрабатывается")
        return None
        
    async def _handle_preboarding(
        self,
        payload: Dict[str, Any],
        user_id: str,
        author_user_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        """PREBOARDING - Направление на МО в клинику + письмо кандидату + запрос пропуска + уведомление кадровику + встречи + письмо о первом рабочем дне"""
        logger.info(f"🏥 Онбординг: обработка Pre-boarding")

        card_data = payload.get("data", {}).get("old", {})
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id}: нет структурированного описания, пропускаем пребординг")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id,
                str(card_id),
                "Пребординг",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        location = parsed_data.get("location", "").strip()
        work_mode = parsed_data.get("work_mode", "")
        
        location_type = resolve_location_type(location, work_mode)
        
        candidate_name = parsed_data.get("candidate_name", "Кандидат")
        recruiter_name = parsed_data.get("recruiter_name", "HR")
        position = parsed_data.get("position", "Должность")
        department = parsed_data.get("department", "Подразделение")
        candidate_phone = parsed_data.get("candidate_phone", "Не указан")
        candidate_email = CardDataParser.get_field(parsed_data, "candidate_email", "Не указан")
        start_date_str = parsed_data.get("start_date", "")
        manager_name = CardDataParser.extract_first_name(parsed_data.get("manager_name", "Руководитель"))
        hrbp_name = CardDataParser.get_field(parsed_data, "hrbp_name", "HRBP")
        kdp_specialist = CardDataParser.get_field(parsed_data, "kdp_specialist", "Специалист КДП")
        
        candidate_emails = CardDataParser.get_email_list(parsed_data, "candidate_email")
        if not candidate_emails:
            logger.warning(f"⚠️ Email кандидата не найден в карточке {card_id}, пропускаем пребординг")
            await self.alert_service.alert_candidate_email_missing_preboarding(
                user_id,
                str(card_id),
                candidate_name,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None
        
        # Конвертируем дату
        start_date_obj = None
        start_date_formatted = start_date_str
        if start_date_str:
            try:
                start_date_obj = datetime.strptime(start_date_str, "%Y-%m-%d")
                start_date_formatted = start_date_obj.strftime("%d.%m.%Y")
            except ValueError:
                pass
        
        results = {"status": "preboarding_processed", "actions": [], "location": location_type}

        # === БЛОК 1: ПИСЬМО КАНДИДАТУ О МЕДОСМОТРЕ ===
        # Только шаблоны кандидату:
        # - Plant A -> medical_plant_a.html
        # - Plant B -> medical_plant_b.html
        if location_type in (LOCATION_PLANT_A, LOCATION_PLANT_B):
            medical_date = start_date_formatted or (datetime.now() + timedelta(days=1)).strftime("%d.%m.%Y")

            if location_type == LOCATION_PLANT_A:
                # Формируем вложения (pdf + заполненный docx) как раньше.
                academy_data = WordTemplateFiller.create_academy_health_data(
                    candidate_name, recruiter_name, position, department
                )
                academy_template_path = "emails/templates/files/referral_health_academy.docx"
                filled_academy = WordTemplateFiller.fill_template(academy_template_path, academy_data)
                attachments = ["emails/templates/files/medical_examination_reminder.pdf"]
                if filled_academy and os.path.exists(filled_academy):
                    attachments.append(filled_academy)
                else:
                    attachments.append(academy_template_path)

                medical_success = await self.offer_emails.create_medical_plant_a_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    recruiter_name=recruiter_name,
                    date=medical_date,
                    attachments=attachments,
                )
                if medical_success:
                    results["actions"].append("medical_plant_a_email_created")
                else:
                    results["actions"].append("medical_plant_a_email_failed")

                if filled_academy and os.path.exists(filled_academy):
                    WordTemplateFiller.cleanup_temp_file(filled_academy)

            elif location_type == LOCATION_PLANT_B:
                # Формируем заполненный docx-направление для завода B.
                medical_data = WordTemplateFiller.create_medical_exam_direction_data(
                    candidate_name, recruiter_name, position, department
                )
                medical_template_path = "emails/templates/files/referral_for_medical_examination.docx"
                filled_medical = WordTemplateFiller.fill_template(medical_template_path, medical_data)
                attachments = []
                if filled_medical and os.path.exists(filled_medical):
                    attachments.append(filled_medical)
                else:
                    attachments.append(medical_template_path)

                medical_success = await self.offer_emails.create_medical_plant_b_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    recruiter_name=recruiter_name,
                    date=medical_date,
                    attachments=attachments,
                )
                if medical_success:
                    results["actions"].append("medical_plant_b_email_created")
                else:
                    results["actions"].append("medical_plant_b_email_failed")

                if filled_medical and os.path.exists(filled_medical):
                    WordTemplateFiller.cleanup_temp_file(filled_medical)
                
        # === БЛОК 2: НАПРАВЛЕНИЕ В КЛИНИКУ ===
        if location_type in (LOCATION_PLANT_A, LOCATION_PLANT_B):
            if location_type == LOCATION_PLANT_A:
                import asyncio
                
                # 1. referral_sanitary_minimum.docx
                sanmin_data = WordTemplateFiller.create_sanitation_minimum_data(candidate_name, recruiter_name)
                sanmin_template_path = "emails/templates/files/referral_sanitary_minimum.docx"
                
                # Создаем заполненный шаблон
                filled_sanmin = WordTemplateFiller.fill_template(sanmin_template_path, sanmin_data)
                
                # Готовим вложения
                attachments = []
                if filled_sanmin and os.path.exists(filled_sanmin):
                    attachments.append(filled_sanmin)
                else:
                    attachments.append(sanmin_template_path)
                
                # Отправляем письмо С ТАЙМАУТОМ 3 СЕКУНДЫ
                try:
                    await asyncio.wait_for(
                        self.offer_emails.create_sanitary_minimum_referral_email(
                            user_id, settings.medical_referral_recipient, candidate_name, recruiter_name,
                            attachments=attachments
                        ),
                        timeout=3.0
                    )
                    results["actions"].append("sanepid_referral_sent")
                    logger.info("✅ Письмо с санминимумом отправлено")
                    
                except asyncio.TimeoutError:
                    logger.error("❌ Таймаут 3 секунды при отправке письма с санминимумом")
                    results["actions"].append("sanepid_referral_timeout")
                except Exception as e:
                    logger.error(f"❌ Ошибка отправки письма: {e}")
                    results["actions"].append("sanepid_referral_failed")
                
                # 2. referral_health_academy.docx
                academy_data = WordTemplateFiller.create_academy_health_data(candidate_name, recruiter_name, position, department)
                academy_template_path = "emails/templates/files/referral_health_academy.docx"
                
                filled_academy = WordTemplateFiller.fill_template(academy_template_path, academy_data)
                
                academy_attachments = []
                if filled_academy and os.path.exists(filled_academy):
                    academy_attachments.append(filled_academy)
                else:
                    academy_attachments.append(academy_template_path)
                
                # ВТОРОЕ ПИСЬМО С ТАЙМАУТОМ 3 СЕКУНДЫ
                try:
                    await asyncio.wait_for(
                        self.offer_emails.create_medical_referral_clinic_email(
                            user_id, settings.medical_clinic_recipient, candidate_name, recruiter_name, 
                            attachments=None #academy_attachments
                        ),
                        timeout=3.0
                    )
                    results["actions"].append("academy_health_referral_sent")
                    logger.info("✅ Письмо в академию здоровья отправлено")
                    
                except asyncio.TimeoutError:
                    logger.error("❌ Таймаут 3 секунды при отправке письма в академию")
                    results["actions"].append("academy_health_referral_timeout")
                except Exception as e:
                    logger.error(f"❌ Ошибка отправки письма в академию: {e}")
                    results["actions"].append("academy_health_referral_failed")
                
                # Очищаем временные файлы
                if filled_sanmin and os.path.exists(filled_sanmin):
                    WordTemplateFiller.cleanup_temp_file(filled_sanmin)
                if filled_academy and os.path.exists(filled_academy):
                    WordTemplateFiller.cleanup_temp_file(filled_academy)
                
            elif location_type == LOCATION_PLANT_B:
                import asyncio
                
                # referral_for_medical_examination.docx
                medical_data = WordTemplateFiller.create_medical_exam_direction_data(
                    candidate_name, recruiter_name, position, department
                )
                medical_template_path = "emails/templates/files/referral_for_medical_examination.docx"
                
                filled_medical = WordTemplateFiller.fill_template(medical_template_path, medical_data)
                
                attachments = []
                if filled_medical and os.path.exists(filled_medical):
                    attachments.append(filled_medical)
                else:
                    attachments.append(medical_template_path)
                
                # ПИСЬМО ДЛЯ МОСКВЫ С ТАЙМАУТОМ 3 СЕКУНДЫ
                try:
                    await asyncio.wait_for(
                        self.offer_emails.create_medical_referral_clinic_email(
                            user_id, settings.medical_clinic_recipient, candidate_name, recruiter_name, 
                            attachments=None #attachments
                        ),
                        timeout=3.0
                    )
                    results["actions"].append("clinic_referral_sent")
                    logger.info("✅ Письмо в клинику отправлено")
                    
                except asyncio.TimeoutError:
                    logger.error("❌ Таймаут 3 секунды при отправке письма в клинику")
                    results["actions"].append("clinic_referral_timeout")
                except Exception as e:
                    logger.error(f"❌ Ошибка отправки письма в клинику: {e}")
                    results["actions"].append("clinic_referral_failed")
                
                # Очищаем временный файл
                if filled_medical and os.path.exists(filled_medical):
                    WordTemplateFiller.cleanup_temp_file(filled_medical)

        # === БЛОК 3: УВЕДОМЛЕНИЕ КАДРОВИКУ ===
        kdp_email = CardDataParser.get_email_list(parsed_data, "kdp_specialist_email")
        
        if kdp_email:
            kdp_cc_emails = settings.plant_b_kdp_cc_emails if location_type == LOCATION_PLANT_B else None
            hr_notification_success = await self.offer_emails.create_hr_notification_email(
                kaiten_user_id=user_id,
                to_emails=kdp_email,
                start_date=start_date_formatted,
                candidate_name=candidate_name,
                position=position,
                department=department,
                candidate_phone=candidate_phone,
                candidate_email=candidate_email,
                recruiter_name=recruiter_name,
                cc_emails=kdp_cc_emails,
            )
            
            if hr_notification_success:
                results["actions"].append("hr_notification_sent")
        
        # === БЛОК 4: ЗАПРОС ПРОПУСКА ===
        if work_mode in ["Офисный", "Комбинированный"]:
            
            temp_file_path = None
            attachments = None
            
            if location_type == LOCATION_OMSK:
                try:
                    # Создаем данные для пропуска
                    template_data = WordTemplateFiller.create_access_card_data(
                        candidate_name=candidate_name,
                        recruiter_name=recruiter_name,
                        position=position,
                        department=department
                    )
                    
                    template_path = "emails/templates/files/access_card.docx"
                    
                    if not os.path.exists(template_path):
                        attachments = ["emails/templates/files/access_card.docx"]
                        logger.warning(f"⚠️ Шаблон пропуска не найден: {template_path}")
                    else:
                        # Заполняем шаблон
                        filled_template = WordTemplateFiller.fill_access_card_template(template_path, template_data)
                        
                        if filled_template:
                            temp_file_path = filled_template
                            attachments = [filled_template]
                            logger.info(f"✅ Шаблон пропуска заполнен: {filled_template}")
                        else:
                            attachments = ["emails/templates/files/access_card.docx"]
                            logger.warning(f"⚠️ Не удалось заполнить шаблон пропуска, отправляем оригинал")
                            
                except Exception as e:
                    logger.error(f"❌ Ошибка при заполнении шаблона пропуска: {e}")
                    await self.alert_service.alert_action_failed(
                        user_id, str(card_id), candidate_name,
                        action_description="заполнение шаблона пропуска (Омск)",
                        column_name="Пребординг",
                        recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                    )
                    attachments = ["emails/templates/files/access_card.docx"]
                
                # Отправляем письмо с запросом пропуска С ТАЙМАУТОМ 3 СЕКУНДЫ
                try:
                    import asyncio
                    
                    await asyncio.wait_for(
                        self.offer_emails.create_pass_request_email(
                            kaiten_user_id=user_id,
                            to_emails=settings.pass_request_omsk_emails,
                            candidate_name=candidate_name,
                            start_date=start_date_str,
                            recruiter_name=recruiter_name,
                            attachments=attachments
                        ),
                        timeout=3.0
                    )
                    
                    logger.info("✅ Запрос пропуска отправлен")
                    results["actions"].append("omsk_pass_request_sent")
                    
                except asyncio.TimeoutError:
                    logger.error("❌ Таймаут 3 секунды при отправке запроса пропуска")
                    results["actions"].append("omsk_pass_request_timeout")
                    await self.alert_service.alert_action_failed(
                        user_id, str(card_id), candidate_name,
                        action_description="отправка запроса пропуска (таймаут)",
                        column_name="Пребординг",
                        recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                    )
                except Exception as e:
                    logger.error(f"❌ Ошибка отправки запроса пропуска: {e}")
                    results["actions"].append("omsk_pass_request_failed")
                    await self.alert_service.alert_action_failed(
                        user_id, str(card_id), candidate_name,
                        action_description="отправка запроса пропуска",
                        column_name="Пребординг",
                        recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                    )
                
                # Удаляем временный файл после отправки
                if temp_file_path and os.path.exists(temp_file_path):
                    WordTemplateFiller.cleanup_temp_file(temp_file_path)
            
            elif location_type == LOCATION_MOSCOW:
                # Для Москвы пропуск без шаблона (нет вложений)
                pass_success = await self.offer_emails.create_pass_request_email(
                    kaiten_user_id=user_id,
                    to_emails=settings.pass_request_moscow_emails,
                    candidate_name=candidate_name,
                    start_date=start_date_str,
                    recruiter_name=recruiter_name,
                    attachments=None
                )
                if pass_success:
                    results["actions"].append("moscow_pass_request_sent")
        
        # === БЛОК 5: ЗАЯВКИ В ITSM ===
        employee_itsm_id = parsed_data.get("itsm_employee_id", "10000001")
        observer = settings.user_mapping.get(str(author_user_id), {})
        itsm_observers = []
        if observer and observer.get("itsm_uuid"):
            observer_payload = {
                "UUID": observer["itsm_uuid"],
                "metaClass": "employee$employee",
            }
            if observer.get("itsm_title"):
                observer_payload["title"] = observer["itsm_title"]
            itsm_observers = [observer_payload]
            logger.info(
                f"👀 ITSM observer назначен по author.id={author_user_id}: {observer_payload['UUID']}"
            )
        else:
            logger.info(
                f"👀 ITSM observer не назначен: для author.id={author_user_id} нет USER_<id>_ITSM"
            )
        
        try:
            # 5.1. ЗАЯВКА НА УЧЕТНУЮ ЗАПИСЬ (ВСЕМ сотрудникам)
            logger.info(f"📝 ITSM: Создаем заявку на учетную запись для {candidate_name}")

            # Локация в ITSM: код местоположения из city.json (или fallback на старую схему)
            itsm_location = self._resolve_itsm_location_code(location, location_type)

            # ✅ Берем полное ФИО руководителя из парсера
            manager_full_name = parsed_data.get("manager_name", "Руководитель")
            
            # ✅ Формируем описание для учетной записи как в письме
            account_description = f"""
            <p>Коллеги, добрый день!</p>
            
            <p>С {start_date_formatted} планируется трудоустройство нового сотрудника {candidate_name} на должность {position} в подразделение {department}, руководитель {manager_full_name}.</p>
            
            <p><strong>Прошу создать учетную запись:</strong></p>
            <ul>
                <li>Учетная запись Active Directory: Да</li>
                <li>Почтовый ящик: Да</li>
                <li>Доступ к сетевым ресурсам</li>
                <li>Настройка необходимого ПО</li>
            </ul>
            
            <p><strong>Локация:</strong> {location}</p>
            <p>Личные данные: {candidate_phone}, {candidate_email}.</p>
            
            <p>Прошу принять в работу.</p>
            
            <p>С уважением,<br>{recruiter_name}</p>
            """
            
            itsm_account_data = {
                "full_name": candidate_name,
                "department": department,
                "position": position,
                "email": candidate_email,
                "phone": candidate_phone,
                "location": itsm_location,
                "start_date": start_date_str,
                "need_account": True,
                "need_email": True,
                "description": account_description.strip(),  # ✅ Добавляем красивое описание
                "observers": itsm_observers,
            }
            
            account_result = self.itsm_client.create_account_request(employee_itsm_id, itsm_account_data)
            
            if account_result:
                account_number = account_result.get('number', 'N/A')
                account_uuid = account_result.get('UUID', '')
                account_link = self.itsm_client.get_ticket_link(account_uuid) if account_uuid else ''
                
                logger.info(f"✅ ITSM: Заявка на учетную запись создана: {account_number}")
                logger.info(f"🔗 Ссылка: {account_link}")
                
                results["actions"].append("itsm_account_request_created")
                results["itsm_account_number"] = account_number
                results["itsm_account_link"] = account_link
            else:
                logger.error(f"❌ ITSM: Не удалось создать заявку на учетную запись")
                results["actions"].append("itsm_account_request_failed")
                await self.alert_service.alert_action_failed(
                    user_id, str(card_id), candidate_name,
                    action_description="создание заявки ITSM на учётную запись",
                    column_name="Пребординг",
                    recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
            
            # 5.2. ЗАЯВКА НА ОБОРУДОВАНИЕ (только если в карточке указано "Да")
            equipment_needed = parsed_data.get("equipment_needed", "").lower()
            
            # Проверяем значения
            if equipment_needed in ["да", "yes", "нужно"]:
                logger.info(f"📦 ITSM: Создаем заявку на оборудование для {candidate_name}")
                
                # Получаем тип оборудования из карточки
                equipment_type = parsed_data.get("equipment_type")
                equipment_quantity = "1"  # По умолчанию 1
                
                description = f"""
                <p>Коллеги, добрый день!</p>
                
                <p>С {start_date_formatted} планируется трудоустройство нового сотрудника {candidate_name} на должность {position} в подразделение {department}, руководитель {manager_full_name}.</p>
                
                <p><strong>Прошу предоставить технику:</strong> {equipment_type}</p>
                
                <p>Личные данные: {candidate_phone}, {candidate_email}.</p>
                <p><strong>Локация:</strong> {location}</p>
                
                <p>Прошу принять в работу.</p>
                
                <p>С уважением,<br>{recruiter_name}</p>
                """
                
                itsm_equipment_data = {
                    "equipment": equipment_type,
                    "quantity": int(equipment_quantity) if equipment_quantity.isdigit() else 1,
                    "reason": f"Для нового сотрудника: {candidate_name}, должность: {position}",
                    "needed_by": start_date_str,
                    "location": itsm_location,
                    "description": description.strip(),
                    "observers": itsm_observers,
                }
                
                equipment_result = self.itsm_client.create_equipment_request(employee_itsm_id, itsm_equipment_data)
                
                if equipment_result:
                    equipment_number = equipment_result.get('number', 'N/A')
                    equipment_uuid = equipment_result.get('UUID', '')
                    equipment_link = self.itsm_client.get_ticket_link(equipment_uuid) if equipment_uuid else ''
                    
                    logger.info(f"✅ ITSM: Заявка на оборудование создана: {equipment_number}")
                    logger.info(f"🔗 Ссылка: {equipment_link}")
                    
                    results["actions"].append("itsm_equipment_request_created")
                    results["itsm_equipment_number"] = equipment_number
                    results["itsm_equipment_link"] = equipment_link
                else:
                    logger.error(f"❌ ITSM: Не удалось создать заявку на оборудование")
                    results["actions"].append("itsm_equipment_request_failed")
                    await self.alert_service.alert_action_failed(
                        user_id, str(card_id), candidate_name,
                        action_description="создание заявки ITSM на оборудование",
                        column_name="Пребординг",
                        recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                    )
            else:
                logger.info(f"⏭️ ITSM: Оборудование не требуется (equipment_needed: {equipment_needed})")
            
            # 5.3. ЗАПРОС НА РАБОЧЕЕ МЕСТО ЧЕРЕЗ ПОЧТОВЫЙ ЧЕРНОВИК
            # Только для офисного/комбинированного режима и только Омск/Москва.
            if work_mode in ["Офисный", "Комбинированный"]:
                workplace_to_emails = []
                if location_type == LOCATION_OMSK:
                    workplace_to_emails = settings.workplace_omsk_emails
                elif location_type == LOCATION_MOSCOW:
                    workplace_to_emails = settings.workplace_moscow_emails

                if workplace_to_emails:
                    logger.info(f"📧 Создаем черновик запроса на рабочее место для {candidate_name}")
                    workplace_email_success = await self.offer_emails.create_workplace_request_email(
                        kaiten_user_id=user_id,
                        to_emails=workplace_to_emails,
                        start_date=start_date_formatted,
                        candidate_name=candidate_name,
                        position=position,
                        department=department,
                        manager_name=manager_full_name,
                        location=location,
                        candidate_phone=candidate_phone,
                        candidate_email=candidate_email,
                        recruiter_name=recruiter_name,
                    )

                    if workplace_email_success:
                        logger.info("✅ Черновик запроса на рабочее место создан")
                        results["actions"].append("workplace_request_email_created")
                    else:
                        logger.error("❌ Не удалось создать черновик запроса на рабочее место")
                        results["actions"].append("workplace_request_email_failed")
                        await self.alert_service.alert_action_failed(
                            user_id, str(card_id), candidate_name,
                            action_description="создание черновика запроса на рабочее место",
                            column_name="Пребординг",
                            recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                        )
                else:
                    logger.info(f"⏭️ Запрос рабочего места по почте не требуется (location: {location_type})")
            else:
                logger.info(f"⏭️ Запрос рабочего места по почте не требуется (work_mode: {work_mode})")
                    
        except Exception as e:
            logger.error(f"❌ Ошибка при создании заявок в ITSM: {e}")
            import traceback
            traceback.print_exc()
            results["actions"].append("itsm_error")
            await self.alert_service.alert_action_failed(
                user_id, str(card_id), candidate_name,
                action_description=f"создание заявок в ITSM ({e!s})",
                column_name="Пребординг",
                recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
        
        # === БЛОК 6: ПИСЬМО О ПЕРВОМ РАБОЧЕМ ДНЕ ===
        if start_date_obj:
            # Email руководителя для копии
            manager_email = CardDataParser.get_email_list(parsed_data, "manager_email")
            hrbp_email = CardDataParser.get_email_list(parsed_data, "hrbp_email")
            
            # Отправляем письмо о первом рабочем дне по локации (Москва / Омск; Удаленный и другое — пропуск)
            arrival_time = "09:00"
            hr_name = recruiter_name

            if location_type == LOCATION_MOSCOW:
                logger.info(f"📧 Создание письма о первом рабочем дне (Москва) для {candidate_name}")
                first_day_email_success = await self.offer_emails.create_new_employee_first_day_moscow_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    start_date=start_date_formatted,
                    position=position,
                    arrival_time=arrival_time,
                    hr_name=hr_name,
                    kdp_specialist=kdp_specialist,
                    manager_name=manager_name,
                    hrbp_name=hrbp_name,
                    recruiter_name=recruiter_name
                )
            elif location_type == LOCATION_OMSK:
                logger.info(f"📧 Создание письма о первом рабочем дне (Омск) для {candidate_name}")
                first_day_email_success = await self.offer_emails.create_new_employee_first_day_omsk_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    start_date=start_date_formatted,
                    position=position,
                    arrival_time=arrival_time,
                    hr_name=hr_name,
                    kdp_specialist=kdp_specialist,
                    manager_name=manager_name,
                    hrbp_name=hrbp_name,
                    recruiter_name=recruiter_name
                )
            elif location_type == LOCATION_PLANT_A:
                logger.info(f"📧 Создание письма о первом рабочем дне (Plant A) для {candidate_name}")
                first_day_email_success = await self.offer_emails.create_new_employee_first_day_plant_a_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    start_date=start_date_formatted,
                    position=position,
                    arrival_time=arrival_time,
                    hr_name=hr_name,
                    kdp_specialist=kdp_specialist,
                    manager_name=manager_name,
                    hrbp_name=hrbp_name,
                    recruiter_name=recruiter_name
                )
            elif location_type == LOCATION_PLANT_B:
                logger.info(f"📧 Создание письма о первом рабочем дне (Plant B) для {candidate_name}")
                first_day_email_success = await self.offer_emails.create_new_employee_first_day_plant_b_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    start_date=start_date_formatted,
                    position=position,
                    arrival_time=arrival_time,
                    hr_name=hr_name,
                    kdp_specialist=kdp_specialist,
                    manager_name=manager_name,
                    hrbp_name=hrbp_name,
                    recruiter_name=recruiter_name
                )
            elif location_type == LOCATION_REMOTE:
                logger.info(f"📧 Создание письма о первом рабочем дне (удалённый режим) для {candidate_name}")
                first_day_email_success = await self.offer_emails.create_new_employee_first_day_remote_email(
                    kaiten_user_id=user_id,
                    to_emails=candidate_emails,
                    candidate_name=candidate_name,
                    start_date=start_date_formatted,
                    kdp_specialist=kdp_specialist,
                    manager_name=manager_name,
                    recruiter_name=recruiter_name
                )
            else:
                first_day_email_success = False
                logger.info(f"⏭️ Письмо о первом рабочем дне не создано (локация: {location_type})")
                await self.alert_service.alert_first_day_email_skipped_unsupported_location(
                    user_id,
                    str(card_id),
                    candidate_name,
                    work_mode or "не указан",
                    location or "не указана",
                    recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )

            if first_day_email_success:
                logger.info(f"✅ Письмо о первом рабочем дне создано")
                results["actions"].append("first_day_email_created")
            elif location_type in (LOCATION_MOSCOW, LOCATION_OMSK, LOCATION_PLANT_A, LOCATION_PLANT_B, LOCATION_REMOTE):
                logger.error(f"❌ Ошибка создания письма о первом рабочем дне")
                await self.alert_service.alert_action_failed(
                    user_id, str(card_id), candidate_name,
                    action_description="создание письма о первом рабочем дне",
                    column_name="Пребординг",
                    recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
        
        # === БЛОК 7: ВСТРЕЧИ ===
        if start_date_obj:
            # 7.1. Встреча руководителя и HR - за неделю до выхода (создание ИПА)
            # Если до выхода меньше недели - ставим в ближайший доступный слот до выхода
            meeting_week_before = start_date_obj - timedelta(days=7)
            now_date = datetime.now().date()
            
            # Определяем целевую дату для встречи и верхнюю границу (не позже выхода)
            if meeting_week_before.date() > now_date:
                # Если до выхода больше недели - ставим за неделю до выхода
                meeting_target_date = meeting_week_before.date()
                latest_meeting_date_str = None
            else:
                # Если до выхода меньше недели - используем сегодня как целевую дату
                # flexible_scheduling найдет ближайший доступный слот до выхода
                meeting_target_date = now_date
                # Встреча должна состояться до даты выхода (обычно за день до неё)
                latest_meeting_date_str = (start_date_obj - timedelta(days=1)).strftime("%d.%m.%Y")
            
            manager_email = CardDataParser.get_email_list(parsed_data, "manager_email")
            hrbp_email = CardDataParser.get_email_list(parsed_data, "hrbp_email")
            
            if manager_email and hrbp_email:
                meeting_title = f"📋 Создание ИПА: {candidate_name}"
                meeting_description = f"""Встреча по созданию индивидуального плана адаптации (ИПА)

👤 Новый сотрудник: {candidate_name}
💼 Должность: {position}
👔 Руководитель: {manager_name}
🎯 HRBP: {hrbp_name}
📅 Дата выхода: {start_date_formatted}

📋 Повестка:
1. Обсуждение индивидуальных задач для сотрудника
2. Создание плана адаптации на испытательный срок
3. Распределение зон ответственности
4. Определение метрик успеха

🎯 Цель: Подготовить ИПА до выхода сотрудника
⏱ Длительность: 60 минут
"""
                
                meeting_success = await self.calendar_client.create_onboarding_meeting(
                    kaiten_user_id=user_id,
                    meeting_title=meeting_title,
                    meeting_description=meeting_description,
                    meeting_attendees=manager_email + hrbp_email,
                    target_date=meeting_target_date.strftime("%d.%m.%Y"),
                    meeting_time="15:00",
                    meeting_duration=60,
                    flexible_scheduling=True,
                    latest_date=latest_meeting_date_str
                )
                
                if meeting_success:
                    results["actions"].append("ipa_meeting_scheduled")
                    results["ipa_meeting_date"] = meeting_target_date.strftime("%d.%m.%Y")
                else:
                    await self.alert_service.alert_meeting_failed(
                        user_id, str(card_id), candidate_name, "ИПА (до выхода)",
                        CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                    )
            # 7.2. Встреча руководителя и сотрудника в первый день
            manager_email = CardDataParser.get_email_list(parsed_data, "manager_email")
            # Встреча ставится на рабочую почту сотрудника (Эл. почта новичка),
            # а не на почту кандидата
            employee_emails_preboarding = CardDataParser.get_email_list(
                parsed_data, "employee_email"
            )
            if manager_email:
                meeting_title = f"👋 Знакомство: {candidate_name}"
                meeting_description = f"""Знакомство руководителя с новым сотрудником в первый рабочий день

👤 Сотрудник: {candidate_name}
💼 Должность: {position}
👔 Руководитель: {manager_name}
📅 Дата: {start_date_formatted}

📋 Повестка:
1. Знакомство и приветствие
2. Обсуждение ожиданий и целей
3. Знакомство с командой и процессами
4. Ответы на вопросы сотрудника

🎯 Цель: Создать комфортную атмосферу для старта
⏱ Длительность: 30-45 минут
"""
                
                meeting_success = await self.calendar_client.create_onboarding_meeting(
                    kaiten_user_id=user_id,
                    meeting_title=meeting_title,
                    meeting_description=meeting_description,
                    meeting_attendees=manager_email + employee_emails_preboarding,
                    target_date=start_date_formatted,
                    meeting_time="11:00",  # Первая половина дня
                    meeting_duration=45,
                    flexible_scheduling=True
                )
                
                if meeting_success:
                    results["actions"].append("first_day_meeting_scheduled")
                else:
                    await self.alert_service.alert_meeting_failed(
                        user_id, str(card_id), candidate_name, "знакомство в первый день",
                        CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                    )
            # 7.3. Установочная сессия для удаленных (если режим "Удаленный")
            if work_mode == "Удаленный":
                manager_email = CardDataParser.get_email_list(parsed_data, "manager_email")
                hrbp_email = CardDataParser.get_email_list(parsed_data, "hrbp_email")
                
                if manager_email and hrbp_email:
                    meeting_title = f"🌐 Установочная сессия (удаленно): {candidate_name}"
                    meeting_description = f"""Установочная сессия для удаленного сотрудника

👤 Сотрудник: {candidate_name}
💼 Должность: {position}
👔 Руководитель: {manager_name}
🎯 HRBP: {hrbp_name}
📍 Режим работы: Удаленный
📅 Дата выхода: {start_date_formatted}

📋 Повестка:
1. Особенности удаленной работы в компании
2. Технические требования и доступы
3. Коммуникационные каналы и инструменты
4. График работы и отчетность
5. Процессы взаимодействия с командой

🎯 Цель: Обеспечить комфортный старт удаленному сотруднику
⏱ Длительность: 60 минут
📍 Формат: Онлайн (ссылка будет добавлена)
"""
                    
                    meeting_success = await self.calendar_client.create_onboarding_meeting(
                        kaiten_user_id=user_id,
                        meeting_title=meeting_title,
                        meeting_description=meeting_description,
                        meeting_attendees=manager_email + hrbp_email + employee_emails_preboarding,
                        target_date=start_date_formatted,
                        meeting_time="10:00",
                        meeting_duration=60,
                        flexible_scheduling=False
                    )
                    
                    if meeting_success:
                        results["actions"].append("remote_setup_meeting_scheduled")
                    else:
                        await self.alert_service.alert_meeting_failed(
                            user_id, str(card_id), candidate_name, "установочная сессия (удалённый)",
                            CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                        )

        return results
    
    async def _handle_first_day(self, payload: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Логика в колонке 'Первый день' - Приветственное письмо и опрос"""
        logger.info(f"🎉 Онбординг: обработка колонки 'Первый день'")
        
        data = payload.get("data", {})
        card_data = data.get("old", {})
        
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        # Проверяем наличие структурированного описания
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id} не содержит структурированных данных")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id, str(card_id), "Первый день",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        # Парсим данные из описания карточки
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        # Извлекаем нужные данные
        candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Сотрудник")
        position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
        manager_name_full = CardDataParser.get_field(parsed_data, "manager_name", "Руководитель")
        manager_name = CardDataParser.extract_first_name(manager_name_full)
        hrbp_name = CardDataParser.get_field(parsed_data, "hrbp_name", "HRBP")
        recruiter_name = CardDataParser.get_field(parsed_data, "recruiter_name", "HR менеджер")
        kdp_specialist = CardDataParser.get_field(parsed_data, "kdp_specialist", "Специалист КДП")
        
        # Получаем дату выхода сотрудника
        start_date_raw = CardDataParser.get_field(parsed_data, "start_date")
        if not start_date_raw:
            logger.warning(f"⚠️ Дата выхода не указана в карточке, пропускаем")
            await self.alert_service.alert_start_date_missing(
                user_id,
                str(card_id),
                candidate_name,
                "Первый день",
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None
        
        try:
            # Парсим дату из формата YYYY-MM-DD
            start_date_obj = datetime.strptime(start_date_raw, "%Y-%m-%d")
            start_date_formatted = start_date_obj.strftime("%d.%m.%Y")
        except ValueError:
            logger.warning(f"⚠️ Неверный формат даты '{start_date_raw}', ожидается YYYY-MM-DD")
            await self.alert_service.alert_start_date_invalid_format(
                user_id,
                str(card_id),
                candidate_name,
                "Первый день",
                start_date_raw,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None
        
        # Email сотрудника
        employee_emails = CardDataParser.get_email_list(parsed_data, "employee_email")
        if not employee_emails:
            logger.warning(f"⚠️ Рабочий email сотрудника не найден в карточке {card_id}")
            await self.alert_service.alert_employee_email_missing(
                user_id, str(card_id), candidate_name,
                recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                skipped_actions="приветственное письмо, опрос о первом дне, встреча «Как проходит адаптация»",
            )
            return None

        # Email руководителя для копии
        manager_emails = CardDataParser.get_email_list(parsed_data, "manager_email")
        
        # Email HRBP для копии
        hrbp_emails = CardDataParser.get_email_list(parsed_data, "hrbp_email")

        # Часовой пояс кандидата — из DWH по email, затем геокодинг по локации
        location = CardDataParser.get_field(parsed_data, "location", "").strip()
        utc_offset = await self._resolve_candidate_utc_offset(employee_emails, location)
        card_meta = {"card_id": str(card_id), "candidate_name": candidate_name}

        results = {
            "status": "first_day_processed",
            "card_id": card_id,
            "actions": []
        }
        
        # === БЛОК 1: ПИСЬМА ===
        
        # 1.1. Велком-письмо новичку — в 08:00 по времени кандидата в день его выхода
        welcome_at = self._schedule_at_local_time(
            start_date_obj, hour=8, utc_offset_hours=utc_offset
        )
        logger.info(
            f"📧 Постановка в очередь велком-письма новичку: {candidate_name} "
            f"→ {', '.join(employee_emails[:2])}, "
            f"отправка в 08:00 UTC{utc_offset:+d} = {welcome_at.strftime('%d.%m.%Y %H:%M UTC')}"
        )
        
        welcome_email_success = await self.offer_emails.enqueue_welcome_email(
            kaiten_user_id=user_id,
            to_emails=employee_emails,
            scheduled_at_utc=welcome_at,
            candidate_name=candidate_name,
            manager_name=manager_name_full,
            hrbp_name=hrbp_name,
            recruiter_name=recruiter_name,
            kdp_specialist=kdp_specialist,
            metadata=card_meta,
        )
        
        if welcome_email_success:
            logger.info(f"✅ Велком-письмо поставлено в очередь на {welcome_at.strftime('%d.%m.%Y %H:%M UTC')}")
            results["actions"].append("welcome_email_queued")
        else:
            logger.error(f"❌ Ошибка постановки велком-письма в очередь")
            await self.alert_service.alert_action_failed(
                user_id, str(card_id), candidate_name,
                action_description="постановка в очередь приветственного письма новичку",
                column_name="Первый день",
                recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
        
        # 1.2. Опрос «Как прошёл первый день» — в 17:00 по времени кандидата в день выхода
        feedback_at = self._schedule_at_local_time(start_date_obj, hour=17, utc_offset_hours=utc_offset)
        logger.info(
            f"📝 Постановка в очередь опроса о первом дне: "
            f"отправка в 17:00 UTC{utc_offset:+d} = {feedback_at.strftime('%d.%m.%Y %H:%M UTC')}"
        )

        first_day_feedback_success = await self.offer_emails.enqueue_first_day_feedback_email(
            kaiten_user_id=user_id,
            to_emails=employee_emails,
            scheduled_at_utc=feedback_at,
            candidate_name=candidate_name,
            recruiter_name=recruiter_name,
            metadata=card_meta,
        )
        
        if first_day_feedback_success:
            logger.info(f"✅ Опрос о первом дне поставлен в очередь на {feedback_at.strftime('%d.%m.%Y %H:%M UTC')}")
            results["actions"].append("first_day_feedback_queued")
        else:
            logger.error(f"❌ Ошибка постановки опроса о первом дне в очередь")
            await self.alert_service.alert_action_failed(
                user_id, str(card_id), candidate_name,
                action_description="постановка в очередь опроса о первом дне",
                column_name="Первый день",
                recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
        
        # 1.3. Письмо руководителю о системе опросов адаптации — в 10:00 по времени кандидата в день выхода
        if manager_emails:
            logger.info(f"📧 Постановка в очередь письма-введения в систему опросов адаптации руководителю:")
            logger.info(f"   • Руководитель: {manager_name}")
            logger.info(f"   • Сотрудник: {candidate_name}")
            logger.info(f"   • Дата выхода: {start_date_formatted}")
            
            # Вычисляем дату первого опроса (через 1 неделю)
            first_survey_date_obj = start_date_obj + timedelta(days=7)
            first_survey_date = first_survey_date_obj.strftime("%d.%m.%Y")
            intro_at = self._schedule_at_local_time(
                start_date_obj, hour=10, utc_offset_hours=utc_offset
            )
            logger.info(
                f"📨 Письмо-введение в систему опросов: "
                f"отправка в 10:00 UTC{utc_offset:+d} = {intro_at.strftime('%d.%m.%Y %H:%M UTC')}"
            )
            
            adaptation_intro_success = await self.offer_emails.enqueue_adaptation_survey_introduction_email(
                kaiten_user_id=user_id,
                to_emails=manager_emails,
                scheduled_at_utc=intro_at,
                manager_name=manager_name,
                candidate_name=candidate_name,
                first_survey_date=first_survey_date,
                recruiter_name=recruiter_name,
                metadata=card_meta,
            )
            
            if adaptation_intro_success:
                logger.info(f"✅ Письмо-введение в систему опросов поставлено в очередь руководителю")
                results["actions"].append("adaptation_survey_intro_queued")
            else:
                logger.error(f"❌ Ошибка постановки письма-введения в очередь")
                results["actions"].append("adaptation_survey_intro_failed")
                await self.alert_service.alert_action_failed(
                    user_id, str(card_id), candidate_name,
                    action_description="постановка в очередь письма-введения в систему опросов руководителю",
                    column_name="Первый день",
                    recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
        
        # === БЛОК 2: ВСТРЕЧИ ===
        
        # 2.1. Создаем встречу "Как проходит твоя адаптация" через 7 дней
        meeting_date_obj = start_date_obj + timedelta(days=7)
        meeting_date = meeting_date_obj.strftime("%d.%m.%Y")
        if meeting_date_obj < datetime.now():
            meeting_date = datetime.now().strftime("%d.%m.%Y")
            logger.info(f"📅 Идеальная дата встречи прошла, ставим в ближайший слот: {meeting_date}")
        
        # Собираем всех участников встречи
        meeting_attendees = []
        meeting_attendees.extend(employee_emails)
        if hrbp_emails:
            meeting_attendees.extend(hrbp_emails)
        
        logger.info(f"📅 Создание встречи 'Как проходит твоя адаптация':")
        logger.info(f"   • Дата встречи: {meeting_date} (через 7 дней)")
        logger.info(f"   • Участники: {', '.join(meeting_attendees)}")
        
        meeting_title = f"💬 Как проходит адаптация: {candidate_name}"
        meeting_description = f"""Встреча по адаптации сотрудника через неделю после выхода

👤 Сотрудник: {candidate_name}
💼 Должность: {position}
🎯 HRBP: {hrbp_name}
📅 Дата выхода: {start_date_obj.strftime('%d.%m.%Y')}

📋 Повестка встречи:
1. Первые впечатления от работы в компании
2. Вопросы по процессам и процедурам
3. Сложности и барьеры, с которыми столкнулся
4. Обратная связь по первым задачам
5. Ожидания на ближайшую неделю

🎯 Цель: 
• Узнать первые впечатления сотрудника
• Помочь с решением возникших вопросов
• Скорректировать процесс адаптации при необходимости
• Создать комфортную атмосферу для дальнейшей работы

💬 Формат: Неформальная беседа, обмен впечатлениями
⏱ Длительность: 30 минут

Пожалуйста, подготовьтесь:
• Сотруднику: подумать о своих первых впечатлениях, вопросах
• HRBP: вопросы по процессам адаптации и интеграции
"""
        
        meeting_success = await self.calendar_client.create_onboarding_meeting(
            kaiten_user_id=user_id,
            meeting_title=meeting_title,
            meeting_description=meeting_description,
            meeting_attendees=meeting_attendees,
            target_date=meeting_date,
            meeting_time="16:00",
            meeting_duration=30,
            flexible_scheduling=True
        )
        
        if meeting_success:
            logger.info(f"✅ Встреча 'Как проходит адаптация' создана на {meeting_date}")
            results["actions"].append("adaptation_meeting_created")
            results["meeting_date"] = meeting_date
        else:
            logger.error(f"❌ Ошибка создания встречи в календаре")
            results["actions"].append("meeting_creation_failed")
            await self.alert_service.alert_meeting_failed(
                user_id, str(card_id), candidate_name, "как проходит адаптация (первая неделя)",
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
        
        if results["actions"]:
            return results
        else:
            logger.error(f"❌ Ни одно действие не выполнено успешно")
            return None
    
    async def _handle_first_week(self, payload: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Логика в колонке 'Первая неделя' - Встреча с HR через 3 недели + опрос руководителя"""
        logger.info(f"📅 Онбординг: обработка колонки 'Первая неделя'")
        
        data = payload.get("data", {})
        card_data = data.get("old", {})
        
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        # Проверяем наличие структурированного описания
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id} не содержит структурированных данных")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id, str(card_id), "Первая неделя",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        # Парсим данные из описания карточки
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        # Извлекаем нужные данные
        candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Сотрудник")
        position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
        manager_name = CardDataParser.extract_first_name(
            CardDataParser.get_field(parsed_data, "manager_name", "Руководитель")
        )
        hrbp_name = CardDataParser.get_field(parsed_data, "hrbp_name", "HRBP")
        recruiter_name = CardDataParser.get_field(parsed_data, "recruiter_name", "HR менеджер")
        
        # Получаем дату выхода сотрудника
        start_date_raw = CardDataParser.get_field(parsed_data, "start_date")
        if not start_date_raw:
            logger.warning(f"⚠️ Дата выхода не указана в карточке, пропускаем")
            await self.alert_service.alert_start_date_missing(
                user_id,
                str(card_id),
                candidate_name,
                "Первая неделя",
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None
        
        try:
            # Парсим дату из формата YYYY-MM-DD
            start_date_obj = datetime.strptime(start_date_raw, "%Y-%m-%d")
        except ValueError:
            logger.warning(f"⚠️ Неверный формат даты '{start_date_raw}', ожидается YYYY-MM-DD")
            await self.alert_service.alert_start_date_invalid_format(
                user_id,
                str(card_id),
                candidate_name,
                "Первая неделя",
                start_date_raw,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None

        # Часовой пояс кандидата — из DWH по email, затем геокодинг по локации
        employee_emails = CardDataParser.get_email_list(parsed_data, "employee_email")
        location = CardDataParser.get_field(parsed_data, "location", "").strip()
        utc_offset = await self._resolve_candidate_utc_offset(employee_emails, location)
        
        results = {
            "status": "first_week_processed",
            "card_id": card_id,
            "actions": []
        }
        
        # === БЛОК 1: ПИСЬМО (ОПРОС РУКОВОДИТЕЛЯ) ===
        
        # 1.1. ОПРОС РУКОВОДИТЕЛЯ ПОСЛЕ 1 НЕДЕЛИ РАБОТЫ
        manager_emails = CardDataParser.get_email_list(parsed_data, "manager_email")
        
        if manager_emails:
            logger.info(f"📊 Постановка в очередь опроса руководителю после 1 недели:")
            logger.info(f"   • Руководитель: {manager_name}")
            logger.info(f"   • Сотрудник: {candidate_name}")
            week_one_at = self._schedule_at_local_time(
                start_date_obj + timedelta(days=7),
                hour=10,
                utc_offset_hours=utc_offset,
            )
            logger.info(
                f"📨 Опрос руководителю после 1 недели: "
                f"10:00 UTC{utc_offset:+d} = {week_one_at.strftime('%d.%m.%Y %H:%M UTC')}"
            )
            
            week_one_survey_success = await self.offer_emails.enqueue_manager_survey_one_week_email(
                kaiten_user_id=user_id,
                to_emails=manager_emails,
                scheduled_at_utc=week_one_at,
                manager_name=manager_name,
                candidate_name=candidate_name,
                recruiter_name=recruiter_name,
                metadata={"card_id": str(card_id), "candidate_name": candidate_name},
            )
            
            if week_one_survey_success:
                logger.info(f"✅ Опрос после 1 недели поставлен в очередь руководителю")
                results["actions"].append("week_one_survey_queued")
            else:
                logger.error(f"❌ Ошибка постановки опроса после 1 недели в очередь")
                results["actions"].append("week_one_survey_failed")
                await self.alert_service.alert_action_failed(
                    user_id, str(card_id), candidate_name,
                    action_description="постановка в очередь опроса руководителю после 1 недели",
                    column_name="Первая неделя",
                    recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
        
        # === БЛОК 2: ВСТРЕЧА ===
        
        # 2.1. ВСТРЕЧА С HR ЧЕРЕЗ 3 НЕДЕЛИ
        meeting_date_obj = start_date_obj + timedelta(days=21)
        meeting_date = meeting_date_obj.strftime("%d.%m.%Y")
        if meeting_date_obj < datetime.now():
            meeting_date = datetime.now().strftime("%d.%m.%Y")
            logger.info(f"📅 Идеальная дата встречи прошла, ставим в ближайший слот: {meeting_date}")
        
        # Email участников встречи
        if not employee_emails:
            logger.warning(f"⚠️ Рабочий email сотрудника не найден в карточке {card_id}, пропускаем встречу через 3 недели")
            await self.alert_service.alert_employee_email_missing(
                user_id, str(card_id), candidate_name,
                recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                skipped_actions="встреча через 3 недели",
            )
            results["actions"].append("meeting_skipped_no_employee_email")
        else:
            manager_emails = CardDataParser.get_email_list(parsed_data, "manager_email")
            hrbp_emails = CardDataParser.get_email_list(parsed_data, "hrbp_email")

            # Собираем всех участников встречи
            meeting_attendees = []
            meeting_attendees.extend(employee_emails)
            if manager_emails:
                meeting_attendees.extend(manager_emails)
            if hrbp_emails:
                meeting_attendees.extend(hrbp_emails)

            logger.info(f"📅 Создание встречи через 3 недели:")
            logger.info(f"   • Сотрудник: {candidate_name}")
            logger.info(f"   • Должность: {position}")
            logger.info(f"   • Дата выхода: {start_date_obj.strftime('%d.%m.%Y')}")
            logger.info(f"   • Дата встречи: {meeting_date} (через 3 недели)")
            logger.info(f"   • Участники: {', '.join(meeting_attendees)}")

            # Создаем встречу в календаре
            meeting_title = f"📝 Встреча по адаптации через 3 недели: {candidate_name}"
            meeting_description = f"""Встреча по адаптации сотрудника через 3 недели после выхода

👤 Сотрудник: {candidate_name}
💼 Должность: {position}
👔 Руководитель: {manager_name}
🎯 HRBP: {hrbp_name}
📅 Дата выхода: {start_date_obj.strftime('%d.%m.%Y')}

📋 Повестка встречи:
1. Обсуждение первых впечатлений и адаптации
2. Обратная связь от сотрудника о первых неделях работы
3. Вопросы и сложности, с которыми столкнулся сотрудник
4. Обсуждение взаимодействия с командой
5. Планы на ближайший месяц адаптации

🎯 Цель: 
• Оценить процесс адаптации сотрудника
• Выявить возможные проблемы на раннем этапе
• Скорректировать план адаптации при необходимости
• Поддержать сотрудника в период вхождения в должность

💬 Формат: Неформальная беседа, обмен впечатлениями
⏱ Длительность: 30 минут

Пожалуйста, подготовьтесь:
• Сотруднику: подумать о своих первых впечатлениях, вопросах
• Руководителю: обратная связь о первых результатах работы
• HRBP: вопросы по процессам адаптации и интеграции
"""

            meeting_success = await self.calendar_client.create_onboarding_meeting(
                kaiten_user_id=user_id,
                meeting_title=meeting_title,
                meeting_description=meeting_description,
                meeting_attendees=meeting_attendees,
                target_date=meeting_date,
                meeting_time="16:00",
                meeting_duration=30,
                flexible_scheduling=True
            )

            if meeting_success:
                logger.info(f"✅ Встреча через 3 недели создана на {meeting_date}")
                results["actions"].append("three_weeks_meeting_created")
                results["meeting_date"] = meeting_date
            else:
                logger.error(f"❌ Ошибка создания встречи в календаре")
                results["actions"].append("meeting_creation_failed")
                await self.alert_service.alert_meeting_failed(
                    user_id, str(card_id), candidate_name, "встреча через 3 недели (первая неделя)",
                    CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
        if results["actions"]:
            return results
        else:
            logger.error(f"❌ Ни одно действие не выполнено успешно")
            return None

    async def _handle_first_month(self, payload: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Логика в колонке 'Первый месяц' - Встреча через 1.5 месяца + письмо с шаблоном + опрос руководителя"""
        logger.info(f"📅 Онбординг: обработка колонки 'Первый месяц'")
        
        data = payload.get("data", {})
        card_data = data.get("old", {})
        
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        # Проверяем наличие структурированного описания
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id} не содержит структурированных данных")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id, str(card_id), "Первый месяц",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        # Парсим данные из описания карточки
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        # Извлекаем нужные данные
        candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Сотрудник")
        position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
        manager_name = CardDataParser.extract_first_name(
            CardDataParser.get_field(parsed_data, "manager_name", "Руководитель")
        )
        hrbp_name = CardDataParser.get_field(parsed_data, "hrbp_name", "HRBP")
        recruiter_name = CardDataParser.get_field(parsed_data, "recruiter_name", "HR менеджер")
        
        # Получаем дату выхода сотрудника
        start_date_raw = CardDataParser.get_field(parsed_data, "start_date")
        if not start_date_raw:
            logger.warning(f"⚠️ Дата выхода не указана в карточке, пропускаем")
            await self.alert_service.alert_start_date_missing(
                user_id,
                str(card_id),
                candidate_name,
                "Первый месяц",
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None
        
        try:
            # Парсим дату из формата YYYY-MM-DD
            start_date_obj = datetime.strptime(start_date_raw, "%Y-%m-%d")
        except ValueError:
            logger.warning(f"⚠️ Неверный формат даты '{start_date_raw}', ожидается YYYY-MM-DD")
            await self.alert_service.alert_start_date_invalid_format(
                user_id,
                str(card_id),
                candidate_name,
                "Первый месяц",
                start_date_raw,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None

        # Часовой пояс кандидата — из DWH по email, затем геокодинг по локации
        employee_emails = CardDataParser.get_email_list(parsed_data, "employee_email")
        location = CardDataParser.get_field(parsed_data, "location", "").strip()
        utc_offset = await self._resolve_candidate_utc_offset(employee_emails, location)
        
        results = {
            "status": "first_month_processed",
            "card_id": card_id,
            "actions": []
        }
        
        # === БЛОК 1: ПИСЬМА ===
        
        # 1.1. ОПРОС РУКОВОДИТЕЛЯ ПОСЛЕ 1 МЕСЯЦА РАБОТЫ
        manager_emails = CardDataParser.get_email_list(parsed_data, "manager_email")
        
        card_meta = {"card_id": str(card_id), "candidate_name": candidate_name}

        if manager_emails:
            logger.info(f"📊 Постановка в очередь опроса руководителю после 1 месяца:")
            logger.info(f"   • Руководитель: {manager_name}")
            logger.info(f"   • Сотрудник: {candidate_name}")
            month_one_at = self._schedule_at_local_time(
                start_date_obj + timedelta(days=30),
                hour=10,
                utc_offset_hours=utc_offset,
            )
            logger.info(
                f"📨 Опрос руководителю после 1 месяца: "
                f"10:00 UTC{utc_offset:+d} = {month_one_at.strftime('%d.%m.%Y %H:%M UTC')}"
            )
            
            month_one_survey_success = await self.offer_emails.enqueue_manager_survey_one_month_email(
                kaiten_user_id=user_id,
                to_emails=manager_emails,
                scheduled_at_utc=month_one_at,
                manager_name=manager_name,
                candidate_name=candidate_name,
                recruiter_name=recruiter_name,
                metadata=card_meta,
            )
            
            if month_one_survey_success:
                logger.info(f"✅ Опрос после 1 месяца поставлен в очередь руководителю")
                results["actions"].append("month_one_survey_queued")
            else:
                logger.error(f"❌ Ошибка постановки опроса после 1 месяца в очередь")
                results["actions"].append("month_one_survey_failed")
                await self.alert_service.alert_action_failed(
                    user_id, str(card_id), candidate_name,
                    action_description="постановка в очередь опроса руководителю после 1 месяца",
                    column_name="Первый месяц",
                    recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
        
        # 1.2. ПИСЬМО С ИНСТРУКЦИЕЙ 'МИНИ-ПРЕЗЕНТАЦИЯ'
        if not employee_emails:
            logger.warning(f"⚠️ Рабочий email сотрудника не найден в карточке {card_id}, пропускаем письмо и встречу по мини-презентации")
            await self.alert_service.alert_employee_email_missing(
                user_id, str(card_id), candidate_name,
                recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                skipped_actions="письмо с инструкцией «Мини-презентация» и встреча через 1.5 месяца",
            )
        else:
            # Email руководителя для копии
            manager_emails = CardDataParser.get_email_list(parsed_data, "manager_email")

            # Email HRBP для копии
            hrbp_emails = CardDataParser.get_email_list(parsed_data, "hrbp_email")

            # Собираем email для копии
            cc_emails = []
            if manager_emails:
                cc_emails.extend(manager_emails)
            if hrbp_emails:
                cc_emails.extend(hrbp_emails)

            logger.info(f"📧 Отправка письма с инструкцией 'Мини-презентация':")
            logger.info(f"   • Сотрудник: {candidate_name}")
            logger.info(f"   • Должность: {position}")

            # Готовим вложения (мини-презентация)
            attachments = ["emails/templates/files/welcome_presentation.pptx"]

            # Извлекаем только имена для письма
            candidate_first_name = CardDataParser.extract_first_name(candidate_name)
            hrbp_first_name = CardDataParser.extract_first_name(hrbp_name)
            instruction_at = self._schedule_at_local_time(
                start_date_obj + timedelta(days=30),
                hour=9,
                utc_offset_hours=utc_offset,
            )
            logger.info(
                f"📨 Письмо с инструкцией 'Мини-презентация': "
                f"09:00 UTC{utc_offset:+d} = {instruction_at.strftime('%d.%m.%Y %H:%M UTC')}"
            )

            # Ставим письмо с инструкцией в очередь (вложение хранится в БД как base64)
            instruction_email_success = await self.offer_emails.enqueue_final_adaptation_meeting_email(
                kaiten_user_id=user_id,
                to_emails=employee_emails,
                scheduled_at_utc=instruction_at,
                candidate_name=candidate_first_name,
                manager_name=manager_name,
                recruiter_name=recruiter_name,
                hrbp_name=hrbp_first_name,
                cc_emails=cc_emails if cc_emails else None,
                attachment_paths=attachments,
                metadata=card_meta,
            )

            if instruction_email_success:
                logger.info(f"✅ Письмо с инструкцией 'Мини-презентация' поставлено в очередь")
                results["actions"].append("instruction_email_queued")
            else:
                logger.error(f"❌ Ошибка постановки письма с инструкцией в очередь")
                await self.alert_service.alert_action_failed(
                    user_id, str(card_id), candidate_name,
                    action_description="постановка в очередь письма с инструкцией «Мини-презентация»",
                    column_name="Первый месяц",
                    recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )

            # === БЛОК 2: ВСТРЕЧИ ===

            # 2.1. СОЗДАЕМ ВСТРЕЧУ В КАЛЕНДАРЕ (через 1.5 месяца)
            meeting_date_obj = start_date_obj + timedelta(days=45)
            meeting_date = meeting_date_obj.strftime("%d.%m.%Y")
            if meeting_date_obj < datetime.now():
                meeting_date = datetime.now().strftime("%d.%m.%Y")
                logger.info(f"📅 Идеальная дата встречи прошла, ставим в ближайший слот: {meeting_date}")

            # Собираем всех участников встречи
            meeting_attendees = []
            meeting_attendees.extend(employee_emails)
            if manager_emails:
                meeting_attendees.extend(manager_emails)
            if hrbp_emails:
                meeting_attendees.extend(hrbp_emails)

            logger.info(f"📅 Создание встречи через 1.5 месяца:")
            logger.info(f"   • Дата встречи: {meeting_date}")
            logger.info(f"   • Участники: {', '.join(meeting_attendees)}")

            meeting_title = f"🎯 Мини-презентация итогов адаптации: {candidate_name}"
            meeting_description = f"""Промежуточная встреча по адаптации сотрудника

👤 Сотрудник: {candidate_name}
💼 Должность: {position}
👔 Руководитель: {manager_name}
🎯 HRBP: {hrbp_name}
📅 Дата выхода: {start_date_obj.strftime('%d.%m.%Y')}

📋 Повестка встречи:
1. Обсуждение первых результатов работы
2. Обратная связь от сотрудника о процессе адаптации
3. Вопросы и сложности, которые возникли
4. Планы на следующий месяц адаптации
5. Подготовка к финальной встрече (мини-презентация)

🎯 Цель: Оценить прогресс адаптации и скорректировать план при необходимости

⏱ Длительность: 45 минут
"""

            meeting_success = await self.calendar_client.create_onboarding_meeting(
                kaiten_user_id=user_id,
                meeting_title=meeting_title,
                meeting_description=meeting_description,
                meeting_attendees=meeting_attendees,
                target_date=meeting_date,
                meeting_time="15:00",
                meeting_duration=45,
                flexible_scheduling=True
            )

            if meeting_success:
                logger.info(f"✅ Встреча через 1.5 месяца создана на {meeting_date}")
                results["actions"].append("one_and_half_month_meeting_created")
                results["meeting_date"] = meeting_date
            else:
                logger.error(f"❌ Ошибка создания встречи в календаре")
                results["actions"].append("meeting_creation_failed")
                await self.alert_service.alert_meeting_failed(
                    user_id, str(card_id), candidate_name, "встреча через 1.5 месяца",
                    CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
        if results["actions"]:
            return results
        else:
            logger.error(f"❌ Ни одно действие не выполнено успешно")
            return None

    async def _handle_second_month(self, payload: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Логика в колонке 'Второй месяц' - Встреча с HR и руководителем через 3 месяца + опрос руководителя"""
        logger.info(f"📅 Онбординг: обработка колонки 'Второй месяц' - планирование встречи и опрос руководителя")
        
        data = payload.get("data", {})
        card_data = data.get("old", {})
        
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        # Проверяем наличие структурированного описания
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id} не содержит структурированных данных")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id, str(card_id), "Второй месяц",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        # Парсим данные из описания карточки
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        # Извлекаем нужные данные
        candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Сотрудник")
        position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
        manager_name = CardDataParser.extract_first_name(
            CardDataParser.get_field(parsed_data, "manager_name", "Руководитель")
        )
        hrbp_name = CardDataParser.get_field(parsed_data, "hrbp_name", "HRBP")
        recruiter_name = CardDataParser.get_field(parsed_data, "recruiter_name", "HR менеджер")
        
        # Получаем дату выхода сотрудника
        start_date_raw = CardDataParser.get_field(parsed_data, "start_date")
        if not start_date_raw:
            logger.warning(f"⚠️ Дата выхода не указана в карточке, пропускаем")
            await self.alert_service.alert_start_date_missing(
                user_id,
                str(card_id),
                candidate_name,
                "Второй месяц",
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None
        
        try:
            # Парсим дату из формата YYYY-MM-DD
            start_date_obj = datetime.strptime(start_date_raw, "%Y-%m-%d")
        except ValueError:
            logger.warning(f"⚠️ Неверный формат даты '{start_date_raw}', ожидается YYYY-MM-DD")
            await self.alert_service.alert_start_date_invalid_format(
                user_id,
                str(card_id),
                candidate_name,
                "Второй месяц",
                start_date_raw,
                CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
            return None

        # Часовой пояс кандидата — из DWH по email, затем геокодинг по локации
        employee_emails = CardDataParser.get_email_list(parsed_data, "employee_email")
        location = CardDataParser.get_field(parsed_data, "location", "").strip()
        utc_offset = await self._resolve_candidate_utc_offset(employee_emails, location)
        
        results = {
            "status": "second_month_processed",
            "card_id": card_id,
            "actions": []
        }
        
        # === БЛОК 1: ПИСЬМО (ОПРОС РУКОВОДИТЕЛЯ) ===
        
        # 1.1. ОПРОС РУКОВОДИТЕЛЯ ПОСЛЕ 2 МЕСЯЦЕВ РАБОТЫ
        manager_emails = CardDataParser.get_email_list(parsed_data, "manager_email")
        
        if manager_emails:
            logger.info(f"📊 Постановка в очередь опроса руководителю после 2 месяцев:")
            logger.info(f"   • Руководитель: {manager_name}")
            logger.info(f"   • Сотрудник: {candidate_name}")
            month_two_at = self._schedule_at_local_time(
                start_date_obj + timedelta(days=60),
                hour=10,
                utc_offset_hours=utc_offset,
            )
            logger.info(
                f"📨 Опрос руководителю после 2 месяцев: "
                f"10:00 UTC{utc_offset:+d} = {month_two_at.strftime('%d.%m.%Y %H:%M UTC')}"
            )
            
            month_two_survey_success = await self.offer_emails.enqueue_manager_survey_two_month_email(
                kaiten_user_id=user_id,
                to_emails=manager_emails,
                scheduled_at_utc=month_two_at,
                manager_name=manager_name,
                candidate_name=candidate_name,
                recruiter_name=recruiter_name,
                metadata={"card_id": str(card_id), "candidate_name": candidate_name},
            )
            
            if month_two_survey_success:
                logger.info(f"✅ Опрос после 2 месяцев поставлен в очередь руководителю")
                results["actions"].append("month_two_survey_queued")
            else:
                logger.error(f"❌ Ошибка постановки опроса после 2 месяцев в очередь")
                results["actions"].append("month_two_survey_failed")
                await self.alert_service.alert_action_failed(
                    user_id, str(card_id), candidate_name,
                    action_description="постановка в очередь опроса руководителю после 2 месяцев",
                    column_name="Второй месяц",
                    recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
        
        if results["actions"]:
            return results
        else:
            logger.error(f"❌ Ни одно действие не выполнено успешно")
            return None

    async def _handle_passed_probation(self, payload: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Логика в колонке 'Прошел ИС' - Письмо с поздравлением сотруднику + опрос руководителя по завершенному найму"""
        logger.info(f"🎉 Онбординг: сотрудник прошел испытательный срок!")
        
        data = payload.get("data", {})
        card_data = data.get("old", {})
        
        card_id = card_data.get("id", "")
        card_description = card_data.get("description", "")
        
        # Проверяем наличие структурированного описания
        if not card_description or "| **№** | **Вопрос** | **Ответ** |" not in card_description:
            logger.warning(f"⚠️ Карточка {card_id} не содержит структурированных данных")
            _parsed = CardDataParser.parse_card_description(card_description or "")
            await self.alert_service.alert_card_structured_data_missing(
                user_id, str(card_id), "Прошел ИС",
                CardDataParser.get_email_list(_parsed, "recruiter_email"),
            )
            return None
        
        # Парсим данные из описания карточки
        parsed_data = CardDataParser.parse_card_description(card_description)
        
        # Извлекаем нужные данные
        candidate_name = CardDataParser.get_field(parsed_data, "candidate_name", "Сотрудник")
        position = CardDataParser.get_field(parsed_data, "position", "Должность не указана")
        recruiter_name = CardDataParser.get_field(parsed_data, "recruiter_name", "HR менеджер")
        manager_name = CardDataParser.extract_first_name(
            CardDataParser.get_field(parsed_data, "manager_name", "Руководитель")
        )
        
        # Email сотрудника (рабочая почта) - основной получатель
        employee_emails = CardDataParser.get_email_list(parsed_data, "employee_email")
        if not employee_emails:
            logger.warning(f"⚠️ Рабочий email сотрудника не найден в карточке {card_id}")
            await self.alert_service.alert_employee_email_missing(
                user_id, str(card_id), candidate_name,
                recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                skipped_actions="письмо с поздравлением с прохождением испытательного срока",
            )
            return None

        # Email руководителя - для копии и опроса
        manager_emails = CardDataParser.get_email_list(parsed_data, "manager_email")

        # Email HRBP - для копии
        hrbp_emails = CardDataParser.get_email_list(parsed_data, "hrbp_email")
        
        # Собираем все email для копии
        cc_emails = []
        if manager_emails:
            cc_emails.extend(manager_emails)
        if hrbp_emails:
            cc_emails.extend(hrbp_emails)
        
        results = {
            "status": "probation_passed_processed",
            "card_id": card_id,
            "actions": []
        }
        
        # === БЛОК 1: ПИСЬМА ===
        
        card_meta = {"card_id": str(card_id), "candidate_name": candidate_name}

        # 1.1. Поздравление сотруднику
        logger.info(f"📧 Постановка в очередь поздравления с прохождением ИС:")
        logger.info(f"   • Сотрудник: {candidate_name}")
        logger.info(f"   • Должность: {position}")
        
        congratulation_success = await self.offer_emails.enqueue_probation_completed_email(
            kaiten_user_id=user_id,
            to_emails=employee_emails,
            scheduled_at_utc=datetime.now(timezone.utc),
            candidate_name=candidate_name,
            recruiter_name=recruiter_name,
            cc_emails=cc_emails if cc_emails else None,
            metadata=card_meta,
        )
        
        if congratulation_success:
            logger.info(f"✅ Поздравление с прохождением ИС поставлено в очередь")
            results["actions"].append("probation_congratulations_queued")
        else:
            logger.error(f"❌ Ошибка постановки поздравления в очередь")
            results["actions"].append("probation_congratulations_failed")
            await self.alert_service.alert_action_failed(
                user_id, str(card_id), candidate_name,
                action_description="постановка в очередь поздравительного письма с прохождением ИС",
                column_name="Прошел ИС",
                recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
            )
        
        # 1.2. ОПРОС-РЕФЛЕКСИЯ РУКОВОДИТЕЛЮ ПО ЗАВЕРШЁННОМУ НАЙМУ
        if manager_emails:
            logger.info(f"📊 Постановка в очередь опроса-рефлексии руководителю по завершённому найму:")
            logger.info(f"   • Руководитель: {manager_name}")
            logger.info(f"   • Сотрудник: {candidate_name}")
            
            recruitment_feedback_success = await self.offer_emails.enqueue_manager_recruitment_feedback_email(
                kaiten_user_id=user_id,
                to_emails=manager_emails,
                scheduled_at_utc=datetime.now(timezone.utc),
                manager_name=manager_name,
                recruiter_name=recruiter_name,
                metadata=card_meta,
            )
            
            if recruitment_feedback_success:
                logger.info(f"✅ Опрос-рефлексия руководителю поставлен в очередь")
                results["actions"].append("recruitment_feedback_survey_queued")
            else:
                logger.error(f"❌ Ошибка постановки опроса-рефлексии в очередь")
                results["actions"].append("recruitment_feedback_survey_failed")
                await self.alert_service.alert_action_failed(
                    user_id, str(card_id), candidate_name,
                    action_description="постановка в очередь опроса-рефлексии руководителю по завершённому найму",
                    column_name="Прошел ИС",
                    recruiter_emails=CardDataParser.get_email_list(parsed_data, "recruiter_email"),
                )
        
        if results["actions"]:
            return results
        else:
            logger.error(f"❌ Ни одно действие не выполнено успешно")
            return None