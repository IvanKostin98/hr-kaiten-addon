import os
import tempfile
import re
import shutil
from datetime import datetime
from typing import Dict, Optional
from loguru import logger
from docx import Document


class BaseWordTemplateFiller:
    """Базовый класс с общими методами для работы с Word документами"""
    
    # Константа для папки с временными файлами
    SANDBOX_DIR = os.path.join("emails", "templates", "files", "sandbox")
    
    @staticmethod
    def _ensure_sandbox_dir():
        """Создает папку sandbox если ее нет"""
        try:
            if not os.path.exists(BaseWordTemplateFiller.SANDBOX_DIR):
                os.makedirs(BaseWordTemplateFiller.SANDBOX_DIR, exist_ok=True)
                logger.debug(f"📁 Создана папка sandbox: {BaseWordTemplateFiller.SANDBOX_DIR}")
        except Exception as e:
            logger.warning(f"⚠️ Не удалось создать папку sandbox: {e}")
            # Если не получилось, используем системную temp папку
            BaseWordTemplateFiller.SANDBOX_DIR = tempfile.gettempdir()
    
    @staticmethod
    def _get_temp_file_path(prefix: str = "filled", suffix: str = ".docx") -> str:
        """Создает путь к временному файлу в sandbox папке"""
        BaseWordTemplateFiller._ensure_sandbox_dir()
        
        # Генерируем уникальное имя файла
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        random_str = os.urandom(4).hex()
        filename = f"{prefix}_{timestamp}_{random_str}{suffix}"
        
        return os.path.join(BaseWordTemplateFiller.SANDBOX_DIR, filename)
    
    @staticmethod
    def _replace_placeholders_in_string(text: str, data: Dict[str, str]) -> str:
        """Заменяет все плейсхолдеры в строке"""
        result = text
        
        # Ищем все что в квадратных скобках
        matches = re.finditer(r'\[([^\]]+)\]', text)
        
        for match in matches:
            placeholder_full = match.group(0)  # [ключ]
            placeholder_key = match.group(1).strip()  # ключ
            
            # Ищем значение в данных
            value = None
            
            # Сначала точное совпадение
            if placeholder_key in data:
                value = data[placeholder_key]
            # Потом совпадение без учета пробелов и регистра
            else:
                placeholder_key_normalized = placeholder_key.replace(" ", "").lower()
                for data_key in data.keys():
                    if data_key.replace(" ", "").lower() == placeholder_key_normalized:
                        value = data[data_key]
                        break
            
            if value is not None:
                logger.debug(f"   Замена: {placeholder_full} → {value}")
                result = result.replace(placeholder_full, value)
            else:
                logger.warning(f"⚠️ Не найден ключ для плейсхолдера: {placeholder_key}")
        
        return result
    
    @staticmethod
    def _replace_in_text(paragraph, data: Dict[str, str]):
        """Заменяет плейсхолдеры в тексте параграфа"""
        original_text = paragraph.text
        
        # Ищем все плейсхолдеры в формате [что-то]
        placeholders = re.findall(r'\[([^\]]+)\]', original_text)
        
        if placeholders:
            logger.debug(f"🔍 Найдены плейсхолдеры в параграфе: {placeholders}")
            
            # Заменяем в каждом run отдельно
            for run in paragraph.runs:
                run_text = run.text
                new_run_text = BaseWordTemplateFiller._replace_placeholders_in_string(run_text, data)
                if run_text != new_run_text:
                    logger.debug(f"   Замена в run: {run_text} → {new_run_text}")
                    run.text = new_run_text
            
            # Также заменяем во всём параграфе на случай разрыва между runs
            new_paragraph_text = BaseWordTemplateFiller._replace_placeholders_in_string(original_text, data)
            if original_text != new_paragraph_text:
                # Сохраняем форматирование первого run
                if paragraph.runs:
                    first_run = paragraph.runs[0]
                    paragraph.text = new_paragraph_text
                    # Восстанавливаем стиль первого run
                    for run in paragraph.runs:
                        run.font.name = first_run.font.name
                        run.font.size = first_run.font.size
                        if first_run.font.bold is not None:
                            run.font.bold = first_run.font.bold
                        if first_run.font.italic is not None:
                            run.font.italic = first_run.font.italic
                else:
                    paragraph.text = new_paragraph_text
    
    @staticmethod
    def _replace_all_in_document(doc, data: Dict[str, str]):
        """Заменяет все плейсхолдеры в документе"""
        
        # 1. В параграфах
        for paragraph in doc.paragraphs:
            BaseWordTemplateFiller._replace_in_text(paragraph, data)
        
        # 2. В таблицах
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    # В параграфах ячейки
                    for paragraph in cell.paragraphs:
                        BaseWordTemplateFiller._replace_in_text(paragraph, data)
                    
                    # Прямо в тексте ячейки
                    cell_text = cell.text
                    new_text = BaseWordTemplateFiller._replace_placeholders_in_string(cell_text, data)
                    if cell_text != new_text:
                        cell.text = new_text
        
        # 3. В заголовках
        for section in doc.sections:
            header = section.header
            for paragraph in header.paragraphs:
                BaseWordTemplateFiller._replace_in_text(paragraph, data)
            
            footer = section.footer
            for paragraph in footer.paragraphs:
                BaseWordTemplateFiller._replace_in_text(paragraph, data)
    
    @staticmethod
    def cleanup_temp_file(file_path: str):
        """Удаляет временный файл"""
        try:
            if os.path.exists(file_path):
                os.unlink(file_path)
                logger.debug(f"🗑️ Удален временный файл: {file_path}")
        except Exception as e:
            logger.warning(f"⚠️ Не удалось удалить временный файл: {e}")
    
    @staticmethod
    def cleanup_sandbox():
        """Очищает всю папку sandbox"""
        try:
            if os.path.exists(BaseWordTemplateFiller.SANDBOX_DIR):
                # Удаляем все файлы в папке
                for filename in os.listdir(BaseWordTemplateFiller.SANDBOX_DIR):
                    file_path = os.path.join(BaseWordTemplateFiller.SANDBOX_DIR, filename)
                    try:
                        if os.path.isfile(file_path):
                            os.unlink(file_path)
                    except Exception as e:
                        logger.warning(f"⚠️ Не удалось удалить файл {filename}: {e}")
                
                logger.info(f"🗑️ Папка sandbox очищена: {BaseWordTemplateFiller.SANDBOX_DIR}")
        except Exception as e:
            logger.warning(f"⚠️ Не удалось очистить папку sandbox: {e}")


class WordTemplateFiller(BaseWordTemplateFiller):
    """Класс для заполнения шаблонов Word документов"""
    
    @staticmethod
    def fill_template(template_path: str, data: Dict[str, str]) -> Optional[str]:
        """
        Заполняет шаблон Word документа
        
        Args:
            template_path: Путь к шаблону Word
            data: Данные для заполнения
            
        Returns:
            Путь к заполненному файлу или None при ошибке
        """
        
        if not os.path.exists(template_path):
            logger.error(f"❌ Шаблон не найден: {template_path}")
            return None
        
        try:
            # Загружаем шаблон
            doc = Document(template_path)
            
            logger.info(f"🔍 Заполняем шаблон: {os.path.basename(template_path)}")
            
            # Проходим по всему документу и заменяем
            WordTemplateFiller._replace_all_in_document(doc, data)
            
            # Создаем временный файл В ПАПКЕ SANDBOX
            temp_path = WordTemplateFiller._get_temp_file_path(
                prefix=os.path.splitext(os.path.basename(template_path))[0],
                suffix=".docx"
            )
            
            doc.save(temp_path)
            logger.info(f"✅ Шаблон заполнен и сохранен в sandbox: {temp_path}")
            
            return temp_path
            
        except Exception as e:
            logger.error(f"❌ Ошибка заполнения шаблона: {e}")
            return None
    
    @staticmethod
    def fill_sanitation_minimum_template(template_path: str, data: Dict[str, str]) -> Optional[str]:
        """Заполняет шаблон referral_sanitary_minimum.docx"""
        return WordTemplateFiller.fill_template(template_path, data)

    @staticmethod
    def fill_medical_exam_direction_template(template_path: str, data: Dict[str, str]) -> Optional[str]:
        """Заполняет шаблон referral_for_medical_examination.docx"""
        return WordTemplateFiller.fill_template(template_path, data)

    @staticmethod
    def fill_academy_health_template(template_path: str, data: Dict[str, str]) -> Optional[str]:
        """Заполняет шаблон referral_health_academy.docx"""
        return WordTemplateFiller.fill_template(template_path, data)

    @staticmethod
    def fill_access_card_template(template_path: str, data: Dict[str, str]) -> Optional[str]:
        """Заполняет шаблон access_card.docx"""
        return WordTemplateFiller.fill_template(template_path, data)
    
    # ===== МЕТОДЫ ДЛЯ СОЗДАНИЯ ДАННЫХ =====
    
    @staticmethod
    def create_data_from_card(parsed_data: Dict[str, str]) -> Dict[str, str]:
        """
        Создает универсальный словарь данных из данных карточки
        
        Args:
            parsed_data: Распарсенные данные из карточки
            
        Returns:
            Словарь данных для заполнения шаблонов
        """
        data = {}
        
        # Базовые поля которые есть во всех шаблонах
        data["ФИО кандидата"] = parsed_data.get("candidate_name", "Не указано")
        data["ФИО рекрутера"] = parsed_data.get("recruiter_name", "Не указано")
        data["Должность"] = parsed_data.get("position", "Не указано")
        data["Подразделение"] = parsed_data.get("department", "Не указано")
        data["Дата текущая"] = datetime.now().strftime("%d.%m.%Y")
        
        return data
    
    @staticmethod
    def create_sanitation_minimum_data(candidate_name: str, recruiter_name: str) -> Dict[str, str]:
        """
        Создает данные для НАПРАВЛЕНИЕ САНМИН.docx
        
        Args:
            candidate_name: ФИО кандидата
            recruiter_name: ФИО рекрутера
            
        Returns:
            Словарь данных
        """
        return {
            "ФИО кандидата": candidate_name,
            "ФИО рекрутера": recruiter_name,
            "Дата текущая": datetime.now().strftime("%d.%m.%Y")
        }
    
    @staticmethod
    def create_medical_exam_direction_data(candidate_name: str, recruiter_name: str, 
                                           position: str, department: str) -> Dict[str, str]:
        """
        Создает данные для Направление на МО.docx
        
        Args:
            candidate_name: ФИО кандидата
            recruiter_name: ФИО рекрутера
            position: Должность
            department: Подразделение
            
        Returns:
            Словарь данных
        """
        return {
            "ФИО кандидата": candidate_name,
            "ФИО рекрутера": recruiter_name,
            "Должность": position,
            "Подразделение": department,
            "Дата текущая": datetime.now().strftime("%d.%m.%Y")
        }
    
    @staticmethod
    def create_academy_health_data(candidate_name: str, recruiter_name: str, position: str, department: str) -> Dict[str, str]:
        """
        Создает данные для Направление в Академию здоровья.docx
        
        Args:
            candidate_name: ФИО кандидата
            recruiter_name: ФИО рекрутера
            
        Returns:
            Словарь данных
        """
        return {
            "ФИО кандидата": candidate_name,
            "ФИО рекрутера": recruiter_name,
            "должность": position,
            "подразделение": department,
            "Дата текущая": datetime.now().strftime("%d.%m.%Y")
        }
    
    @staticmethod
    def create_access_card_data(candidate_name: str, recruiter_name: str, 
                                position: str, department: str) -> Dict[str, str]:
        """
        Создает данные для заявки на пропуск
        
        Args:
            candidate_name: ФИО кандидата
            recruiter_name: ФИО рекрутера
            position: Должность
            department: Подразделение
            
        Returns:
            Словарь данных
        """
        return {
            "ФИО кандидата": candidate_name,
            "должность": position,
            "подразделение": department,
            "ФИО рекрутера": recruiter_name,
            "дата": datetime.now().strftime("%d.%m.%Y")
        }