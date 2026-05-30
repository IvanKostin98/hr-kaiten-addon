"""
Сервис для присвоения метки карточке по ответу на вопрос «Укажите функцию (тег)».
Используется после сохранения ответов анкеты: значение ответа добавляется как тег в Kaiten.
"""
from typing import Optional, Dict, Any

# Текст вопроса в анкете, по которому определяем ответ для метки
QUESTION_TEXT_FUNCTION_TAG = "Укажите функцию (тег)"

# Допустимые значения ответа — ими же называются метки в Kaiten
ALLOWED_TAG_VALUES = ("Завод A", "Завод B", "Индирект", "Коммерция", "Админы")


def extract_tag_value_from_answers(
    questionnaire_service: Any,
    questionnaire_id: int,
    answers_dict: Dict[str, Any],
) -> Optional[str]:
    """
    Из ответов анкеты извлекает значение для метки карточки (вопрос «Укажите функцию (тег)»).
    Возвращает значение только если оно входит в ALLOWED_TAG_VALUES.
    """
    try:
        data = questionnaire_service.get_questionnaire_json(questionnaire_id)
    except Exception:
        return None
    steps = data.get("steps") or []
    question_num = None
    for step in steps:
        for q in step.get("questions") or []:
            if (q.get("text") or "").strip() == QUESTION_TEXT_FUNCTION_TAG:
                question_num = q.get("questionNumber")
                break
        if question_num is not None:
            break
    if question_num is None:
        return None
    raw = answers_dict.get(str(question_num))
    if raw is None:
        return None
    if isinstance(raw, dict):
        value = (raw.get("value") or "").strip()
    else:
        value = str(raw).strip()
    if not value:
        return None
    if value in ALLOWED_TAG_VALUES:
        return value
    return None
