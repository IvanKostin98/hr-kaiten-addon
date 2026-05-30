import base64
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional, Tuple
from loguru import logger
from emails.yandex_email_client import YandexDraftClient, YandexSendClient
from core.config import settings
from services.alert_system import AlertService, AlertContext
from handlers.card_data_parser import CardDataParser


class EmailAction:
    """Базовый класс для создания писем"""

    def __init__(self, draft_client: YandexDraftClient, send_client: Optional[YandexSendClient] = None):
        self.draft_client = draft_client
        self.send_client = send_client or YandexSendClient()
        self.user_mapping = settings.user_mapping
        self.alert_service = AlertService(self.send_client)
    
    def get_user_credentials(self, kaiten_user_id: str) -> Optional[Dict[str, str]]:
        """Получить email и пароль пользователя"""
        return self.user_mapping.get(str(kaiten_user_id))
    
    async def create_draft_email(self, 
                     kaiten_user_id: str,
                     to_emails: List[str],
                     template_name: str,
                     template_vars: Dict[str, str],
                     cc_emails: Optional[List[str]] = None,
                     attachments: Optional[List[str]] = None,
                     is_html: bool = False) -> bool:
        """Создать черновик письма по шаблону для конкретного пользователя"""
        try:
            # Получаем данные пользователя
            user_data = self.get_user_credentials(kaiten_user_id)
            if not user_data:
                logger.error(f"❌ Не найдены данные пользователя {kaiten_user_id}")
                return False
            
            from_email = user_data["yandex_email"]
            app_password = user_data["app_email_password"]
            
            # Добавляем учетные данные ТОЛЬКО для этого пользователя
            self.draft_client.add_user_credentials(from_email, app_password)
            
            # Загружаем шаблон
            subject, body = self._load_template(template_name, template_vars, is_html)
            
            # Загружаем вложения если есть
            attachment_data = []
            if attachments:
                for attachment_path in attachments:
                    if os.path.exists(attachment_path):
                        with open(attachment_path, 'rb') as f:
                            attachment_data.append({
                                'filename': os.path.basename(attachment_path),
                                'content': f.read()
                            })
            
            # Загружаем только те inline-изображения, что реально есть в шаблоне
            inline_images = []
            if is_html:
                inline_images = self._load_inline_images(template_name, html_body=body)
            
            # Создаем черновик
            ok = await self.draft_client.create_draft(
                from_email=from_email,
                to_emails=to_emails,
                subject=subject,
                body=body,
                cc_emails=cc_emails,
                attachments=attachment_data,
                inline_images=inline_images,
                is_html=is_html
            )
            if not ok:
                await self.alert_service.send_alert(
                    kaiten_user_id=kaiten_user_id,
                    title="Черновик письма не создан",
                    human_message="Не удалось создать черновик в Яндекс.Почте. Проверьте доступ по IMAP и учётные данные.",
                    context=AlertContext(
                        service="kaiten-webhook",
                        operation="create_draft",
                        extra={"template": template_name, "to": to_emails},
                    ),
                )
            return ok

        except Exception as e:
            logger.error(f"❌ Ошибка создания черновика письма: {e}")
            await self.alert_service.send_alert(
                kaiten_user_id=kaiten_user_id,
                title="Черновик письма не создан",
                human_message="При создании черновика произошла ошибка. Проверьте шаблон, вложения и доступ к почте.",
                exc=e,
                context=AlertContext(
                    service="kaiten-webhook",
                    operation="create_draft",
                    extra={"template": template_name, "to": to_emails},
                ),
            )
            return False
    
    async def send_email(self, 
                     kaiten_user_id: str,
                     to_emails: List[str],
                     template_name: str,
                     template_vars: Dict[str, str],
                     cc_emails: Optional[List[str]] = None,
                     bcc_emails: Optional[List[str]] = None,
                     attachments: Optional[List[str]] = None,
                     is_html: bool = False) -> bool:
        """Отправить письмо по шаблону для конкретного пользователя"""
        try:
            # Получаем данные пользователя
            user_data = self.get_user_credentials(kaiten_user_id)
            if not user_data:
                logger.error(f"❌ Не найдены данные пользователя {kaiten_user_id}")
                return False
            
            from_email = user_data["yandex_email"]
            app_password = user_data["app_email_password"]
            
            # Добавляем учетные данные ТОЛЬКО для этого пользователя
            self.send_client.add_user_credentials(from_email, app_password)
            
            # Загружаем шаблон
            subject, body = self._load_template(template_name, template_vars, is_html)
            
            # Загружаем вложения если есть
            attachment_data = []
            if attachments:
                for attachment_path in attachments:
                    if os.path.exists(attachment_path):
                        with open(attachment_path, 'rb') as f:
                            attachment_data.append({
                                'filename': os.path.basename(attachment_path),
                                'content': f.read()
                            })
            
            # Отправляем письмо (без встроенных изображений для send_email)
            ok = await self.send_client.send_email(
                from_email=from_email,
                to_emails=to_emails,
                subject=subject,
                body=body,
                cc_emails=cc_emails,
                bcc_emails=bcc_emails,
                attachments=attachment_data,
                is_html=is_html
            )
            if not ok:
                await self.alert_service.send_alert(
                    kaiten_user_id=kaiten_user_id,
                    title="Письмо не отправлено",
                    human_message="Не удалось отправить письмо через SMTP. Проверьте учётные данные и доступность почты.",
                    context=AlertContext(
                        service="kaiten-webhook",
                        operation="send_email",
                        extra={"template": template_name, "to": to_emails},
                    ),
                )
            return ok

        except Exception as e:
            logger.error(f"❌ Ошибка отправки письма: {e}")
            await self.alert_service.send_alert(
                kaiten_user_id=kaiten_user_id,
                title="Письмо не отправлено",
                human_message="При отправке письма произошла ошибка. Проверьте шаблон, адресатов и доступ к SMTP.",
                exc=e,
                context=AlertContext(
                    service="kaiten-webhook",
                    operation="send_email",
                    extra={"template": template_name, "to": to_emails},
                ),
            )
            return False
    
    def _load_template(self, template_name: str, variables: Dict[str, str], is_html: bool = False) -> tuple:
        """Загрузить шаблон из файла и подставить переменные"""
        template_path = f"emails/templates/html/{template_name}"
        
        if not os.path.exists(template_path):
            logger.error(f"❌ Шаблон не найден: {template_path}")
            return "Тема письма", "Текст письма"
        
        with open(template_path, 'r', encoding='utf-8') as f:
            content = f.read().strip()
        
        # Для HTML - вся структура, для TXT - первая строка тема
        if is_html:
            # Загружаем CSS если есть
            css_path = os.path.join(os.path.dirname(template_path), "../../style.css")
            css_content = ""
            if os.path.exists(css_path):
                with open(css_path, 'r', encoding='utf-8') as css_file:
                    css_content = css_file.read()
            
            # Подставляем CSS в плейсхолдер
            content = content.replace("/* {{ css_content }} */", css_content)
            
            # Определяем тему в зависимости от шаблона
            if "offer_to_candidate" in template_path:
                subject = f"Предложение о работе в Example Company"
            elif "candidate_declined_offer" in template_path:
                subject = "До новых встреч в Example Corp!"
            elif "manager_candidate_declined" in template_path:
                candidate_name = variables.get('candidate_name', '')
                subject = f"Отказ {candidate_name} от оффера — ищем дальше!"
            elif (
                "new_employee_first_day_moscow" in template_path
                or "new_employee_first_day_omsk" in template_path
                or "new_employee_first_day_remote" in template_path
                or "new_employee_first_day_plant_b" in template_path
                or "new_employee_first_day_plant_a" in template_path
            ):
                start_date = variables.get('start_date', '')
                subject = f"Ждем тебя завтра в Example Company"
            elif "manager_candidate_accepted" in template_path:
                candidate_name = variables.get('candidate_name', '')
                subject = f"Отличные новости: {candidate_name} принял оффер!"
            elif "medical/medical_plant_b" in template_path or "medical/medical_plant_a" in template_path:
                subject = "Твой следующий шаг в Example Corp — медосмотр"
            elif "medical_check" in template_path:
                subject = "Твой следующий шаг в Example Corp — медосмотр"
            elif "medical_referral" in template_path or "sanitary_minimum" in template_path:
                subject = "Направление на медосмотр от Example Company"
            elif "first_steps" in template_path:
                subject = "Подготовка к старту в Example Corp: твои первые шаги"
            elif "adaptation_first_day_feedback" in template_path:
                subject = "Твой первый день в Example Corp: поделись впечатлениями!"
            elif "adaptation_final_meeting" in template_path:
                subject = "Ждём тебя на финальной встрече по адаптации! 🎯"
            elif "adaptation_probation_completed_survey_manager_one_week" in template_path:
                subject = "Как твой новичок?"
            elif "adaptation_probation_completed_survey_manager_one_month" in template_path:
                subject = "Как твой новичок спустя месяц?"
            elif "adaptation_probation_completed_survey_manager_two_month" in template_path:
                subject = "Как твой новичек спустя 2 месяца?"
            elif "adaptation_probation_completed" in template_path:
                subject = "Поздравляем с окончанием испытательного срока!"
            elif "welcome_new_employee" in template_path:
                subject = f"Добро пожаловать в Example Corp!"
            elif "candidate_status_reminder" in template_path:
                subject = f"Напоминание о статусе кандидата"
            elif "offer_approval_request" in template_path:
                subject = f"Согласование оффера: {variables.get('candidate_name', '')}"
            elif "pass_request" in template_path:
                candidate_name = variables.get('candidate_name', '')
                subject = f"Подготовка пропуска для {candidate_name}"
            elif "workplace_request" in template_path:
                candidate_name = variables.get('candidate_name', '')
                start_date = variables.get('start_date', '')
                subject = f"Подготовка рабочего места для {candidate_name} с {start_date}"
            elif "hr_notification" in template_path:
                candidate_name = variables.get('candidate_name', '')
                start_date = variables.get('start_date', '')
                subject = f"Трудоустройство {candidate_name} с {start_date}"
            elif "manager_recruitment_feedback_survey" in template_path:
                subject = "Обратная связь по завершенному найму"
            elif "adaptation_survey_introduction_manager" in template_path:
                candidate_name = variables.get('candidate_name', '')
                subject = f"Как мы будем собирать обратную связь об адаптации {candidate_name}."
            else:
                subject = f"Оффер от Example Corp - {variables.get('position', '')}"
            body = self._render_template(content, variables)
        else:
            lines = content.split('\n')
            subject_template = lines[0]
            body_template = '\n'.join(lines[1:])
            subject = self._render_template(subject_template, variables)
            body = self._render_template(body_template, variables)  # ← ИСПРАВИЛ ОПЕЧАТКУ
        
        return subject, body
    
    def _render_template(self, template: str, variables: Dict[str, str]) -> str:
        """Подставить переменные в шаблон"""
        result = template
        for key, value in variables.items():
            result = result.replace(f"{{{key}}}", value)
        return result
    
    def _load_inline_images(self, template_name: str, html_body: str = "") -> List[Dict[str, Any]]:
        """Загрузить только те inline-изображения, на которые есть cid:-ссылки в html_body.
        Незагруженные cid:-изображения не добавляются в письмо и не всплывают как вложения."""
        inline_images = []
        images_dir = "emails/templates/images"
        
        if not os.path.exists(images_dir):
            logger.warning(f"⚠️ Папка с изображениями не найдена: {images_dir}")
            return inline_images
        
        image_files = {
            'logo-company.png': 'logo-company',
            'hero-pattern.png': 'hero-pattern',
            'illustration-team.png': 'illustration-team',
            'the_first_steps.png': 'the_first_steps',
            'first_day.jpg': 'first_day',
            'end_adaptation.png': 'end_adaptation'
        }
        
        for filename, cid in image_files.items():
            if html_body and f"cid:{cid}" not in html_body:
                continue
            img_path = os.path.join(images_dir, filename)
            if os.path.exists(img_path):
                try:
                    with open(img_path, 'rb') as f:
                        inline_images.append({
                            'cid': cid,
                            'content': f.read(),
                            'filename': filename
                        })
                    logger.debug(f"🖼️ Загружено изображение: {filename}")
                except Exception as e:
                    logger.warning(f"⚠️ Не удалось загрузить {filename}: {e}")
        
        return inline_images

    # ------------------------------------------------------------------
    # Очередь отложенной отправки через Airflow
    # ------------------------------------------------------------------

    # Карта CID-ов к именам файлов и mime-типам (синхронизирована с _load_inline_images)
    _CID_IMAGE_MAP: Dict[str, Tuple[str, str]] = {
        "logo-company":          ("logo-company.png",          "image/png"),
        "hero-pattern":      ("hero-pattern.png",       "image/png"),
        "illustration-team": ("illustration-team.png",  "image/png"),
        "the_first_steps":   ("the_first_steps.png",    "image/png"),
        "first_day":         ("first_day.jpg",          "image/jpeg"),
        "end_adaptation":    ("end_adaptation.png",     "image/png"),
    }

    def _embed_images_as_base64(self, html_body: str) -> str:
        """
        Заменяет cid:-ссылки на base64 data-URI, чтобы HTML был самодостаточным
        при хранении в очереди и последующей отправке через Airflow DAG.
        """
        images_dir = "emails/templates/images"
        result = html_body
        for cid, (filename, mime) in self._CID_IMAGE_MAP.items():
            if f"cid:{cid}" not in result:
                continue
            img_path = os.path.join(images_dir, filename)
            if not os.path.exists(img_path):
                logger.warning(f"⚠️ Изображение не найдено при встраивании: {img_path}")
                continue
            with open(img_path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("ascii")
            result = result.replace(f"cid:{cid}", f"data:{mime};base64,{b64}")
        return result

    def render_email(
        self,
        kaiten_user_id: str,
        template_name: str,
        template_vars: Dict[str, str],
    ) -> Tuple[str, str, str]:
        """
        Рендерит шаблон без отправки.
        Возвращает (from_email, subject, html_body) — изображения встроены как base64.
        """
        user_data = self.get_user_credentials(kaiten_user_id)
        if not user_data:
            raise ValueError(f"Данные пользователя {kaiten_user_id!r} не найдены в USER_MAPPING")
        from_email = user_data["yandex_email"]
        subject, html_body = self._load_template(template_name, template_vars, is_html=True)
        html_body = self._embed_images_as_base64(html_body)
        return from_email, subject, html_body

    @property
    def _email_queue(self) -> Any:
        """Ленивая инициализация EmailQueueService (создаётся один раз на экземпляр класса)."""
        if not hasattr(self, "_email_queue_instance"):
            from services.airflow.email_queue import EmailQueueService
            self._email_queue_instance = EmailQueueService()
        return self._email_queue_instance

    async def enqueue_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        template_name: str,
        template_vars: Dict[str, str],
        scheduled_at_utc: datetime,
        cc_emails: Optional[List[str]] = None,
        bcc_emails: Optional[List[str]] = None,
        email_type: Optional[str] = None,
        metadata: Optional[dict] = None,
        external_id: Optional[str] = None,
        attachment_paths: Optional[List[str]] = None,
    ) -> bool:
        """
        Рендерит шаблон и ставит письмо в очередь отложенной отправки через Airflow DAG.
        Поведение идентично create_draft_email / send_email, но без IMAP/SMTP.
        """
        try:
            from_email, subject, html_body = self.render_email(
                kaiten_user_id, template_name, template_vars
            )
            self._email_queue.enqueue(
                from_email=from_email,
                to_emails=to_emails,
                subject=subject,
                body=html_body,
                scheduled_at_utc=scheduled_at_utc,
                cc_emails=cc_emails,
                bcc_emails=bcc_emails,
                is_html=True,
                email_type=email_type,
                metadata=metadata,
                external_id=external_id,
                attachment_paths=attachment_paths,
            )
            return True
        except Exception as e:
            logger.error(f"❌ Ошибка постановки письма в очередь [{email_type}]: {e}")
            await self.alert_service.send_alert(
                kaiten_user_id=kaiten_user_id,
                title="Письмо не поставлено в очередь",
                human_message=(
                    f"При постановке письма [{email_type}] в очередь Airflow "
                    f"произошла ошибка. Письмо не будет отправлено."
                ),
                exc=e,
                context=AlertContext(
                    service="kaiten-webhook",
                    operation="enqueue_email",
                    extra={"template": template_name, "to": to_emails},
                ),
            )
            return False

class OfferEmailAction(EmailAction):
    """
    Класс для писем связанных с офферами
    
    Все методы create_* создают черновики писем (используют create_draft_email).
    
    Для переключения на автоматическую отправку писем:
    1. Переименуй метод: create_* → send_*
    2. Замени в методе: create_draft_email → send_email
    3. Обнови docstring: "Создать черновик" → "Отправить письмо"
    
    Пример:
        # Было (черновик):
        async def create_offer_email(...):
            return await self.create_draft_email(...)
        
        # Стало (отправка):
        async def send_offer_email(...):
            return await self.send_email(...)
    """

    @staticmethod
    def _to_fi(full_name: str) -> str:
        """Преобразовать ФИО в формат 'Фамилия Имя'."""
        if not full_name:
            return ""
        parts = str(full_name).strip().split()
        if len(parts) >= 2:
            return f"{parts[0]} {parts[1]}"
        return parts[0]
    
    async def create_offer_email(self, 
                           kaiten_user_id: str,
                           to_emails: List[str],
                           candidate_name: str,
                           position: str,
                           hr_name: str,
                           start_date_obj: Optional[datetime] = None) -> bool:
        """
        Создать письмо с оффером для кандидата.
        
        В position уже может быть указан отдел.
        Срок для подтверждения оффера вычисляется как:
        - по умолчанию: сегодня + 3 дня;
        - если дата выхода уже в прошлом — «до завтра» (сегодня + 1 день);
        - если дата выхода в будущем и раньше чем сегодня+3 — используется дата выхода.
        """
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        today = datetime.now()
        date_plus_three = today + timedelta(days=3)
        
        if not start_date_obj:
            deadline_date = date_plus_three
        elif start_date_obj.date() < today.date():
            # Дата выхода уже прошла — даём срок «до завтра»
            deadline_date = today + timedelta(days=1)
        elif start_date_obj.date() <= date_plus_three.date():
            deadline_date = start_date_obj
        else:
            deadline_date = date_plus_three
        
        # Форматируем дату в русском формате: "15 января 2025"
        months_ru = {
            1: "января", 2: "февраля", 3: "марта", 4: "апреля",
            5: "мая", 6: "июня", 7: "июля", 8: "августа",
            9: "сентября", 10: "октября", 11: "ноября", 12: "декабря"
        }
        date_plus_three_str = f"{deadline_date.day} {months_ru[deadline_date.month]} {deadline_date.year}"
        
        template_vars = {
            "candidate_first_name": candidate_first_name,
            "candidate_name": candidate_name,
            "position": position,
            "hr_name": hr_name,
            "date_plus_tree": date_plus_three_str
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="offer/offer_to_candidate.html",
            template_vars=template_vars,
            attachments=None,
            is_html=True
        )
    
    async def create_candidate_declined_email(self,
                                             kaiten_user_id: str,
                                             to_emails: List[str],
                                             candidate_name: str,
                                             hr_name: str) -> bool:
        """Создать письмо кандидату при отказе от оффера"""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_first_name": candidate_first_name,
            "candidate_name": candidate_name,
            "hr_name": hr_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="declined/candidate_declined_offer.html",
            template_vars=template_vars,
            attachments=None,
            is_html=True
        )
    
    async def create_manager_candidate_declined_email(self,
                                                     kaiten_user_id: str,
                                                     to_emails: List[str],
                                                     manager_name: str,
                                                     candidate_name: str,
                                                     decline_reason: str,
                                                     hr_name: str) -> bool:
        """Создать черновик письма руководителю при отказе кандидата"""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "decline_reason": decline_reason,
            "hr_name": hr_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="declined/manager_candidate_declined.html",
            template_vars=template_vars,
            attachments=None,
            is_html=True
        )
    
    async def create_new_employee_first_day_moscow_email(self,
                                                  kaiten_user_id: str,
                                                  to_emails: List[str],
                                                  candidate_name: str,
                                                  start_date: str,
                                                  position: str,
                                                  arrival_time: str,
                                                  hr_name: str,
                                                  kdp_specialist: str,
                                                  manager_name: str,
                                                  hrbp_name: str,
                                                  recruiter_name: str) -> bool:
        """Создать черновик письма новому сотруднику о первом рабочем дне"""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "start_date": start_date,
            "position": position,
            "arrival_time": arrival_time,
            "hr_name": hr_name,
            "kdp_specialist": kdp_specialist,
            "manager_name": manager_name,
            "hrbp_name": hrbp_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/new_employee_first_day_moscow.html",
            template_vars=template_vars,
            attachments=None,
            is_html=True
        )
    
    async def create_new_employee_first_day_omsk_email(self,
                                                  kaiten_user_id: str,
                                                  to_emails: List[str],
                                                  candidate_name: str,
                                                  start_date: str,
                                                  position: str,
                                                  arrival_time: str,
                                                  hr_name: str,
                                                  kdp_specialist: str,
                                                  manager_name: str,
                                                  hrbp_name: str,
                                                  recruiter_name: str) -> bool:
        """Создать черновик письма новому сотруднику о первом рабочем дне"""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "start_date": start_date,
            "position": position,
            "arrival_time": arrival_time,
            "hr_name": hr_name,
            "kdp_specialist": kdp_specialist,
            "manager_name": manager_name,
            "hrbp_name": hrbp_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/new_employee_first_day_omsk.html",
            template_vars=template_vars,
            attachments=None,
            is_html=True
        )
    
    async def create_new_employee_first_day_remote_email(self,
                                                  kaiten_user_id: str,
                                                  to_emails: List[str],
                                                  candidate_name: str,
                                                  start_date: str,
                                                  kdp_specialist: str,
                                                  manager_name: str,
                                                  recruiter_name: str) -> bool:
        """Создать черновик письма новому сотруднику о первом рабочем дне (удалённый режим)"""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_first_name": candidate_first_name,
            "start_date": start_date,
            "kdp_specialist": kdp_specialist,
            "manager_name": manager_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/new_employee_first_day_remote.html",
            template_vars=template_vars,
            attachments=None,
            is_html=True
        )

    async def create_new_employee_first_day_plant_b_email(self,
                                                  kaiten_user_id: str,
                                                  to_emails: List[str],
                                                  candidate_name: str,
                                                  start_date: str,
                                                  position: str,
                                                  arrival_time: str,
                                                  hr_name: str,
                                                  kdp_specialist: str,
                                                  manager_name: str,
                                                  hrbp_name: str,
                                                  recruiter_name: str) -> bool:
        """Создать черновик письма новому сотруднику о первом рабочем дне (Plant B)."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "start_date": start_date,
            "position": position,
            "arrival_time": arrival_time,
            "hr_name": hr_name,
            "kdp_specialist": kdp_specialist,
            "manager_name": manager_name,
            "hrbp_name": hrbp_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/new_employee_first_day_plant_b.html",
            template_vars=template_vars,
            attachments=None,
            is_html=True
        )

    async def create_new_employee_first_day_plant_a_email(self,
                                                  kaiten_user_id: str,
                                                  to_emails: List[str],
                                                  candidate_name: str,
                                                  start_date: str,
                                                  position: str,
                                                  arrival_time: str,
                                                  hr_name: str,
                                                  kdp_specialist: str,
                                                  manager_name: str,
                                                  hrbp_name: str,
                                                  recruiter_name: str) -> bool:
        """Создать черновик письма новому сотруднику о первом рабочем дне (Plant A)."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "start_date": start_date,
            "position": position,
            "arrival_time": arrival_time,
            "hr_name": hr_name,
            "kdp_specialist": kdp_specialist,
            "manager_name": manager_name,
            "hrbp_name": hrbp_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/new_employee_first_day_plant_a.html",
            template_vars=template_vars,
            attachments=None,
            is_html=True
        )
    
    async def create_manager_candidate_accepted_email(self,
                                                     kaiten_user_id: str,
                                                     to_emails: List[str],
                                                     manager_name: str,
                                                     candidate_name: str,
                                                     position: str,
                                                     start_date: str,
                                                     hr_name: str,
                                                     phone_number: str) -> bool:
        """Создать черновик письма руководителю о принятии оффера кандидатом"""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "position": position,
            "start_date": start_date,
            "hr_name": hr_name,
            "phone_number":phone_number
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="offer/manager_candidate_accepted.html",
            template_vars=template_vars,
            attachments=None,
            is_html=True
        )

    async def create_welcome_email(self, 
                              kaiten_user_id: str,
                              to_emails: List[str],
                              candidate_name: str,
                              manager_name: str,
                              hrbp_name: str,
                              recruiter_name: str,
                              kdp_specialist: str = "Специалист КДП") -> bool:
        """Создать черновик приветственного письма новому сотруднику"""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "manager_name": self._to_fi(manager_name),
            "hrbp_name": hrbp_name,
            "recruiter_name": self._to_fi(recruiter_name),
            "kdp_specialist": self._to_fi(kdp_specialist),
        }
        
        # Пока создаем черновик, потом легко переключить на send_email
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/welcome_new_employee.html",
            template_vars=template_vars,
            is_html=True
        )
    
    async def create_approval_email(self, 
                               kaiten_user_id: str,
                               to_emails: List[str],
                               candidate_name: str,
                               position: str,
                               start_date: str,
                               recruiter_name: str,
                               kaiten_card_url: str) -> bool:
        """Отправить письмо для согласования оффера"""
        template_vars = {
            "candidate_name": candidate_name,
            "position": position,
            "start_date": start_date,
            "recruiter_name": recruiter_name,
            "kaiten_card_url": kaiten_card_url
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="offer/offer_approval_request.html",
            template_vars=template_vars,
            is_html=True
        )
    
    async def create_status_reminder_email(self,
                                      kaiten_user_id: str,
                                      to_emails: List[str],
                                      candidate_name: str,
                                      position: str,
                                      stage_name: str,
                                      kaiten_card_url: str,
                                      candidate_email: str,
                                      hr_email: str,
                                      hr_name: str,
                                      sender_name: str,
                                      sender_role: str,
                                      sender_email: str) -> bool:
        """Создать черновик письма-напоминания о статусе кандидата"""
        template_vars = {
            "candidate_name": candidate_name,
            "position": position,
            "stage_name": stage_name,
            "kaiten_card_url": kaiten_card_url,
            "candidate_email": candidate_email,
            "hr_email": hr_email,
            "hr_name": hr_name,
            "sender_name": sender_name,
            "sender_role": sender_role,
            "sender_email": sender_email
        }
        
        # Пока создаем черновик, потом легко переключить на send_email
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="remind/candidate_status_reminder.html",
            template_vars=template_vars,
            is_html=True
        )
    
    async def create_first_steps_moscow_email(self,
                                         kaiten_user_id: str,
                                         to_emails: List[str],
                                         candidate_name: str,
                                         recruiter_name: str,
                                         cc_emails: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о первых шагах (Москва, офис)."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_first_name": candidate_first_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="first_steps/first_steps_moscow_office.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            is_html=True
        )

    async def create_first_steps_omsk_email(self,
                                        kaiten_user_id: str,
                                        to_emails: List[str],
                                        candidate_name: str,
                                        recruiter_name: str,
                                        cc_emails: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о первых шагах (Омск, офис)."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_first_name": candidate_first_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="first_steps/first_steps_omsk_office.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            is_html=True
        )

    async def create_first_steps_remote_email(self,
                                            kaiten_user_id: str,
                                            to_emails: List[str],
                                            candidate_name: str,
                                            recruiter_name: str,
                                            cc_emails: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о первых шагах (Удаленная работа)"""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_first_name": candidate_first_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="first_steps/first_steps_remote.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            is_html=True
        )

    async def create_first_steps_plant_b_email(self,
                                         kaiten_user_id: str,
                                         to_emails: List[str],
                                         candidate_name: str,
                                         recruiter_name: str,
                                         cc_emails: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о первых шагах (Plant B)."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_first_name": candidate_first_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="first_steps/first_steps_plant_b.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            is_html=True
        )

    async def create_first_steps_plant_a_email(self,
                                        kaiten_user_id: str,
                                        to_emails: List[str],
                                        candidate_name: str,
                                        recruiter_name: str,
                                        cc_emails: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о первых шагах (Plant A)."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_first_name": candidate_first_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="first_steps/first_steps_plant_a.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            is_html=True
        )
    
    async def create_first_day_feedback_email(self,
                                         kaiten_user_id: str,
                                         to_emails: List[str],
                                         candidate_name: str,
                                         recruiter_name: str) -> bool:
        """Создать черновик письма для обратной связи после первого дня"""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_first_day_feedback.html",
            template_vars=template_vars,
            is_html=True
        )

    async def create_final_adaptation_meeting_email(self,
                                                kaiten_user_id: str,
                                                to_emails: List[str],
                                                candidate_name: str,
                                                manager_name: str,
                                                recruiter_name: str,
                                                hrbp_name: str,
                                                cc_emails: Optional[List[str]] = None,
                                                attachments: Optional[List[str]] = None
                                                ) -> bool:
        """Создать черновик письма для финальной встречи по адаптации"""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "manager_name": manager_name,
            "recruiter_name": recruiter_name,
            "hrbp_name": hrbp_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_final_meeting_invitation.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            attachments=attachments,
            is_html=True
        )

    async def create_probation_completed_email(self,
                                          kaiten_user_id: str,
                                          to_emails: List[str],
                                          candidate_name: str,
                                          recruiter_name: str,
                                          cc_emails: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о завершении испытательного срока"""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_probation_completed.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            is_html=True
        )
    
    async def create_medical_check_clinic_email(self,
                                               kaiten_user_id: str,
                                               to_emails: List[str],
                                               candidate_name: str,
                                               recruiter_name: str,
                                               attachments: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о медосмотре в конкретной клинике"""
        template_vars = {
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="medical/medical_check_1_clinic.html",
            template_vars=template_vars,
            attachments=attachments,
            is_html=True
        )
    
    async def create_medical_check_with_memo_email(self,
                                                  kaiten_user_id: str,
                                                  to_emails: List[str],
                                                  candidate_name: str,
                                                  recruiter_name: str,
                                                  attachments: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о медосмотре с памяткой"""
        template_vars = {
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="medical/medical_check_2_with_memo.html",
            template_vars=template_vars,
            attachments=attachments,
            is_html=True
        )
    
    async def create_medical_check_any_clinic_email(self,
                                                   kaiten_user_id: str,
                                                   to_emails: List[str],
                                                   candidate_name: str,
                                                   recruiter_name: str) -> bool:
        """Создать черновик письма о медосмотре в любой клинике"""
        template_vars = {
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="medical/medical_check_3_any_clinic.html",
            template_vars=template_vars,
            is_html=True
        )
    
    async def create_medical_referral_clinic_email(self,
                                                  kaiten_user_id: str,
                                                  to_emails: List[str],
                                                  candidate_name: str,
                                                  recruiter_name: str,
                                                  attachments: Optional[List[str]] = None) -> bool:
        """Создать черновик письма с направлением в клинику"""
        template_vars = {
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="medical/medical_referral_clinic.html",
            template_vars=template_vars,
            attachments=attachments,
            is_html=True
        )
    
    async def create_sanitary_minimum_referral_email(self,
                                                    kaiten_user_id: str,
                                                    to_emails: List[str],
                                                    candidate_name: str,
                                                    recruiter_name: str,
                                                    attachments: Optional[List[str]] = None) -> bool:
        """Создать черновик письма с направлением на сан. минимум"""
        template_vars = {
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="medical/sanitary_minimum_referral.html",
            template_vars=template_vars,
            attachments=attachments,
            is_html=True
        )

    async def create_medical_plant_b_email(self,
                                      kaiten_user_id: str,
                                      to_emails: List[str],
                                      candidate_name: str,
                                      recruiter_name: str,
                                      date: str,
                                      attachments: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о медосмотре для Рузы."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "recruiter_name": recruiter_name,
            "date": date
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="medical/medical_plant_b.html",
            template_vars=template_vars,
            attachments=attachments,
            is_html=True
        )

    async def create_medical_plant_a_email(self,
                                     kaiten_user_id: str,
                                     to_emails: List[str],
                                     candidate_name: str,
                                     recruiter_name: str,
                                     date: str,
                                     attachments: Optional[List[str]] = None) -> bool:
        """Создать черновик письма о медосмотре для Plant A."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "recruiter_name": recruiter_name,
            "date": date
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="medical/medical_plant_a.html",
            template_vars=template_vars,
            attachments=attachments,
            is_html=True
        )
    
    async def create_pass_request_email(self,
                                      kaiten_user_id: str,
                                      to_emails: List[str],
                                      candidate_name: str,
                                      start_date: str,
                                      recruiter_name: str,
                                      cc_emails: Optional[List[str]] = None,
                                      attachments: Optional[List[str]] = None) -> bool:
        """Создать черновик письма с запросом на пропуск"""
        template_vars = {
            "candidate_name": candidate_name,
            "start_date": start_date,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/pass_request_new_employee.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            attachments=attachments,
            is_html=True
        )
    
    async def create_hr_notification_email(self,
                                         kaiten_user_id: str,
                                         to_emails: List[str],
                                         start_date: str,
                                         candidate_name: str,
                                         position: str,
                                         department: str,
                                         candidate_phone: str,
                                         candidate_email: str,
                                         recruiter_name: str,
                                         cc_emails: Optional[List[str]] = None) -> bool:
        """Создать черновик письма кадровику о новом сотруднике"""
        template_vars = {
            "start_date": start_date,
            "candidate_name": candidate_name,
            "position": position,
            "department": department,
            "candidate_phone": candidate_phone,
            "candidate_email": candidate_email,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/hr_notification_new_employee.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            is_html=True
        )

    async def create_workplace_request_email(self,
                                           kaiten_user_id: str,
                                           to_emails: List[str],
                                           start_date: str,
                                           candidate_name: str,
                                           position: str,
                                           department: str,
                                           manager_name: str,
                                           location: str,
                                           candidate_phone: str,
                                           candidate_email: str,
                                           recruiter_name: str,
                                           cc_emails: Optional[List[str]] = None) -> bool:
        """Создать черновик письма с запросом на подготовку рабочего места."""
        template_vars = {
            "start_date": start_date,
            "candidate_name": candidate_name,
            "position": position,
            "department": department,
            "manager_name": manager_name,
            "location": location,
            "candidate_phone": candidate_phone,
            "candidate_email": candidate_email,
            "recruiter_name": recruiter_name
        }

        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/workplace_request_new_employee.html",
            template_vars=template_vars,
            cc_emails=cc_emails,
            is_html=True
        )
    
    async def create_manager_survey_one_week_email(self,
                                                  kaiten_user_id: str,
                                                  to_emails: List[str],
                                                  manager_name: str,
                                                  candidate_name: str,
                                                  recruiter_name: str) -> bool:
        """Создать черновик письма с опросом для руководителя после 1 недели работы"""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_probation_completed_survey_manager_one_week.html",
            template_vars=template_vars,
            is_html=True
        )
    
    async def create_manager_survey_one_month_email(self,
                                                   kaiten_user_id: str,
                                                   to_emails: List[str],
                                                   manager_name: str,
                                                   candidate_name: str,
                                                   recruiter_name: str) -> bool:
        """Создать черновик письма с опросом для руководителя после 1 месяца работы"""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_probation_completed_survey_manager_one_month.html",
            template_vars=template_vars,
            is_html=True
        )
    
    async def create_manager_survey_two_month_email(self,
                                                   kaiten_user_id: str,
                                                   to_emails: List[str],
                                                   manager_name: str,
                                                   candidate_name: str,
                                                   recruiter_name: str) -> bool:
        """Создать черновик письма с опросом для руководителя после 2 месяцев работы"""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_probation_completed_survey_manager_two_month.html",
            template_vars=template_vars,
            is_html=True
        )
    
    async def create_manager_recruitment_feedback_email(self,
                                                       kaiten_user_id: str,
                                                       to_emails: List[str],
                                                       manager_name: str,
                                                       recruiter_name: str) -> bool:
        """Создать черновик письма с опросом-рефлексией для руководителя по завершенному найму"""
        template_vars = {
            "manager_name": manager_name,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/manager_recruitment_feedback_survey.html",
            template_vars=template_vars,
            is_html=True
        )
    
    async def create_adaptation_survey_introduction_email(self,
                                                         kaiten_user_id: str,
                                                         to_emails: List[str],
                                                         manager_name: str,
                                                         candidate_name: str,
                                                         first_survey_date: str,
                                                         recruiter_name: str) -> bool:
        """Создать черновик письма с введением в систему опросов адаптации"""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "first_survey_date": first_survey_date,
            "recruiter_name": recruiter_name
        }
        
        return await self.create_draft_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_survey_introduction_manager.html",
            template_vars=template_vars,
            is_html=True
        )

    # ------------------------------------------------------------------
    # Методы отложенной отправки через Airflow (enqueue_*)
    # Каждый метод зеркалит соответствующий create_*, но вместо IMAP-черновика
    # ставит письмо в очередь kaitenhr.scheduled_emails для отправки DAG-ом.
    # ------------------------------------------------------------------

    async def enqueue_welcome_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        scheduled_at_utc: datetime,
        candidate_name: str,
        manager_name: str,
        hrbp_name: str,
        recruiter_name: str,
        kdp_specialist: str = "Специалист КДП",
        metadata: Optional[dict] = None,
    ) -> bool:
        """Поставить в очередь приветственное письмо новому сотруднику."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "manager_name": self._to_fi(manager_name),
            "hrbp_name": hrbp_name,
            "recruiter_name": self._to_fi(recruiter_name),
            "kdp_specialist": self._to_fi(kdp_specialist),
        }
        return await self.enqueue_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="after_accepted/welcome_new_employee.html",
            template_vars=template_vars,
            scheduled_at_utc=scheduled_at_utc,
            email_type="welcome_new_employee",
            metadata=metadata,
        )

    async def enqueue_first_day_feedback_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        scheduled_at_utc: datetime,
        candidate_name: str,
        recruiter_name: str,
        metadata: Optional[dict] = None,
    ) -> bool:
        """Поставить в очередь опрос «Как прошёл твой первый день?» (17:00 по времени новичка)."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "recruiter_name": recruiter_name,
        }
        return await self.enqueue_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_first_day_feedback.html",
            template_vars=template_vars,
            scheduled_at_utc=scheduled_at_utc,
            email_type="first_day_feedback",
            metadata=metadata,
        )

    async def enqueue_adaptation_survey_introduction_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        scheduled_at_utc: datetime,
        manager_name: str,
        candidate_name: str,
        first_survey_date: str,
        recruiter_name: str,
        metadata: Optional[dict] = None,
    ) -> bool:
        """Поставить в очередь письмо-введение в систему опросов адаптации для руководителя."""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "first_survey_date": first_survey_date,
            "recruiter_name": recruiter_name,
        }
        return await self.enqueue_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_survey_introduction_manager.html",
            template_vars=template_vars,
            scheduled_at_utc=scheduled_at_utc,
            email_type="adaptation_survey_intro",
            metadata=metadata,
        )

    async def enqueue_manager_survey_one_week_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        scheduled_at_utc: datetime,
        manager_name: str,
        candidate_name: str,
        recruiter_name: str,
        metadata: Optional[dict] = None,
    ) -> bool:
        """Поставить в очередь опрос руководителю после 1 недели работы сотрудника."""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name,
        }
        return await self.enqueue_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_probation_completed_survey_manager_one_week.html",
            template_vars=template_vars,
            scheduled_at_utc=scheduled_at_utc,
            email_type="survey_manager_week_1",
            metadata=metadata,
        )

    async def enqueue_manager_survey_one_month_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        scheduled_at_utc: datetime,
        manager_name: str,
        candidate_name: str,
        recruiter_name: str,
        metadata: Optional[dict] = None,
    ) -> bool:
        """Поставить в очередь опрос руководителю после 1 месяца работы сотрудника."""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name,
        }
        return await self.enqueue_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_probation_completed_survey_manager_one_month.html",
            template_vars=template_vars,
            scheduled_at_utc=scheduled_at_utc,
            email_type="survey_manager_month_1",
            metadata=metadata,
        )

    async def enqueue_final_adaptation_meeting_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        scheduled_at_utc: datetime,
        candidate_name: str,
        manager_name: str,
        recruiter_name: str,
        hrbp_name: str,
        cc_emails: Optional[List[str]] = None,
        attachment_paths: Optional[List[str]] = None,
        metadata: Optional[dict] = None,
    ) -> bool:
        """Поставить в очередь письмо с инструкцией «Мини-презентация итогов адаптации»."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "manager_name": manager_name,
            "recruiter_name": recruiter_name,
            "hrbp_name": hrbp_name,
        }
        return await self.enqueue_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_final_meeting_invitation.html",
            template_vars=template_vars,
            scheduled_at_utc=scheduled_at_utc,
            cc_emails=cc_emails,
            email_type="welcome_presentation_invite",
            attachment_paths=attachment_paths,
            metadata=metadata,
        )

    async def enqueue_manager_survey_two_month_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        scheduled_at_utc: datetime,
        manager_name: str,
        candidate_name: str,
        recruiter_name: str,
        metadata: Optional[dict] = None,
    ) -> bool:
        """Поставить в очередь опрос руководителю после 2 месяцев работы сотрудника."""
        template_vars = {
            "manager_name": manager_name,
            "candidate_name": candidate_name,
            "recruiter_name": recruiter_name,
        }
        return await self.enqueue_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_probation_completed_survey_manager_two_month.html",
            template_vars=template_vars,
            scheduled_at_utc=scheduled_at_utc,
            email_type="survey_manager_month_2",
            metadata=metadata,
        )

    async def enqueue_probation_completed_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        scheduled_at_utc: datetime,
        candidate_name: str,
        recruiter_name: str,
        cc_emails: Optional[List[str]] = None,
        metadata: Optional[dict] = None,
    ) -> bool:
        """Поставить в очередь поздравление с прохождением испытательного срока."""
        candidate_first_name = CardDataParser.extract_first_name(candidate_name) or candidate_name
        template_vars = {
            "candidate_name": candidate_name,
            "candidate_first_name": candidate_first_name,
            "recruiter_name": recruiter_name,
        }
        return await self.enqueue_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/adaptation_probation_completed.html",
            template_vars=template_vars,
            scheduled_at_utc=scheduled_at_utc,
            cc_emails=cc_emails,
            email_type="probation_completed",
            metadata=metadata,
        )

    async def enqueue_manager_recruitment_feedback_email(
        self,
        kaiten_user_id: str,
        to_emails: List[str],
        scheduled_at_utc: datetime,
        manager_name: str,
        recruiter_name: str,
        metadata: Optional[dict] = None,
    ) -> bool:
        """Поставить в очередь опрос-рефлексию руководителю по завершённому найму."""
        template_vars = {
            "manager_name": manager_name,
            "recruiter_name": recruiter_name,
        }
        return await self.enqueue_email(
            kaiten_user_id=kaiten_user_id,
            to_emails=to_emails,
            template_name="adaptation/manager_recruitment_feedback_survey.html",
            template_vars=template_vars,
            scheduled_at_utc=scheduled_at_utc,
            email_type="recruitment_feedback",
            metadata=metadata,
        )