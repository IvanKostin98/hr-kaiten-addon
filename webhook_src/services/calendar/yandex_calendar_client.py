import asyncio
import aiohttp
import base64
import re
import uuid
from datetime import datetime, timedelta, date
from typing import Dict, Any, Optional, List, Set
from loguru import logger
import pytz
import holidays

from core.config import settings
from services.calendar.timezone_service import TimezoneService
from bd.connection import ConnectionPG_methods
from bd.query import QueryPG

class YandexCalendarClient:
    """Клиент для планирования встреч с учетом часовых поясов"""
    
    def __init__(self):
        self.user_mapping = settings.user_mapping
        self.timezone_service = TimezoneService()
        self.query_pg = QueryPG()
        
        self.default_meeting_duration = 30
        self.max_scheduling_attempts = 5
        self.max_meeting_retries = 3
        self.meeting_retry_delay_seconds = 2
        self.work_start = "09:00"
        self.work_end = "18:00"
        self.friday_work_end = "17:00"
        
        # Кеш для праздников из БД
        self._holidays_cache: Optional[Set[date]] = None
        # Fallback на библиотеку holidays в случае недоступности БД
        self.russian_holidays = holidays.Russia()
    
    async def create_onboarding_meeting(self,
                                  kaiten_user_id: str,
                                  meeting_title: str,
                                  meeting_description: str,
                                  meeting_attendees: List[str],
                                  target_date: str,
                                  meeting_time: str = "10:00",
                                  meeting_duration: int = 60,
                                  flexible_scheduling: bool = True,
                                  latest_date: Optional[str] = None) -> bool:
        """
        Создать встречу онбординга с учетом часовых поясов.
        
        :param latest_date: если задана (формат %d.%m.%Y), встреча будет запланирована
            не позже этой даты (используется, например, чтобы встреча по ИПА прошла
            до даты выхода сотрудника).
        """
        try:
            user_data = self.get_user_credentials(kaiten_user_id)
            if not user_data:
                logger.error(f"❌ Не найдены данные пользователя {kaiten_user_id}")
                return False
            
            organizer_email = user_data["yandex_email"]
            organizer_password = user_data["app_calendar_password"]
            
            attendees_timezones = await self._get_attendees_timezones(meeting_attendees)
            
            try:
                base_date_naive = datetime.strptime(target_date, "%d.%m.%Y")
                meeting_hour, meeting_minute = map(int, meeting_time.split(':'))
                base_date_naive = base_date_naive.replace(hour=meeting_hour, minute=meeting_minute)
                
                organizer_timezone = user_data.get("timezone", "+3")
                base_date = self._apply_timezone_offset(base_date_naive, organizer_timezone)
                
                logger.info(f"📅 Целевая дата: {base_date.strftime('%d.%m.%Y %H:%M')} (UTC{organizer_timezone})")
                logger.info(f"🌍 Часовые пояса участников: {attendees_timezones}")
                
            except ValueError as e:
                logger.error(f"❌ Неверный формат даты/времени: {e}")
                return False

            latest_date_parsed: Optional[date] = None
            if latest_date:
                try:
                    latest_date_parsed = datetime.strptime(latest_date, "%d.%m.%Y").date()
                except ValueError:
                    logger.warning(f"⚠️ Неверный формат latest_date '{latest_date}', игнорируем")
                    latest_date_parsed = None

            start_time = await self._find_optimal_meeting_time(
                organizer_email=organizer_email,
                organizer_password=organizer_password,
                attendees=meeting_attendees,
                attendees_timezones=attendees_timezones,
                base_date=base_date,
                meeting_duration=meeting_duration,
                flexible_scheduling=flexible_scheduling,
                latest_date=latest_date_parsed
            )

            if not start_time:
                logger.warning(
                    f"⚠️ Свободное окно не найдено за {self.max_scheduling_attempts} попыток — "
                    "создаём встречу на целевую дату/время (fallback), пропускать нельзя"
                )
                start_time = base_date

            end_time = start_time + timedelta(minutes=meeting_duration)

            logger.info(f"✅ Назначено время: {start_time.strftime('%d.%m.%Y %H:%M')}")

            for attempt in range(self.max_meeting_retries):
                success = await self._create_meeting_safe(
                    organizer_email=organizer_email,
                    organizer_password=organizer_password,
                    meeting_title=meeting_title,
                    meeting_description=meeting_description,
                    start_time=start_time,
                    end_time=end_time,
                    attendees=meeting_attendees
                )
                if success:
                    await self._log_meeting_times(start_time, meeting_attendees, attendees_timezones)
                    return True
                if attempt < self.max_meeting_retries - 1:
                    logger.warning(f"🔄 Повтор создания встречи ({attempt + 2}/{self.max_meeting_retries}) через {self.meeting_retry_delay_seconds} с")
                    await asyncio.sleep(self.meeting_retry_delay_seconds)

            logger.error(f"❌ Не удалось создать встречу после {self.max_meeting_retries} попыток")
            return False
                
        except Exception as e:
            logger.error(f"❌ Ошибка создания встречи: {e}")
            return False
    
    async def _get_attendees_timezones(self, attendees: List[str]) -> Dict[str, str]:
        """Получить часовые пояса всех участников встречи"""
        try:
            if not attendees:
                return {}
                
            valid_attendees = [email for email in attendees if email and isinstance(email, str)]
            
            if not valid_attendees:
                logger.warning("⚠️ Нет валидных email")
                return {}
            
            logger.info(f"🔍 Получаем часовые пояса для {len(valid_attendees)} участников")
            
            timezones = await self.timezone_service.get_timezones_for_emails(valid_attendees)
            
            return timezones
            
        except Exception as e:
            logger.error(f"❌ Ошибка получения часовых поясов: {e}")
            return {email: "+3" for email in attendees if email}
    
    def _apply_timezone_offset(self, naive_datetime: datetime, timezone_offset: str) -> datetime:
        """Применить часовой пояс к наивному datetime"""
        try:
            offset_hours = int(timezone_offset)
            tz = pytz.FixedOffset(offset_hours * 60)
            return tz.localize(naive_datetime)
        except (ValueError, TypeError):
            moscow_tz = pytz.timezone('Europe/Moscow')
            return moscow_tz.localize(naive_datetime)
    
    def _convert_to_timezone(self, dt: datetime, target_timezone_offset: str) -> datetime:
        """Конвертировать datetime в другой часовой пояс"""
        try:
            offset_hours = int(target_timezone_offset)
            target_tz = pytz.FixedOffset(offset_hours * 60)
            return dt.astimezone(target_tz)
        except (ValueError, TypeError):
            return dt
    
    async def _find_optimal_meeting_time(self, organizer_email: str, organizer_password: str,
                                   attendees: List[str], attendees_timezones: Dict[str, str],
                                   base_date: datetime, meeting_duration: int, 
                                   flexible_scheduling: bool,
                                   latest_date: Optional[date] = None) -> Optional[datetime]:
        """
        Найти оптимальное время для встречи.
        
        :param latest_date: если задана, не рассматривать даты позже этой границы
            (например, не ставить встречу после даты выхода сотрудника).
        """
        logger.info(f"🔍 Поиск времени для встречи длительностью {meeting_duration} минут")
        
        if not flexible_scheduling:
            logger.debug("🔒 Гибкое планирование отключено, проверяем только целевую дату")
            return await self._check_date_availability(
                organizer_email, organizer_password, attendees, attendees_timezones,
                base_date, meeting_duration
            )
        
        candidate_date = base_date
        found_dates = []
        
        for attempt in range(self.max_scheduling_attempts):
            # Не выходим за предел latest_date (если задана)
            if latest_date and candidate_date.date() > latest_date:
                logger.info(f"📅 Достигнута верхняя граница даты {latest_date}, дальнейший поиск остановлен")
                break

            # Пропускаем выходные и праздники
            while not await self._is_workday(candidate_date):
                candidate_date += timedelta(days=1)
                if latest_date and candidate_date.date() > latest_date:
                    break
            if latest_date and candidate_date.date() > latest_date:
                break
            
            best_slot = await self._check_date_availability(
                organizer_email, organizer_password, attendees, attendees_timezones,
                candidate_date, meeting_duration
            )
            
            if best_slot:
                found_dates.append((candidate_date, best_slot))
                # Если нашли в первую же попытку - возвращаем
                if attempt == 0:
                    logger.info(f"✅ Найдено идеальное время в первую попытку")
                    return best_slot
            
            candidate_date += timedelta(days=1)
        
        # Если нашли несколько вариантов - возвращаем ближайший
        if found_dates:
            # Сортируем по дате (ближайшие первые)
            found_dates.sort(key=lambda x: x[0])
            logger.info(f"✅ Найдено {len(found_dates)} возможных дат, выбираем ближайшую")
            return found_dates[0][1]
        
        logger.error(f"❌ Не удалось найти подходящее время за {self.max_scheduling_attempts} попыток")
        return None
    
    async def _check_date_availability(self, organizer_email: str, organizer_password: str,
                                 attendees: List[str], attendees_timezones: Dict[str, str],
                                 date: datetime, meeting_duration: int) -> Optional[datetime]:
        """Проверить доступность конкретной даты"""
        # Передаем meeting_duration для правильной генерации слотов
        time_slots = self._generate_time_slots_for_date(date, meeting_duration)
        now_in_date_tz = datetime.now(date.tzinfo)
        
        for slot_time in time_slots:
            # Не планируем встречу в уже прошедшее время (актуально для "сегодня")
            if slot_time < now_in_date_tz:
                continue
            end_time = slot_time + timedelta(minutes=meeting_duration)
            
            if await self._check_availability_for_all(
                organizer_email, organizer_password, attendees, attendees_timezones,
                slot_time, end_time
            ):
                return slot_time
        
        logger.warning(f"⚠️ На {date.strftime('%d.%m.%Y')} не найдено свободных слотов "
                    f"для встречи на {meeting_duration} минут")
        return None
    
    def _generate_time_slots_for_date(self, date: datetime, meeting_duration: int) -> List[datetime]:
        """Генерировать временные слоты с учетом длительности встречи"""
        slots = []
        
        if date.weekday() == 4:
            work_end = self.friday_work_end
        else:
            work_end = self.work_end
        
        work_start_hour, work_start_minute = map(int, self.work_start.split(':'))
        work_end_hour, work_end_minute = map(int, work_end.split(':'))
        
        current_time = date.replace(hour=work_start_hour, minute=work_start_minute)
        end_limit = date.replace(hour=work_end_hour, minute=work_end_minute)
        
        # Шаг проверки - 15 минут (можно настроить)
        step_minutes = 15
        
        # Генерируем слоты, которые полностью входят в рабочий день
        while current_time + timedelta(minutes=meeting_duration) <= end_limit:
            slots.append(current_time)
            current_time += timedelta(minutes=step_minutes)
        
        logger.debug(f"📅 Сгенерировано {len(slots)} слотов с шагом {step_minutes}мин "
                    f"для встречи длительностью {meeting_duration}мин")
        return slots
    
    async def _check_availability_for_all(self, organizer_email: str, organizer_password: str,
                                        attendees: List[str], attendees_timezones: Dict[str, str],
                                        start_time: datetime, end_time: datetime) -> bool:
        """Проверить доступность времени для всех участников"""
        all_free = True
        
        for participant in attendees:
            participant_timezone = attendees_timezones.get(participant, "+3")
            participant_start_time = self._convert_to_timezone(start_time, participant_timezone)
            participant_end_time = self._convert_to_timezone(end_time, participant_timezone)

            # Защита от "06:00 по местному времени участника": только в рабочие часы участника.
            if not self._is_within_participant_work_hours(participant_start_time, participant_end_time):
                all_free = False
                continue
            
            availability = await self._check_availability_exact(
                participant, start_time, end_time, organizer_email, organizer_password
            )
            
            if availability == "busy":
                all_free = False
        
        return all_free

    def _is_within_participant_work_hours(self, local_start: datetime, local_end: datetime) -> bool:
        """Проверить, что слот целиком в рабочем окне участника по его локальному времени."""
        work_end = self.friday_work_end if local_start.weekday() == 4 else self.work_end
        work_start_hour, work_start_minute = map(int, self.work_start.split(':'))
        work_end_hour, work_end_minute = map(int, work_end.split(':'))

        start_limit = local_start.replace(
            hour=work_start_hour, minute=work_start_minute, second=0, microsecond=0
        )
        end_limit = local_start.replace(
            hour=work_end_hour, minute=work_end_minute, second=0, microsecond=0
        )
        return local_start >= start_limit and local_end <= end_limit
    
    async def _check_availability_exact(self, user_email: str, start_time: datetime, 
                                      end_time: datetime, organizer_email: str, 
                                      organizer_password: str) -> str:
        """Точная проверка доступности"""
        try:
            base_url = "https://caldav.yandex.ru"
            credentials = base64.b64encode(f"{organizer_email}:{organizer_password}".encode()).decode()
            
            start_utc = start_time.astimezone(pytz.UTC).strftime("%Y%m%dT%H%M%SZ")
            end_utc = end_time.astimezone(pytz.UTC).strftime("%Y%m%dT%H%M%SZ")
            
            freebusy_body = f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//My Company//My Product//EN
METHOD:REQUEST
BEGIN:VFREEBUSY
UID:{uuid.uuid4()}
DTSTAMP:{datetime.now(pytz.UTC).strftime("%Y%m%dT%H%M%SZ")}
DTSTART:{start_utc}
DTEND:{end_utc}
ORGANIZER:mailto:{organizer_email}
ATTENDEE:mailto:{user_email}
END:VFREEBUSY
END:VCALENDAR"""
            
            outbox_url = f"{base_url}/calendars/{organizer_email}/outbox/"
            
            headers = {
                "Authorization": f"Basic {credentials}",
                "Content-Type": "text/calendar; charset=utf-8"
            }
            
            async with aiohttp.ClientSession() as session:
                async with session.post(outbox_url, headers=headers, data=freebusy_body) as response:
                    text = await response.text()
                    
                    if response.status in [200, 207]:
                        if 'FREEBUSY' in text:
                            if re.search(r'FREEBUSY[;:].*\d{8}T\d{6}Z', text):
                                return "busy"
                            else:
                                return "free"
                        else:
                            return "free"
                    
                    return "unknown"
                        
        except Exception as e:
            logger.error(f"Ошибка проверки {user_email}: {e}")
            return "unknown"
    
    async def _create_meeting_safe(self, organizer_email: str, organizer_password: str,
                                 meeting_title: str, meeting_description: str,
                                 start_time: datetime, end_time: datetime, 
                                 attendees: List[str]) -> bool:
        """Создание встречи"""
        try:
            base_url = "https://caldav.yandex.ru"
            credentials = base64.b64encode(f"{organizer_email}:{organizer_password}".encode()).decode()
            headers = {
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/xml"
            }
            
            calendar_url = f"{base_url}/calendars/{organizer_email}/"
            
            propfind_body = """<?xml version="1.0" encoding="utf-8" ?>
<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
    <D:prop>
        <D:resourcetype/>
        <D:displayname/>
    </D:prop>
</D:propfind>"""
            
            headers_copy = headers.copy()
            headers_copy["Depth"] = "1"
            
            async with aiohttp.ClientSession() as session:
                async with session.request("PROPFIND", calendar_url, headers=headers_copy, data=propfind_body) as response:
                    if response.status != 207:
                        logger.error(f"❌ Не удалось найти календарь организатора: {response.status}")
                        return False
                    
                    text = await response.text()
                    
                    href_pattern = r'<href[^>]*>([^<]+)</href>'
                    hrefs = re.findall(href_pattern, text)
                    
                    events_calendar = None
                    for href in hrefs:
                        if 'events-' in href and '/inbox/' not in href and '/outbox/' not in href:
                            events_calendar = href
                            break
                    
                    if not events_calendar:
                        logger.error("❌ Не найден календарь событий")
                        return False
                    
                    calendar_url_final = base_url + events_calendar.replace('%40', '@') + '/'
                    event_uuid = str(uuid.uuid4())
                    event_url = calendar_url_final + f"{event_uuid}.ics"
                    
                    start_utc = start_time.astimezone(pytz.UTC).strftime("%Y%m%dT%H%M%SZ")
                    end_utc = end_time.astimezone(pytz.UTC).strftime("%Y%m%dT%H%M%SZ")
                    dtstamp = datetime.now(pytz.UTC).strftime("%Y%m%dT%H%M%SZ")
                    
                    attendees_list = []
                    for participant in attendees:
                        attendees_list.append(f"ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;RSVP=TRUE;CN={participant}:mailto:{participant}")
                    attendees_str = "\n".join(attendees_list)
                    
                    ical_content = f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Example Corp//Kaiten Addon//EN
METHOD:REQUEST
BEGIN:VEVENT
UID:{event_uuid}
DTSTAMP:{dtstamp}
DTSTART:{start_utc}
DTEND:{end_utc}
SUMMARY:{meeting_title}
DESCRIPTION:{meeting_description}
ORGANIZER;CN={organizer_email}:mailto:{organizer_email}
{attendees_str}
SEQUENCE:0
STATUS:CONFIRMED
TRANSP:OPAQUE
END:VEVENT
END:VCALENDAR"""
                    
                    headers_put = headers.copy()
                    headers_put["Content-Type"] = "text/calendar; charset=utf-8"
                    
                    async with session.put(event_url, data=ical_content, headers=headers_put) as put_response:
                        if put_response.status not in [200, 201, 204]:
                            logger.error(f"❌ Ошибка создания события: {put_response.status}")
                            return False
                        
                        outbox_url = f"{base_url}/calendars/{organizer_email}/outbox/"
                        headers_schedule = headers.copy()
                        headers_schedule["Content-Type"] = "text/calendar; charset=utf-8"
                        
                        async with session.post(outbox_url, data=ical_content, headers=headers_schedule) as schedule_response:
                            if schedule_response.status in [200, 201, 204]:
                                logger.info("✅ Приглашения отправлены!")
                            else:
                                logger.warning(f"⚠️ Не удалось отправить приглашения")
                        
                        return True
                        
        except Exception as e:
            logger.error(f"❌ Ошибка создания встречи: {e}")
            return False
    
    async def _get_holidays(self) -> Set[date]:
        """Получает список праздников из БД (с кешированием), при ошибке использует fallback на holidays.Russia()"""
        if self._holidays_cache is not None:
            return self._holidays_cache
        
        try:
            df = await ConnectionPG_methods.PG_dql(self.query_pg.query_calendar)
            
            if df.empty:
                logger.warning("⚠️ Не найдено праздников в БД, используем fallback на holidays.Russia()")
                # Используем fallback на библиотеку holidays
                holidays_set = set(self.russian_holidays.keys())
                self._holidays_cache = holidays_set
                logger.info(f"✅ Использован fallback: загружено {len(holidays_set)} праздников из holidays.Russia()")
                return holidays_set
            
            # Преобразуем даты в datetime.date
            holidays_set = set()
            for date_value in df['Дата']:
                try:
                    # Обрабатываем разные форматы: datetime64, Timestamp, строка
                    if hasattr(date_value, 'date'):
                        # Если это datetime или Timestamp объект
                        date_obj = date_value.date()
                    elif isinstance(date_value, str):
                        # Если это строка в формате YYYY-MM-DD
                        date_obj = datetime.strptime(date_value, '%Y-%m-%d').date()
                    elif isinstance(date_value, date):
                        # Если уже date объект
                        date_obj = date_value
                    else:
                        # Пытаемся преобразовать через str
                        date_obj = datetime.strptime(str(date_value), '%Y-%m-%d').date()
                    
                    holidays_set.add(date_obj)
                except (ValueError, TypeError, AttributeError) as e:
                    logger.warning(f"⚠️ Ошибка парсинга даты '{date_value}' (тип: {type(date_value).__name__}): {e}")
                    continue
            
            if not holidays_set:
                logger.warning("⚠️ Не удалось распарсить праздники из БД, используем fallback на holidays.Russia()")
                holidays_set = set(self.russian_holidays.keys())
            
            self._holidays_cache = holidays_set
            logger.info(f"✅ Загружено {len(holidays_set)} праздников из БД")
            return holidays_set
            
        except Exception as e:
            logger.error(f"❌ Ошибка получения праздников из БД: {e}")
            logger.info("🔄 Используем fallback на holidays.Russia()")
            # В случае ошибки используем fallback на библиотеку holidays
            holidays_set = set(self.russian_holidays.keys())
            self._holidays_cache = holidays_set
            logger.info(f"✅ Fallback: загружено {len(holidays_set)} праздников из holidays.Russia()")
            return holidays_set
    
    async def _is_workday(self, date: datetime) -> bool:
        """Проверить, что день рабочий (с учетом выходных и праздников из БД)"""
        # Проверяем выходные (суббота/воскресенье)
        if date.weekday() >= 5:
            return False
        
        # Проверяем праздники из БД
        date_date = date.date()
        holidays = await self._get_holidays()
        
        if date_date in holidays:
            return False
        
        return True
    
    async def _log_meeting_times(self, start_time: datetime, attendees: List[str], 
                               attendees_timezones: Dict[str, str]):
        """Логировать время встречи для каждого участника"""
        logger.info("🌍 Время встречи для участников:")
        
        for attendee in attendees:
            timezone_offset = attendees_timezones.get(attendee, "+3")
            local_time = self._convert_to_timezone(start_time, timezone_offset)
            logger.info(f"   👤 {attendee}: {local_time.strftime('%d.%m.%Y %H:%M')} (UTC{timezone_offset})")
    
    def get_user_credentials(self, kaiten_user_id: str) -> Optional[Dict[str, str]]:
        """Получить email и пароль пользователя"""
        return self.user_mapping.get(str(kaiten_user_id))