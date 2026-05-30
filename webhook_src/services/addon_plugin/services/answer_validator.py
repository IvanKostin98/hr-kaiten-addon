"""
Валидация ответов анкеты по правилам из опросника (required, regex).
Правила задаются в анкете; здесь только применение без записи в БД.
"""
import re
from typing import Dict, Tuple, Any, Optional


def _extract_value(answer_data: Any) -> str:
    """Извлечь строковое значение ответа из answer_data (value или dict с value)."""
    if answer_data is None:
        return ""
    if isinstance(answer_data, dict):
        return (answer_data.get("value") or "").strip()
    return str(answer_data).strip() if answer_data else ""


class AnswerValidator:
    """
    Проверка ответов по правилам анкеты.
    Правила: { question_num: { "required": bool, "pattern": str|None, "message": str } }
    """

    DEFAULT_REQUIRED_MESSAGE = "Обязательное поле"
    DEFAULT_FORMAT_MESSAGE = "Неверный формат"

    @classmethod
    def validate(
        cls,
        answers_dict: Dict[str, Any],
        validation_rules: Dict[str, Dict[str, Any]],
    ) -> Tuple[bool, Dict[str, str]]:
        """
        Проверить ответы по правилам.

        Args:
            answers_dict: { question_num_str: value или { "value": ..., "guid": ... } }
            validation_rules: { question_num_str: { "required": bool, "pattern": str|None, "message": str } }

        Returns:
            (is_valid, errors) где errors = { question_num_str: "текст ошибки" }
        """
        errors: Dict[str, str] = {}

        for qnum_str, rule in validation_rules.items():
            if not isinstance(rule, dict):
                continue

            required = rule.get("required", False)
            pattern = rule.get("pattern")
            message = rule.get("message") or cls.DEFAULT_FORMAT_MESSAGE
            required_message = rule.get("required_message") or cls.DEFAULT_REQUIRED_MESSAGE

            value = _extract_value(answers_dict.get(qnum_str))

            if required and not value:
                errors[qnum_str] = required_message
                continue

            if not value:
                continue

            if pattern:
                try:
                    if not re.match(pattern, value):
                        errors[qnum_str] = message
                except re.error:
                    pass

        return (len(errors) == 0, errors)
