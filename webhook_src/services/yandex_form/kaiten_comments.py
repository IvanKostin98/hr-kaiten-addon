"""
Модуль для работы с комментариями в карточках Kaiten
"""

import re
from typing import Optional, Dict, Any
from loguru import logger

from api.kaiten_client import KaitenClient
from handlers.card_data_parser import CardDataParser
from core.config import settings


def normalize_fio(fio: str) -> str:
    """
    Нормализация ФИО для сравнения: приводим к нижнему регистру, убираем лишние пробелы, сортируем слова
    
    Args:
        fio: ФИО для нормализации
        
    Returns:
        Нормализованное ФИО
    """
    if not fio:
        return ""
    # Приводим к нижнему регистру
    normalized = fio.lower().strip()
    # Убираем множественные пробелы
    normalized = re.sub(r'\s+', ' ', normalized)
    # Разбиваем на слова и сортируем для сравнения (чтобы учитывать разный порядок)
    words = sorted(normalized.split())
    return " ".join(words)


def fio_match(fio1: str, fio2: str) -> bool:
    """
    Проверка совпадения ФИО с учетом нормализации
    
    Args:
        fio1: Первое ФИО
        fio2: Второе ФИО
        
    Returns:
        True если ФИО совпадают, False в противном случае
    """
    norm1 = normalize_fio(fio1)
    norm2 = normalize_fio(fio2)
    # Проверяем, что все слова из одного ФИО есть в другом
    words1 = set(norm1.split())
    words2 = set(norm2.split())
    # Если одно из множеств пустое - не совпадает
    if not words1 or not words2:
        return False
    # Если одно множество полностью содержится в другом - совпадает
    # Это позволяет находить совпадения даже если в одном есть отчество, а в другом нет
    return words1.issubset(words2) or words2.issubset(words1)


def generate_answers_table(body_json_dict: Dict[str, Any]) -> str:
    """
    Генерация markdown таблицы с ответами из body_json (в формате как в основной программе)
    
    Args:
        body_json_dict: Словарь с вопросами и ответами
        
    Returns:
        Markdown строка с таблицей
    """
    if not body_json_dict:
        return ""
    
    rows = []
    rows.append("> *Ручные изменения в описании карточки не допускаются*")
    rows.append("")  # Пустая строка между примечанием и таблицей
    rows.append("| **№** | **Вопрос** | **Ответ** |")
    rows.append("|-------|------------|-----------|")
    
    row_index = 0
    
    for question, answer in body_json_dict.items():
        # Пропускаем пустые вопросы
        if not question or not question.strip():
            continue
        
        # Обрабатываем вложенные объекты (например, {"Другое": "текст"})
        if isinstance(answer, dict):
            answer_text = ", ".join([f"{k}: {v}" for k, v in answer.items()])
        else:
            answer_text = str(answer) if answer else ''
        
        # Пропускаем пустые ответы
        if not answer_text or not answer_text.strip():
            continue
        
        # Экранируем специальные символы markdown
        question_text = question.replace("|", "\\|").replace("\n", " ")
        answer_text = answer_text.replace("|", "\\|").replace("\n", " ")
        
        row_index += 1
        question_label = str(row_index)  # Порядковый номер строки (1, 2, 3...)
        
        rows.append(f"| {question_label} | {question_text} | {answer_text} |")
    
    # Если нет ответов, возвращаем пустую строку
    if len(rows) <= 2:
        logger.warning("Нет заполненных ответов для форматирования")
        return ""
    
    markdown_table = "\n".join(rows) + "\n\n"
    return markdown_table


async def find_card_by_fio(fio: str) -> Optional[str]:
    """
    Поиск карточки в Kaiten по ФИО
    
    Получает все карточки из пространства и проверяет таблицу в описании через CardDataParser.
    Сопоставляет "ФИО кандидата" из таблицы описания карточки с "ФИО новичка" из вебхука.
    
    Args:
        fio: ФИО новичка из вебхука (ключ "ФИО новичка")
        
    Returns:
        ID карточки или None если не найдена
    """
    if not fio:
        return None
    
    try:
        kaiten_client = KaitenClient()
        # Получаем space_id из config
        space_id = settings.source_space_id
        
        if not space_id:
            logger.warning("⚠️ SOURCE_SPACE_ID не установлен, поиск невозможен")
            return None
        
        logger.debug(f"🔍 Поиск карточки по ФИО '{fio}' в пространстве {space_id}")
        
        # Получаем все доски из пространства
        boards = await kaiten_client.get_space_boards(str(space_id))
        if not boards:
            logger.debug(f"🔍 В пространстве {space_id} не найдено досок")
            return None
        
        logger.debug(f"🔍 Найдено {len(boards)} досок в пространстве {space_id}, проверяем карточки...")
        
        # Проходим по всем доскам и проверяем карточки
        for board in boards:
            board_id = str(board.get('id'))
            board_title = board.get('title', '')
            
            # Получаем все карточки из доски
            cards = await kaiten_client.get_cards_in_board(board_id, limit=1000)
            if not cards:
                continue
            
            logger.debug(f"   Проверяем доску {board_id} '{board_title}': {len(cards)} карточек")
            
            # Проверяем каждую карточку
            for card in cards:
                card_id = card.get('id')
                card_title = card.get('title', '')
                card_description = card.get('description', '')
                
                # Извлекаем "ФИО кандидата" из таблицы описания через CardDataParser
                if card_description:
                    try:
                        parsed_data = CardDataParser.parse_card_description(card_description)
                        candidate_fio = CardDataParser.get_field(parsed_data, "candidate_name", "")
                        
                        if candidate_fio:
                            # Сравниваем "ФИО кандидата" из карточки с "ФИО новичка" из вебхука
                            if fio_match(fio, candidate_fio):
                                logger.info(f"✅ Найдена карточка по ФИО кандидата: {card_id} - {card_title} (ФИО кандидата: {candidate_fio})")
                                return str(card_id)
                    except Exception as parse_error:
                        logger.debug(f"⚠️ Не удалось распарсить описание карточки {card_id}: {parse_error}")
                        # Если парсинг не удался, пробуем поиск по названию как fallback
                        if fio_match(fio, card_title):
                            logger.info(f"✅ Найдена карточка по ФИО в названии (fallback): {card_id} - {card_title}")
                            return str(card_id)
                else:
                    # Если описания нет, проверяем только название
                    if fio_match(fio, card_title):
                        logger.info(f"✅ Найдена карточка по ФИО в названии: {card_id} - {card_title}")
                        return str(card_id)
        
        logger.warning(f"⚠️ Карточка не найдена по ФИО новичка: {fio}")
        return None
        
    except Exception as e:
        logger.error(f"❌ Ошибка поиска карточки по ФИО '{fio}': {e}")
        logger.exception(e)
        return None


async def add_comment_to_card(
    card_id: str, 
    form_name: str, 
    body_json_dict: Dict[str, Any],
    username: Optional[str] = None,
    useremail: Optional[str] = None,
    date_of_response: Optional[str] = None,
    path_of_response: Optional[str] = None
):
    """
    Добавление комментария с таблицей ответов в карточку Kaiten
    
    Args:
        card_id: ID карточки
        form_name: Название формы
        body_json_dict: Словарь с вопросами и ответами
        username: ФИО того, кто проходит опрос
        useremail: Email того, кто проходит опрос
        date_of_response: Дата прохождения опроса
        path_of_response: Ссылка на ответ
    """
    try:
        kaiten_client = KaitenClient()
        
        # Генерируем markdown таблицу с ответами
        markdown_table = generate_answers_table(body_json_dict)
        
        if not markdown_table:
            logger.warning(f"⚠️ Не удалось сгенерировать таблицу для карточки {card_id}")
            return
        
        # Формируем информацию о прохождении опроса
        info_lines = []
        if username:
            info_lines.append(f"**ФИО респондента:** {username}")
        else:
            info_lines.append("**ФИО респондента:** None")
        
        if useremail:
            info_lines.append(f"**Email респондента:** {useremail}")
        else:
            info_lines.append("**Email респондента:** None")
        
        if date_of_response:
            info_lines.append(f"**Дата прохождения:** {date_of_response}")
        else:
            info_lines.append("**Дата прохождения:** None")
        
        info_text = "\n".join(info_lines)
        
        # Добавляем ссылку на ответ, если есть
        response_link = ""
        if path_of_response:
            response_link = f"\n**Ссылка на ответ:** [{path_of_response}]({path_of_response})"
        
        # Формируем текст комментария (markdown формат)
        comment_text = f"## 📋 {form_name}\n\n{info_text}{response_link}\n\n{markdown_table}"
        
        # Добавляем комментарий
        success = await kaiten_client.add_card_comment(card_id, comment_text)
        
        if success:
            logger.info(f"✅ Комментарий добавлен в карточку {card_id}")
        else:
            logger.warning(f"⚠️ Не удалось добавить комментарий в карточку {card_id}")
            
    except Exception as e:
        logger.error(f"❌ Ошибка добавления комментария в карточку {card_id}: {e}")
        logger.exception(e)


async def process_card_comment(
    fio: str, 
    form_name: str, 
    body_json_dict: Dict[str, Any],
    username: Optional[str] = None,
    useremail: Optional[str] = None,
    date_of_response: Optional[str] = None,
    path_of_response: Optional[str] = None
):
    """
    Асинхронная обработка: поиск карточки и добавление комментария
    
    Args:
        fio: ФИО для поиска карточки
        form_name: Название формы
        body_json_dict: Словарь с вопросами и ответами
        username: ФИО того, кто проходит опрос
        useremail: Email того, кто проходит опрос
        date_of_response: Дата прохождения опроса
        path_of_response: Ссылка на ответ
    """
    try:
        # Ищем карточку по ФИО
        card_id = await find_card_by_fio(fio)
        
        if card_id:
            # Добавляем комментарий в карточку
            await add_comment_to_card(
                card_id, 
                form_name, 
                body_json_dict,
                username=username,
                useremail=useremail,
                date_of_response=date_of_response,
                path_of_response=path_of_response
            )
        else:
            logger.info(f"⏭️ Карточка не найдена по ФИО '{fio}', пропускаем добавление комментария")
    except Exception as e:
        logger.error(f"❌ Ошибка обработки комментария для карточки: {e}")
        logger.exception(e)
