"""
Сервис для обработки данных из топика Kafka yandex_hr_forms
"""

import json
import signal
import sys
from collections import OrderedDict
from typing import Optional
from kafka import KafkaConsumer
from loguru import logger

from core.config import settings
from services.yandex_form.database import ensure_table_exists, save_form_data
from services.yandex_form.kaiten_comments import process_card_comment
import re


class YandexFormService:
    """Сервис для обработки данных из Yandex Forms через Kafka"""
    
    def __init__(self):
        self.consumer: Optional[KafkaConsumer] = None
        self.is_running = False
        # Создаём таблицу при инициализации
        ensure_table_exists()
        
    def _create_consumer(self) -> bool:
        """Создание Kafka consumer для топика yandex_hr_forms"""
        try:
            self.consumer = KafkaConsumer(
                settings.yandex_form_kafka_topic,
                bootstrap_servers=settings.kafka_bootstrap_servers,
                security_protocol='SASL_PLAINTEXT',
                sasl_mechanism='PLAIN',
                sasl_plain_username=settings.kafka_username,
                sasl_plain_password=settings.kafka_password,
                group_id=settings.yandex_form_kafka_group_id,
                value_deserializer=lambda v: json.loads(v.decode('utf-8')),
                auto_offset_reset='latest',
                enable_auto_commit=True,
                auto_commit_interval_ms=1000,
            )
            logger.info(f"✅ Kafka Consumer создан: {settings.yandex_form_kafka_topic}")
            return True
        except Exception as e:
            logger.error(f"❌ Ошибка создания Kafka Consumer: {e}")
            logger.exception(e)
            return False
    
    async def start_monitoring(self):
        """Запуск мониторинга топика yandex_hr_forms"""
        if not self._create_consumer():
            sys.exit(1)
        
        self.is_running = True
        
        # Настройка обработчиков сигналов для graceful shutdown
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
        
        logger.info(f"🚀 Запуск Yandex Form Service")
        logger.info(f"📡 Подключение: {settings.kafka_bootstrap_servers}")
        logger.info(f"🎯 Топик: {settings.yandex_form_kafka_topic}")
        logger.info(f"📊 Группа: {settings.yandex_form_kafka_group_id}")
        logger.info(f"⏳ Ожидание данных из Yandex Forms...")
        
        try:
            for message in self.consumer:
                if not self.is_running:
                    break
                
                await self._process_message(message)
                
        except Exception as e:
            logger.error(f"❌ Ошибка в основном цикле: {e}")
            logger.exception(e)
        finally:
            self.stop()
    
    def _signal_handler(self, signum, frame):
        """Обработчик сигналов для graceful shutdown"""
        logger.info(f"🛑 Получен сигнал {signum}, завершение работы...")
        self.stop()
    
    def stop(self):
        """Остановка сервиса"""
        self.is_running = False
        if self.consumer:
            self.consumer.close()
            logger.info("✅ Kafka Consumer закрыт")
    
    def _parse_text_to_json(self, body_text: str) -> dict:
        """
        Парсинг текстового формата body в JSON
        
        Правила:
        - \n\n - разделитель между парами ключ-значение
        - Формат: ключ:\nзначение
        - Если ключ пустой (:\n) - значение относится к предыдущему ключу со значением "Другое"
        - Если ключ "\"\" - значение относится к предыдущему ключу (число)
        - Если одинаковые ключи встречаются несколько раз - добавлять суффикс _1, _2, _3 и т.д.
        """
        if not isinstance(body_text, str) or not body_text.strip():
            return {}
        
        result = OrderedDict()
        # Разделяем на пары ключ-значение по \n\n
        pairs = body_text.split('\n\n')
        
        prev_key = None
        key_counter = {}  # Счётчик для одинаковых ключей
        
        for pair in pairs:
            pair = pair.strip()
            if not pair:
                continue
            
            # Разделяем на ключ и значение по первому :\n
            if ':\n' in pair:
                key_part, value_part = pair.split(':\n', 1)
                key = key_part.strip()
                value = value_part.strip()
            else:
                # Если нет разделителя :\n, пропускаем
                continue
            
            # Обработка пустого ключа - привязываем к предыдущему с "Другое"
            if key == '' or key == ':':
                if prev_key and prev_key in result:
                    prev_value = result[prev_key]
                    
                    # Обрабатываем значение, убирая "\"\" если есть
                    clean_value = value.strip()
                    if clean_value.startswith('"\\"\\":') or clean_value.startswith('"\\"\\" :'):
                        # Убираем "\"\": и оставляем значение как есть (может быть число или строка)
                        match = re.search(r':\s*(.+)', clean_value)
                        if match:
                            clean_value = match.group(1).strip()
                    
                    # Проверяем, содержит ли предыдущее значение "Другое" (может быть в списке через запятую)
                    if isinstance(prev_value, str):
                        # Если значение содержит "Другое" - добавляем "Другое: текст" к существующему значению
                        # Нужно учесть, что "Другое" может быть с переносами строк или пробелами
                        if "Другое" in prev_value:
                            # Нормализуем пробелы и переносы строк в предыдущем значении
                            normalized_prev = re.sub(r'\s+', ' ', prev_value.replace('\n', ' ')).strip()
                            # Заменяем "Другое" на "Другое: текст", сохраняя остальные варианты
                            # Используем regex для замены, чтобы учесть возможные пробелы вокруг "Другое"
                            updated_value = re.sub(r'\bДругое\b', f"Другое: {clean_value}", normalized_prev)
                            result[prev_key] = updated_value
                    elif isinstance(prev_value, dict) and "Другое" in prev_value:
                        # Уже есть вложенный объект, не перезаписываем
                        pass
                continue
            
            # Обработка ключа "\"\" - значение относится к предыдущему ключу
            # Может быть в формате "\"\": 3" или "\"\": текст"
            # В тексте это может быть просто '""' или '\\"\\"'
            if (key == '\\"\\"' or key == '""' or key == '"\\"\\"' or 
                key.strip() == '""' or key.strip() == '\\"\\"' or
                re.match(r'^["\']?\\?"\\?"["\']?$', key.strip())):
                if prev_key and prev_key in result:
                    # Значение уже пришло как есть (например, "3"), просто используем его
                    clean_value = value.strip()
                    # Заменяем значение предыдущего ключа на очищенное значение
                    result[prev_key] = clean_value
                continue
            
            # Обработка одинаковых ключей - добавляем суффикс
            # Проверяем, есть ли уже такой ключ (включая с суффиксами)
            key_exists = key in result
            if not key_exists:
                # Проверяем, есть ли ключи с суффиксами
                for existing_key in result.keys():
                    if existing_key.startswith(f"{key}_"):
                        key_exists = True
                        break
            
            if key_exists:
                # Ключ уже есть, нужно добавить суффикс
                if key not in key_counter:
                    # Первое дублирование - переименовываем существующий ключ
                    old_value = result.pop(key)
                    result[f"{key}_1"] = old_value
                    key_counter[key] = 2
                    # Обрабатываем значение для нового ключа
                    clean_value = value.strip()
                    if re.match(r'^["\']*\\?["\']*\\?["\']*\s*:\s*.+', clean_value) or clean_value.startswith('""'):
                        match = re.search(r':\s*(.+)', clean_value)
                        if match:
                            clean_value = match.group(1).strip()
                    clean_value = re.sub(r'\s+', ' ', clean_value.replace('\n', ' ')).strip()
                    result[f"{key}_2"] = clean_value
                else:
                    key_counter[key] += 1
                    # Обрабатываем значение для нового ключа
                    clean_value = value.strip()
                    if re.match(r'^["\']*\\?["\']*\\?["\']*\s*:\s*.+', clean_value) or clean_value.startswith('""'):
                        match = re.search(r':\s*(.+)', clean_value)
                        if match:
                            clean_value = match.group(1).strip()
                    clean_value = re.sub(r'\s+', ' ', clean_value.replace('\n', ' ')).strip()
                    result[f"{key}_{key_counter[key]}"] = clean_value
                # Обновляем prev_key для следующей итерации
                prev_key = key
            else:
                # Новый ключ
                # Обрабатываем значение, убирая "\"\" если есть
                clean_value = value.strip()
                # Проверяем паттерн "\"\": значение (может быть "": 3 или "\"\": 3)
                # Ищем паттерн с кавычками (возможно экранированными) и двоеточием в начале
                if re.match(r'^["\']*\\?["\']*\\?["\']*\s*:\s*.+', clean_value) or clean_value.startswith('""'):
                    # Убираем всё до двоеточия и оставляем значение как есть (может быть число или строка)
                    match = re.search(r':\s*(.+)', clean_value)
                    if match:
                        clean_value = match.group(1).strip()
                # Нормализуем пробелы и переносы строк в значении
                clean_value = re.sub(r'\s+', ' ', clean_value.replace('\n', ' ')).strip()
                result[key] = clean_value
                prev_key = key
        
        return result
    
    def _extract_fio_from_text(self, body_text: str) -> str:
        """
        Извлечение ФИО новичка из текстового формата body
        
        Ищет ключи из config (fio_name_for_kaiten) в тексте независимо от пробелов и регистра
        Проверяет все варианты из списка
        
        Args:
            body_text: Текстовый формат body (например, "ФИО новичка:\nИван Иванович Иванов\n\n...")
            
        Returns:
            ФИО новичка или пустая строка если не найдено
        """
        if not body_text or not isinstance(body_text, str):
            return ""
        
        # Получаем список ключей для поиска из config
        fio_keys = settings.fio_name_for_kaiten
        
        if not fio_keys:
            logger.warning("⚠️ fio_name_for_kaiten не установлен в config")
            return ""
        
        # Преобразуем в список, если передан строкой (для обратной совместимости)
        if isinstance(fio_keys, str):
            fio_keys = [fio_keys]
        
        if not isinstance(fio_keys, list) or len(fio_keys) == 0:
            logger.warning("⚠️ fio_name_for_kaiten должен быть списком или строкой")
            return ""
        
        # Нормализуем все ключи для сравнения (нижний регистр, один пробел между словами)
        normalized_fio_keys = [re.sub(r'\s+', ' ', key.lower().strip()) for key in fio_keys]
        
        # Разбиваем на пары ключ-значение по \n\n
        pairs = body_text.split('\n\n')
        
        for pair in pairs:
            pair = pair.strip()
            if not pair:
                continue
            
            # Разделяем на ключ и значение по первому :\n
            if ':\n' in pair:
                key_part, value_part = pair.split(':\n', 1)
                key = key_part.strip()
                value = value_part.strip()
                
                # Нормализуем ключ из текста для сравнения
                normalized_key = re.sub(r'\s+', ' ', key.lower().strip())
                
                # Проверяем все варианты ключей из списка
                for normalized_fio_key in normalized_fio_keys:
                    if normalized_key == normalized_fio_key:
                        logger.debug(f"✅ ФИО найдено по ключу '{key}'")
                        return value.strip()
        
        logger.debug(f"⚠️ ФИО новичка не найдено в body по ключам {fio_keys}")
        return ""
    
    async def _process_message(self, message):
        """Обработка одного сообщения из Kafka"""
        try:
            data = message.value
            
            logger.info(f"📨 Получено сообщение из Kafka [offset: {message.offset}, partition: {message.partition}]")
            
            # Если JSON-RPC формат - распарсим и покажем данные формы
            if isinstance(data, dict) and 'params' in data and isinstance(data['params'], dict):
                params = data['params']
                
                # Получаем body как есть (текст)
                body_str = params.get('body', '')
                
                # Парсим текст в JSON с обработкой ошибок
                body_json_dict = None
                body_json_str = None
                try:
                    body_json_dict = self._parse_text_to_json(body_str)
                    if body_json_dict:
                        body_json_str = json.dumps(body_json_dict, ensure_ascii=False, sort_keys=False)
                except Exception as e:
                    logger.warning(f"⚠️ Не удалось преобразовать body в JSON: {e}")
                    logger.debug(f"   Body (первые 500 символов): {body_str[:500]}")
                
                # Сохраняем в БД
                save_form_data(data, body_str, body_json_str)
                
                # Пытаемся найти карточку и добавить комментарий
                # Извлекаем ФИО из текстового формата body (используя параметр из config)
                fio = self._extract_fio_from_text(body_str)
                
                # Если ФИО не найдено в body, используем username как fallback
                if not fio:
                    username = params.get('username', '')
                    if username:
                        fio = username.strip()
                        logger.info(f"🔍 ФИО новичка не найдено в body, используем username: {fio}")
                    else:
                        fio_keys_str = ', '.join(settings.fio_name_for_kaiten) if isinstance(settings.fio_name_for_kaiten, list) else str(settings.fio_name_for_kaiten)
                        logger.debug(f"⚠️ ФИО новичка не найдено в body по ключам '{fio_keys_str}' и username отсутствует, пропускаем добавление комментария")
                
                if fio:
                    logger.info(f"🔍 Используем для поиска карточки: {fio}")
                    if body_json_dict:
                        # Асинхронно обрабатываем поиск карточки и добавление комментария
                        await process_card_comment(
                            fio, 
                            params.get('name_of_form', ''), 
                            body_json_dict,
                            username=params.get('username'),
                            useremail=params.get('useremail'),
                            date_of_response=params.get('date_of_response'),
                            path_of_response=params.get('path_of_response')
                        )
                    else:
                        logger.warning("⚠️ body_json_dict пуст, пропускаем добавление комментария")
                
                # Распарсим строку data если она есть
                if 'data' in params and isinstance(params['data'], str):
                    try:
                        # Обрабатываем двойное экранирование
                        normalized_data = params['data'].replace('\\"', '"').replace('\\\\', '\\')
                        parsed_form_data = json.loads(normalized_data)
                        
                        logger.info(f"📋 Данные из Yandex Forms:")
                        logger.info(f"   • Form ID: {params.get('form_id', 'N/A')}")
                        logger.info(f"   • Survey ID: {parsed_form_data.get('survey_id', 'N/A')}")
                        logger.info(f"   • Response ID: {parsed_form_data.get('id', 'N/A')}")
                        logger.info(f"   • Created: {parsed_form_data.get('created', 'N/A')}")
                        
                        # Показываем ответы
                        if 'answer' in parsed_form_data and isinstance(parsed_form_data['answer'], dict):
                            answer_data = parsed_form_data['answer'].get('data', {})
                            if answer_data:
                                logger.info(f"   • Ответов: {len(answer_data)}")
                                for key, value_data in answer_data.items():
                                    if isinstance(value_data, dict):
                                        answer_value = value_data.get('value', 'N/A')
                                        logger.info(f"      - {key}: {answer_value}")
                    except json.JSONDecodeError as e:
                        logger.warning(f"   ⚠️ Не удалось распарсить данные формы: {e}")
                        logger.info(f"   📄 Raw data: {params.get('data', '')[:200]}...")
                else:
                    # Просто выводим что есть
                    logger.info(f"📋 Данные: {json.dumps(data, indent=2, ensure_ascii=False)}")
            else:
                # Не JSON-RPC формат - показываем как есть
                logger.info(f"📋 Данные: {json.dumps(data, indent=2, ensure_ascii=False)}")
                
        except Exception as e:
            logger.error(f"❌ Ошибка обработки сообщения: {e}")
            logger.exception(e)
