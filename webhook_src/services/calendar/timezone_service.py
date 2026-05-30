import re
import pandas as pd
from typing import Dict, Optional, List
from loguru import logger
import pytz
import asyncio
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderTimedOut, GeocoderServiceError
from timezonefinderL import TimezoneFinder

from bd.connection import ConnectionPG_methods
from bd.query import QueryPG

class TimezoneService:
    """Сервис для определения часовых поясов через геокодинг"""
    
    def __init__(self):        
        self.geolocator = Nominatim(user_agent="timezone_service_demo")
        self.tf = TimezoneFinder()
        self._timezone_cache = {}
        self.query_pg = QueryPG()

    
    async def get_timezones_for_emails(self, emails: List[str]) -> Dict[str, str]:
        """Получить часовые пояса для списка email"""
        try:
            if not emails:
                return {}
            
            query = self.query_pg.query_email_city_location
            
            df_from_db = await ConnectionPG_methods.PG_dql(query, emails)
            
            if df_from_db.empty:
                logger.warning(f"⚠️ В БД не найдены данные для email: {emails}")
                return {email: "+3" for email in emails}
            
            logger.info(f"✅ Из БД получено {len(df_from_db)} записей")
            
            df_with_tz = await self.add_timezone_to_dataframe(df_from_db, city_column='city_location')
            
            result = {}
            email_timezone_map = {}
            
            for _, row in df_with_tz.iterrows():
                email = row['email']
                timezone = row.get('timezone')
                if email and timezone:
                    email_timezone_map[email] = timezone
            
            for email in emails:
                if email in email_timezone_map:
                    result[email] = email_timezone_map[email]
                else:
                    result[email] = "+3"
                    logger.warning(f"⚠️ Email {email} не найден в БД, используем +3")
            
            found_count = len(email_timezone_map)
            default_count = len(emails) - found_count
            logger.info(f"📊 Часовые пояса: {found_count} найдено, {default_count} по умолчанию")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Ошибка получения часовых поясов: {e}")
            return {email: "+3" for email in emails}
    
    async def add_timezone_to_dataframe(self, df: pd.DataFrame, city_column: str = 'city_location') -> pd.DataFrame:
        """Добавить столбец timezone с UTC offset в датафрейм"""
        if city_column not in df.columns:
            raise ValueError(f"Столбец '{city_column}' не найден в DataFrame")
        
        timezones = []
        
        for _, row in df.iterrows():
            city_location = row[city_column]
            
            if pd.isna(city_location) or not city_location:
                timezones.append(None)
                continue
            
            offset = await self._get_timezone_offset(str(city_location))
            timezones.append(offset)
        
        df['timezone'] = timezones
        logger.info(f"✅ Добавлен столбец timezone: {len([t for t in timezones if t])} найдено")
        
        return df
    
    def _get_utc_offset(self, timezone_name: str) -> Optional[str]:
        """Получить UTC offset из названия часового пояса"""
        try:
            tz = pytz.timezone(timezone_name)
            from datetime import datetime
            now = datetime.now(tz)
            offset = now.utcoffset()
            
            hours = int(offset.total_seconds() / 3600)
            
            if hours >= 0:
                return f"+{hours}"
            else:
                return str(hours)
        except Exception as e:
            logger.error(f"❌ Ошибка получения offset для {timezone_name}: {e}")
            return None
    
    async def _get_timezone_offset(self, city_name: str) -> Optional[str]:
        """Получить UTC offset для города"""
        if city_name in self._timezone_cache:
            return self._timezone_cache[city_name]
        
        try:
            candidates = self._extract_city_candidates(city_name)
            
            for candidate in candidates:
                if not candidate or len(candidate) < 2:
                    continue
                    
                timezone_name = await self._geocode_city_timezone(candidate)
                
                if timezone_name:
                    offset = self._get_utc_offset(timezone_name)
                    if offset:
                        self._timezone_cache[city_name] = offset
                        logger.info(f"🕐 '{city_name}' → {timezone_name} ({offset})")
                        return offset
            
            logger.warning(f"⚠️ '{city_name}' не найден")
            self._timezone_cache[city_name] = None
            return None
            
        except Exception as e:
            logger.error(f"❌ Ошибка для '{city_name}': {e}")
            self._timezone_cache[city_name] = None
            return None
    
    def _extract_city_candidates(self, location_text: str) -> List[str]:
        """Извлечь варианты названия города из текста"""
        candidates = []
        clean = location_text.strip()
        
        stop_words = {'филиал', 'офис', 'склад', 'производство', 'завод', 'село', 'деревня',
                      'город', 'край', 'область', 'республика', 'поселок', 'пос', 'г'}
        
        if ',' in clean:
            parts = [p.strip() for p in clean.split(',')]
            for part in reversed(parts):
                if part:
                    candidates.append(part)
        
        candidates.append(clean)
        
        words = clean.replace(',', ' ').split()
        filtered_words = []
        
        for word in words:
            clean_word = re.sub(r'[^\w-]', '', word)
            if not clean_word or clean_word.lower() in stop_words:
                continue
            if re.search(r'(ский|ская|ское|кий|кая|кое)$', clean_word, re.IGNORECASE):
                continue
            filtered_words.append(clean_word)
        
        for i in range(len(filtered_words)):
            candidates.append(filtered_words[i])
            if i + 1 < len(filtered_words):
                candidates.append(f"{filtered_words[i]} {filtered_words[i+1]}")
            if i + 2 < len(filtered_words):
                candidates.append(f"{filtered_words[i]} {filtered_words[i+1]} {filtered_words[i+2]}")
        
        seen = set()
        unique_candidates = []
        for candidate in candidates:
            candidate_lower = candidate.lower().strip()
            if candidate_lower and candidate_lower not in seen:
                seen.add(candidate_lower)
                unique_candidates.append(candidate.strip())
        
        return unique_candidates
    
    async def get_timezone_for_email(self, email: str) -> Optional[str]:
        """
        Получить UTC-смещение для одного email по записи в DWH.
        Возвращает строку вида '+6', '+12' и т.д. если запись найдена, иначе None.
        Fallback-значение '+3' из get_timezones_for_emails намеренно НЕ возвращается —
        чтобы вызывающий код мог отличить «найдено» от «не найдено».
        """
        try:
            df_from_db = await ConnectionPG_methods.PG_dql(
                self.query_pg.query_email_city_location, [email]
            )
            if df_from_db.empty:
                return None
            df_with_tz = await self.add_timezone_to_dataframe(
                df_from_db, city_column="city_location"
            )
            for _, row in df_with_tz.iterrows():
                offset = row.get("timezone")
                if offset:
                    logger.info(f"🕐 {email}: UTC{offset} (из DWH)")
                    return str(offset)
            return None
        except Exception as e:
            logger.error(f"❌ Ошибка получения часового пояса для {email}: {e}")
            return None

    async def get_utc_offset_for_location(self, location_text: str) -> Optional[str]:
        """
        Получить UTC-смещение по текстовому описанию локации через геокодинг.
        Возвращает строку вида '+12' или None если не удалось определить.
        """
        return await self._get_timezone_offset(location_text)

    async def _geocode_city_timezone(self, city_name: str) -> Optional[str]:
        """Определить часовой пояс города через геокодинг"""
        try:
            search_query = f"{city_name}, Россия"
            
            location = await asyncio.to_thread(
                self.geolocator.geocode,
                search_query,
                timeout=5
            )
            
            if not location:
                location = await asyncio.to_thread(
                    self.geolocator.geocode,
                    city_name,
                    timeout=5
                )
            
            if not location:
                return None
            
            timezone_name = self.tf.timezone_at(lat=location.latitude, lng=location.longitude)
            
            if timezone_name:
                logger.debug(f"📍 {city_name}: {location.latitude:.4f}, {location.longitude:.4f} -> {timezone_name}")
                return timezone_name
            
            return None
            
        except (GeocoderTimedOut, GeocoderServiceError) as e:
            logger.warning(f"⚠️ Геокодер недоступен для '{city_name}': {e}")
            return None
        except Exception as e:
            logger.error(f"❌ Ошибка геокодинга для '{city_name}': {e}")
            return None