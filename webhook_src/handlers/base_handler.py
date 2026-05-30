from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
from loguru import logger

from api.kaiten_client import KaitenClient
from core.config import settings


class BaseHandler(ABC):
    def __init__(self, kaiten_client: KaitenClient):
        self.kaiten_client = kaiten_client

    @abstractmethod
    async def handle(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        pass

    @staticmethod
    def _resolve_sender_user_id(payload: Dict[str, Any], author_user_id: str) -> Optional[str]:
        """Определить user_id отправителя для писем.

        Если автор события (author_user_id) есть в USER_MAPPING — используем его.
        Если нет (например, карточку двинул автосервис) — ищем рекрутера из карточки:
          1. Парсим описание карточки, берём Email рекрутера.
          2. Ищем совпадение по yandex_email в USER_MAPPING.
          3. Не нашли — возвращаем None (вызвавший код сам отправляет алерт и прекращает обработку).
        """
        if author_user_id in settings.user_mapping:
            return author_user_id

        logger.warning(
            f"⚠️ Автор {author_user_id!r} не найден в USER_MAPPING — "
            f"пробуем определить отправителя по Email рекрутера из карточки"
        )

        try:
            from handlers.card_data_parser import CardDataParser
            card_description = (
                payload.get("data", {}).get("old", {}).get("description", "")
            )
            parsed = CardDataParser.parse_card_description(card_description)
            recruiter_emails = CardDataParser.get_email_list(parsed, "recruiter_email")
            if recruiter_emails:
                recruiter_email = recruiter_emails[0].lower()
                for uid, data in settings.user_mapping.items():
                    if data.get("yandex_email", "").lower() == recruiter_email:
                        logger.info(
                            f"🔄 Автор не в маппинге → отправляем от рекрутера "
                            f"{recruiter_email} (user_id={uid})"
                        )
                        return uid
                logger.warning(
                    f"⚠️ Email рекрутера {recruiter_email!r} не найден в USER_MAPPING"
                )
        except Exception as e:
            logger.warning(f"⚠️ Ошибка резолва отправителя по рекрутеру: {e}")

        logger.warning("⚠️ Не удалось определить отправителя (ни автор, ни рекрутер)")
        return None