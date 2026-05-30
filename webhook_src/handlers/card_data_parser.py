"""
Парсер данных из описания карточки Kaiten
Извлекает структурированные данные из markdown-таблицы
"""

import re
from typing import Dict, Optional
from loguru import logger


class CardDataParser:
    """Парсер данных из описания карточки"""
    
    # Маппинг полей из таблицы на ключи
    FIELD_MAPPING = {
        "ФИО руководителя": "manager_name",
        "Эл. почта рук-ля": "manager_email",
        "ФИО HRBP": "hrbp_name",
        "Эл. почта HRBP": "hrbp_email",
        "Подразделение": "department",
        "Должность": "position",
        "ФИО кандидата": "candidate_name",
        "Email кандидата": "candidate_email",
        "Телефон кандидата": "candidate_phone",
        "ФИО рекрутера": "recruiter_name",
        "Email рекрутера": "recruiter_email",
        "ФИО кадровика": "kdp_specialist",
        "Email кадровика": "kdp_specialist_email",
        "Дата выхода": "start_date",
        "Нужно ли оборудование": "equipment_needed",
        "Тип оборудования": "equipment_type",
        "Тип трудоустройства": "employment_type",
        "Локация": "location",
        "Режим работы": "work_mode",
        "Нуженна ли компенсация питания": "meal_compensation",
        "Эл. почта новичка": "employee_email",
    }
    
    @staticmethod
    def parse_card_description(description: Optional[str]) -> Dict[str, str]:
        """
        Парсит описание карточки и извлекает данные из markdown-таблицы
        
        Args:
            description: Описание карточки в формате markdown
            
        Returns:
            Словарь с извлеченными данными
        """
        if not description:
            logger.warning("⚠️ Описание карточки пустое")
            return {}
        
        data = {}
        
        # Ищем строки таблицы в формате: | № | Вопрос | Ответ |
        # Пример: | 1 | ФИО руководителя | Деревянко Артём Юрьевич |
        table_pattern = r'\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|'
        
        matches = re.finditer(table_pattern, description)
        
        for match in matches:
            field_name = match.group(2).strip()
            field_value = match.group(3).strip()
            
            # Пропускаем заголовок таблицы
            if field_name.lower() in ["№", "вопрос", "question"]:
                continue
            
            # Получаем ключ из маппинга
            key = CardDataParser.FIELD_MAPPING.get(field_name)
            
            if key:
                # Очищаем значение от кавычек
                cleaned_value = field_value.strip('«»"\'')
                
                # Если это поле с email, извлекаем чистый email из markdown
                if 'email' in key.lower() or key in ['manager_email', 'hrbp_email', 'candidate_email', 
                                                       'recruiter_email', 'employee_email']:
                    cleaned_value = CardDataParser.extract_email_from_markdown(cleaned_value)
                
                data[key] = cleaned_value
                logger.debug(f"📋 {field_name}: {cleaned_value}")
            else:
                logger.debug(f"⚠️ Неизвестное поле: {field_name}")
        
        logger.info(f"✅ Извлечено {len(data)} полей из описания карточки")
        return data
    
    @staticmethod
    def get_field(data: Dict[str, str], field: str, default: str = "") -> str:
        """
        Получить значение поля с дефолтным значением
        
        Args:
            data: Словарь с данными
            field: Название поля
            default: Значение по умолчанию
            
        Returns:
            Значение поля или дефолтное значение
        """
        value = data.get(field, default)
        if not value or value.strip() == "":
            return default
        return value
    
    @staticmethod
    def extract_email_from_markdown(text: str) -> str:
        """
        Извлекает email из markdown формата [email](mailto:email)
        
        Args:
            text: Текст с email (может быть в формате markdown или обычный)
            
        Returns:
            Чистый email адрес
        """
        # Попробуем извлечь из markdown формата [email](mailto:email)
        markdown_pattern = r'\[([^\]]+)\]\(mailto:([^\)]+)\)'
        match = re.search(markdown_pattern, text)
        if match:
            # Возвращаем email из mailto: части (более надежный)
            return match.group(2).strip()
        
        # Попробуем извлечь из простого mailto:email
        mailto_pattern = r'mailto:([^\s\)]+)'
        match = re.search(mailto_pattern, text)
        if match:
            return match.group(1).strip()
        
        # Если не нашли специальных форматов, возвращаем как есть
        return text.strip()
    
    @staticmethod
    def validate_email(email: str) -> bool:
        """
        Проверить корректность email
        
        Args:
            email: Email адрес
            
        Returns:
            True если email валидный
        """
        pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        return bool(re.match(pattern, email))
    
    @staticmethod
    def get_email_list(data: Dict[str, str], *email_fields) -> list:
        """
        Получить список валидных email адресов из нескольких полей
        
        Args:
            data: Словарь с данными
            email_fields: Названия полей с email
            
        Returns:
            Список валидных email адресов
        """
        emails = []
        for field in email_fields:
            email = data.get(field, "").strip()
            if email and CardDataParser.validate_email(email):
                emails.append(email)
            elif email:
                logger.warning(f"⚠️ Невалидный email в поле '{field}': {email}")
        
        return emails
    
    @staticmethod
    def extract_first_name(full_name: str) -> str:
        """
        Извлекает имя из полного ФИО в формате "Фамилия Имя Отчество"
        
        Args:
            full_name: Полное ФИО (например, "Деревянко Артём Юрьевич")
            
        Returns:
            Только имя (например, "Артём")
        """
        if not full_name:
            return ""
        
        parts = full_name.strip().split()
        
        # Если есть хотя бы 2 части (Фамилия Имя), возвращаем вторую часть (Имя)
        if len(parts) >= 2:
            return parts[1]
        
        # Если только одна часть, возвращаем как есть
        return parts[0] if parts else ""

