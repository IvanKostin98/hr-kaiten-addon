import imaplib
import smtplib
from email import encoders
from typing import List, Optional, Dict, Any
from loguru import logger
import pytz
import socket
import asyncio
import urllib3

from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email.mime.image import MIMEImage
from datetime import datetime

# Отключаем предупреждения о небезопасных HTTPS запросах для внутреннего Airflow
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class YandexDraftClient:
    """
    Клиент для создания черновиков через IMAP
    """
    
    def __init__(self):
        self.imap_server = "imap.yandex.ru"
        self.imap_port = 993
        self.user_passwords = {}

    def add_user_credentials(self, user_email: str, app_password: str):
        """Добавление пароля приложения пользователя"""
        self.user_passwords[user_email] = app_password
        logger.info(f"✅ Добавлены учетные данные для {user_email}")

    async def create_draft(self,
                         from_email: str,
                         to_emails: List[str],
                         subject: str,
                         body: str,
                         cc_emails: Optional[List[str]] = None,
                         bcc_emails: Optional[List[str]] = None,
                         attachments: Optional[List[Dict]] = None,
                         inline_images: Optional[List[Dict]] = None,
                         is_html: bool = False) -> bool:
        """
        Создание черновика в Яндекс.Почте через IMAP
        inline_images: List[Dict] - список словарей {'cid': 'image-id', 'content': bytes, 'filename': 'img.png'}
        """
        try:
            if from_email not in self.user_passwords:
                logger.error(f"❌ Не найден пароль приложения для {from_email}")
                return False

            msg = self._create_message(from_email, to_emails, subject, body, cc_emails, bcc_emails, attachments, inline_images, is_html)
            return await self._save_as_draft_imap(from_email, msg)

        except Exception as e:
            logger.error(f"❌ Ошибка создания черновика: {e}")
            return False

    async def _save_as_draft_imap(self, from_email: str, msg: MIMEMultipart) -> bool:
        """Сохранение письма как черновика через IMAP"""
        max_retries = 3
        for attempt in range(max_retries):
            try:
                mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
                mail.login(from_email, self.user_passwords[from_email])
                mail.select('Drafts')
                
                mail.append('Drafts', '\\Draft', imaplib.Time2Internaldate(datetime.now(pytz.UTC)), msg.as_bytes())
                mail.close()
                mail.logout()
                
                logger.info(f"✅ Черновик создан для {from_email}")
                return True
                
            except (imaplib.IMAP4.abort, ConnectionError, socket.error) as e:
                logger.warning(f"⚠️ Ошибка подключения IMAP (попытка {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)  # Экспоненциальная задержка
                    continue
                logger.error(f"❌ Не удалось создать черновик после {max_retries} попыток")
                return False
            except Exception as e:
                logger.error(f"❌ Ошибка IMAP: {e}")
                return False

    def _create_message(self, from_email: str, to_emails: List[str], subject: str, body: str,
                       cc_emails: Optional[List[str]] = None, bcc_emails: Optional[List[str]] = None,
                       attachments: Optional[List[Dict]] = None, inline_images: Optional[List[Dict]] = None,
                       is_html: bool = False) -> MIMEMultipart:
        """Создание MIME сообщения"""
        msg = MIMEMultipart('related') if inline_images else MIMEMultipart()
        msg['From'] = from_email
        msg['To'] = ', '.join(to_emails)
        msg['Subject'] = subject
        
        if cc_emails:
            msg['Cc'] = ', '.join(cc_emails)
        if bcc_emails:
            msg['Bcc'] = ', '.join(bcc_emails)

        # Поддержка HTML или обычного текста
        msg.attach(MIMEText(body, 'html' if is_html else 'plain', 'utf-8'))

        # Встроенные изображения (для cid:xxx в HTML)
        if inline_images:
            for image in inline_images:
                self._add_inline_image(msg, image)

        # Обычные вложения
        if attachments:
            for attachment in attachments:
                self._add_attachment(msg, attachment)
        
        return msg

    def _add_inline_image(self, msg: MIMEMultipart, image: Dict):
        """Добавление встроенного изображения (inline) с Content-ID"""
        try:
            # Пытаемся определить тип изображения
            filename = image.get('filename', 'image.png')
            
            if filename.endswith('.png'):
                maintype, subtype = 'image', 'png'
            elif filename.endswith(('.jpg', '.jpeg')):
                maintype, subtype = 'image', 'jpeg'
            elif filename.endswith('.gif'):
                maintype, subtype = 'image', 'gif'
            else:
                maintype, subtype = 'application', 'octet-stream'
            
            img_part = MIMEBase(maintype, subtype)
            img_part.set_payload(image['content'])
            encoders.encode_base64(img_part)
            img_part.add_header('Content-ID', f'<{image["cid"]}>')
            img_part.add_header('Content-Disposition', 'inline', filename=filename)
            msg.attach(img_part)
        except Exception as e:
            logger.error(f"❌ Ошибка добавления встроенного изображения: {e}")

    def _add_attachment(self, msg: MIMEMultipart, attachment: Dict):
        """Добавление вложения"""
        try:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(attachment['content'])
            encoders.encode_base64(part)
            part.add_header(
                'Content-Disposition',
                f'attachment; filename="{attachment["filename"]}"'
            )
            msg.attach(part)
            logger.info(f"📎 Вложение добавлено: {attachment['filename']}")
        except Exception as e:
            logger.error(f"❌ Ошибка добавления вложения: {e}")

    async def create_calendar_event(self, user_email: str, app_password: str,
                                event_title: str, event_description: str,
                                attendees: List[str], start_time: datetime,
                                end_time: datetime) -> bool:
        """Создать событие в календаре через IMAP"""
        try:
            if user_email not in self.user_passwords:
                self.add_user_credentials(user_email, app_password)
            
            # Подключаемся к IMAP
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(user_email, self.user_passwords[user_email])
            
            # Создаем папку Calendar если нет
            try:
                mail.select('Calendar')
            except:
                mail.create('Calendar')
                mail.select('Calendar')
            
            # Создаем iCalendar контент
            ical_content = self._create_ical_content(
                user_email, event_title, event_description,
                attendees, start_time, end_time
            )
            
            # Создаем сообщение для календаря
            msg = MIMEMultipart('mixed')
            msg['From'] = user_email
            msg['To'] = user_email
            msg['Subject'] = event_title
            
            # Добавляем iCalendar вложение
            ical_part = MIMEBase('text', 'calendar')
            ical_part.set_payload(ical_content)
            ical_part.add_header('Content-Type', 'text/calendar; charset=UTF-8; method=REQUEST')
            ical_part.add_header('Content-Disposition', 'attachment; filename="event.ics"')
            encoders.encode_base64(ical_part)
            msg.attach(ical_part)
            
            # Отправляем в папку Calendar
            mail.append('Calendar', '', imaplib.Time2Internaldate(0), msg.as_bytes())
            mail.close()
            mail.logout()
            
            logger.info(f"✅ Событие создано в календаре {user_email}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Ошибка создания события в календаре: {e}")
            return False

    def _create_ical_content(self, organizer_email: str, title: str, description: str,
                        attendees: List[str], start_time: datetime, end_time: datetime) -> str:
        """Создать iCalendar контент"""
        start_str = start_time.strftime("%Y%m%dT%H%M%SZ")
        end_str = end_time.strftime("%Y%m%dT%H%M%SZ")
        created_str = datetime.now(pytz.UTC).strftime("%Y%m%dT%H%M%SZ")
        
        ical_content = f"""BEGIN:VCALENDAR
    VERSION:2.0
    PRODID:-//Kaiten Integration//RU
    CALSCALE:GREGORIAN
    METHOD:REQUEST
    BEGIN:VEVENT
    UID:{created_str}@kaiten.example.com
    DTSTAMP:{created_str}
    DTSTART:{start_str}
    DTEND:{end_str}
    SUMMARY:{title}
    DESCRIPTION:{description}
    ORGANIZER:MAILTO:{organizer_email}
    STATUS:CONFIRMED
    SEQUENCE:0
    """
        
        for attendee in attendees:
            ical_content += f"ATTENDEE:MAILTO:{attendee}\n"
        
        ical_content += """END:VEVENT
    END:VCALENDAR"""
        
        return ical_content


class YandexSendClient:
    """
    Клиент для отправки писем через SMTP
    """
    
    def __init__(self):
        self.smtp_server = "smtp.yandex.ru"
        self.smtp_port = 587
        self.user_passwords = {}

    def add_user_credentials(self, user_email: str, app_password: str):
        """Добавление пароля приложения пользователя"""
        self.user_passwords[user_email] = app_password
        logger.info(f"✅ Добавлены учетные данные для {user_email}")

    async def send_email(self,
                       from_email: str,
                       to_emails: List[str],
                       subject: str,
                       body: str,
                       cc_emails: Optional[List[str]] = None,
                       bcc_emails: Optional[List[str]] = None,
                       attachments: Optional[List[Dict]] = None,
                       is_html: bool = False) -> bool:
        """
        Отправка письма через SMTP
        """
        try:
            if from_email not in self.user_passwords:
                logger.error(f"❌ Не найден пароль приложения для {from_email}")
                return False

            msg = self._create_message(from_email, to_emails, subject, body, cc_emails, bcc_emails, attachments, is_html)
            return await self._send_via_smtp(from_email, to_emails + (cc_emails or []) + (bcc_emails or []), msg)

        except Exception as e:
            logger.error(f"❌ Ошибка отправки письма: {e}")
            return False

    async def _send_via_smtp(self, from_email: str, all_recipients: List[str], msg: MIMEMultipart) -> bool:
        """Отправка письма через SMTP"""
        try:
            server = smtplib.SMTP(self.smtp_server, self.smtp_port)
            server.starttls()
            server.login(from_email, self.user_passwords[from_email])
            server.sendmail(from_email, all_recipients, msg.as_string())
            server.quit()
            
            logger.info(f"✅ Письмо отправлено от {from_email}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Ошибка SMTP: {e}")
            return False

    def _create_message(self, from_email: str, to_emails: List[str], subject: str, body: str,
                       cc_emails: Optional[List[str]] = None, bcc_emails: Optional[List[str]] = None,
                       attachments: Optional[List[Dict]] = None, is_html: bool = False) -> MIMEMultipart:
        """Создание MIME сообщения"""
        msg = MIMEMultipart()
        msg['From'] = from_email
        msg['To'] = ', '.join(to_emails)
        msg['Subject'] = subject
        
        if cc_emails:
            msg['Cc'] = ', '.join(cc_emails)
        if bcc_emails:
            msg['Bcc'] = ', '.join(bcc_emails)

        # Поддержка HTML или обычного текста
        msg.attach(MIMEText(body, 'html' if is_html else 'plain', 'utf-8'))

        if attachments:
            for attachment in attachments:
                self._add_attachment(msg, attachment)
        
        return msg

    def _add_attachment(self, msg: MIMEMultipart, attachment: Dict):
        """Добавление вложения"""
        try:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(attachment['content'])
            encoders.encode_base64(part)
            part.add_header(
                'Content-Disposition',
                f'attachment; filename="{attachment["filename"]}"'
            )
            msg.attach(part)
            logger.info(f"📎 Вложение добавлено: {attachment['filename']}")
        except Exception as e:
            logger.error(f"❌ Ошибка добавления вложения: {e}")


class YandexScheduledSendClient:
    """
    Клиент для отложенной отправки писем через Apache Airflow
    Создает разовые задачи в Airflow которые выполняются в указанное время
    """
    
    def __init__(self, airflow_api_url: str, airflow_username: str, airflow_token: str, airflow_password: Optional[str] = None):
        """
        Args:
            airflow_api_url: URL Airflow API (например, https://airflow.example.com/api/v2)
                            В Airflow 3.x используется /api/v2 вместо /api/v1
            airflow_username: Имя пользователя для Airflow API
            airflow_token: JWT токен (получается через POST /auth/token) или пароль для Basic Auth
            airflow_password: Пароль пользователя (опционально, для автоматического получения JWT токена)
        """
        # Убеждаемся что используется /api/v2 (Airflow 3.x)
        api_url = airflow_api_url.rstrip('/')
        if '/api/v1' in api_url:
            api_url = api_url.replace('/api/v1', '/api/v2')
        elif '/api/' not in api_url:
            # Если нет /api/, добавляем /api/v2
            api_url = f"{api_url}/api/v2"
        
        self.airflow_api_url = api_url
        self.airflow_base_url = api_url.replace('/api/v2', '')  # Базовый URL для /auth/token
        self.airflow_username = airflow_username
        self.airflow_token = airflow_token
        self.airflow_password = airflow_password
        self.dag_id = "scheduled_email_sender"
    
    def _get_jwt_token(self) -> Optional[str]:
        """
        Получить JWT токен через API /auth/token (Airflow 3.x Simple Auth Manager)
        
        Returns:
            JWT токен или None если не удалось получить
        """
        if not self.airflow_password:
            return None
        
        try:
            import requests
            
            url = f"{self.airflow_base_url}/auth/token"
            response = requests.post(
                url,
                json={
                    "username": self.airflow_username,
                    "password": self.airflow_password
                },
                headers={"Content-Type": "application/json"},
                verify=False
            )
            
            # Принимаем 200 (OK) и 201 (Created)
            if response.status_code in [200, 201]:
                try:
                    token_data = response.json()
                    # Пробуем разные возможные поля для токена
                    jwt_token = (
                        token_data.get("access_token") or 
                        token_data.get("token") or 
                        token_data.get("accessToken") or
                        token_data.get("jwt_token")
                    )
                    
                    # Если токен - строка напрямую
                    if not jwt_token and isinstance(token_data, str):
                        jwt_token = token_data
                    
                    if jwt_token:
                        logger.info("✅ JWT токен получен через /auth/token")
                        return jwt_token
                    else:
                        logger.warning(f"⚠️ Токен не найден в ответе: {token_data}")
                        return None
                except Exception as e:
                    logger.warning(f"⚠️ Ошибка парсинга ответа: {e}, Response: {response.text[:200]}")
                    return None
            else:
                logger.warning(f"⚠️ Не удалось получить JWT токен: {response.status_code}")
                logger.warning(f"   Response: {response.text[:200]}")
                return None
                
        except Exception as e:
            logger.warning(f"⚠️ Ошибка получения JWT токена: {e}")
            return None
        
    async def schedule_email(self,
                           from_email: str,
                           to_emails: List[str],
                           subject: str,
                           body: str,
                           send_at: datetime,
                           cc_emails: Optional[List[str]] = None,
                           bcc_emails: Optional[List[str]] = None,
                           is_html: bool = False,
                           email_type: Optional[str] = None,
                           metadata: Optional[Dict[str, Any]] = None) -> bool:
        """
        Запланировать отправку письма на указанное время через Airflow
        
        БЕЗОПАСНОСТЬ:
        - Пароли НЕ передаются через API
        - Пароли хранятся в Airflow Variables (зашифровано)
        - Через API передается только from_email
        
        Args:
            from_email: Email отправителя (пароль берется из Airflow Variable 'hr_yandex_smtp_accounts')
            to_emails: Список получателей
            subject: Тема письма
            body: Тело письма
            send_at: Дата и время отправки (datetime object)
            cc_emails: Список копий
            bcc_emails: Список скрытых копий
            is_html: HTML формат письма
            email_type: Тип письма для удобного поиска в UI (например, 'welcome', 'reminder', 'first_day')
            metadata: Дополнительные метаданные для поиска (card_id, candidate_id, candidate_name и т.д.)
            
        Returns:
            True если задача успешно создана
        """
        try:
            import requests
            import uuid
            import re
            
            # Генерируем информативный ID для запуска
            # Извлекаем имя первого получателя для удобства
            recipient_name = "unknown"
            if to_emails:
                # Берем часть до @ из первого email
                email_part = to_emails[0].split('@')[0]
                recipient_name = re.sub(r'[^a-z0-9]', '', email_part.lower())[:15]
                recipient_name = recipient_name if recipient_name else "unknown"
            
            # Формируем Run ID с типом письма
            type_prefix = f"{email_type}_" if email_type else ""
            timestamp = int(send_at.timestamp())
            unique_suffix = uuid.uuid4().hex[:6]
            run_id = f"email_{type_prefix}{recipient_name}_{timestamp}_{unique_suffix}"
            
            # Преобразуем send_at в UTC если нет timezone
            if send_at.tzinfo is None:
                send_at_utc = pytz.UTC.localize(send_at)
            else:
                send_at_utc = send_at.astimezone(pytz.UTC)
            
            # ВАЖНО: logical_date должен быть текущим временем (не будущим!)
            # Airflow не позволяет создавать DAG Run с logical_date в будущем
            # Реальное время отправки передаем в conf['send_at']
            current_time_utc = datetime.now(pytz.UTC)
            logical_date_str = current_time_utc.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'
            
            # Формат времени отправки для DAG (в UTC)
            send_at_iso = send_at_utc.isoformat()
            
            # Подготавливаем данные для Airflow с метаданными
            # ВАЖНО: app_password НЕ передается - берется из Airflow Variables в DAG
            conf_data = {
                "from_email": from_email,
                "to_emails": to_emails,
                "subject": subject,
                "body": body,
                "cc_emails": cc_emails or [],
                "bcc_emails": bcc_emails or [],
                "is_html": is_html,
                "email_type": email_type or "general",
                "scheduled_at": current_time_utc.isoformat(),  # Когда запланировано
                "send_at": send_at_iso  # Когда нужно отправить (в UTC)
            }
            
            # Добавляем пользовательские метаданные
            if metadata:
                conf_data.update(metadata)
            
            dag_run_data = {
                "dag_run_id": run_id,
                "logical_date": logical_date_str,
                "conf": conf_data
            }
            
            # Отправляем запрос в Airflow API
            url = f"{self.airflow_api_url}/dags/{self.dag_id}/dagRuns"
            
            # Определяем способ аутентификации
            headers = {"Content-Type": "application/json"}
            
            # Пытаемся получить JWT токен если есть пароль
            jwt_token = self._get_jwt_token() if self.airflow_password else None
            
            if jwt_token:
                # Используем JWT токен (Bearer)
                headers["Authorization"] = f"Bearer {jwt_token}"
                auth = None
                logger.debug("🔑 Используется JWT токен (Bearer)")
            elif self.airflow_token:
                # Используем Basic Auth с токеном/паролем
                auth = (self.airflow_username, self.airflow_token)
                logger.debug("🔑 Используется Basic Auth")
            else:
                logger.error("❌ Нет токена или пароля для аутентификации")
                return False
            
            response = requests.post(
                url,
                json=dag_run_data,
                auth=auth,
                headers=headers,
                verify=False  # Отключаем проверку SSL для внутреннего Airflow
            )
            
            if response.status_code in [200, 201]:
                logger.info(f"✅ Письмо запланировано на {send_at.strftime('%Y-%m-%d %H:%M:%S')}")
                logger.info(f"   • Run ID: {run_id}")
                logger.info(f"   • Тип: {email_type or 'general'}")
                logger.info(f"   • От: {from_email}")
                logger.info(f"   • Кому: {', '.join(to_emails)}")
                logger.info(f"   • Тема: {subject}")
                if metadata:
                    logger.debug(f"   • Метаданные: {metadata}")
                return True
            else:
                logger.error(f"❌ Ошибка создания задачи в Airflow: {response.status_code}")
                logger.error(f"   Response: {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"❌ Ошибка планирования письма: {e}")
            return False
    
    def check_dag_exists(self) -> bool:
        """Проверить существование DAG в Airflow"""
        try:
            import requests
            
            url = f"{self.airflow_api_url}/dags/{self.dag_id}"
            
            # Определяем способ аутентификации
            headers = {}
            jwt_token = self._get_jwt_token() if self.airflow_password else None
            
            if jwt_token:
                headers["Authorization"] = f"Bearer {jwt_token}"
                auth = None
            else:
                auth = (self.airflow_username, self.airflow_token)
            
            response = requests.get(
                url,
                auth=auth,
                headers=headers,
                verify=False  # Отключаем проверку SSL для внутреннего Airflow
            )
            
            if response.status_code == 200:
                logger.info(f"✅ DAG {self.dag_id} существует в Airflow")
                return True
            else:
                logger.warning(f"⚠️ DAG {self.dag_id} не найден в Airflow")
                logger.warning(f"   Создайте DAG файл в папке /dags на сервере Airflow")
                return False
                
        except Exception as e:
            logger.error(f"❌ Ошибка проверки DAG: {e}")
            return False