"""
Сервис для постановки писем в очередь отложенной отправки.

Архитектура:
  - Webhook-сервис рендерит письмо и вызывает EmailQueueService.enqueue(...)
  - Данные сохраняются в kaitenhr.scheduled_emails на DB_HOST
  - Airflow DAG `scheduled_email_sender` опрашивает таблицу каждые 5 минут
    и отправляет письма, у которых scheduled_at_utc <= NOW()
"""

import base64
import os
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from loguru import logger
from sqlalchemy import text
from sqlalchemy.orm import Session

from services.addon_plugin.models.database import ScheduledEmail, get_global_engine

# MIME-тип по расширению файла
_MIME_TYPES: Dict[str, str] = {
    ".pdf":  "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".png":  "image/png",
    ".jpg":  "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif":  "image/gif",
}


class EmailQueueService:
    """
    Добавляет письма в очередь отложенной отправки и позволяет отменять их.

    Создаёт таблицу kaitenhr.scheduled_emails автоматически при первом использовании.
    Инстанс рекомендуется создавать один раз и переиспользовать (singleton).
    """

    def __init__(self) -> None:
        self._engine = get_global_engine()
        self._ensure_schema_and_table()

    # ------------------------------------------------------------------
    # Внутренние методы
    # ------------------------------------------------------------------

    def _ensure_schema_and_table(self) -> None:
        """Создать схему kaitenhr и таблицу scheduled_emails если их нет."""
        # engine.begin() корректно коммитит DDL в SQLAlchemy 1.4/2.x.
        with self._engine.begin() as conn:
            conn.execute(text("CREATE SCHEMA IF NOT EXISTS kaitenhr"))
        ScheduledEmail.__table__.create(self._engine, checkfirst=True)
        logger.debug("✅ EmailQueue: таблица kaitenhr.scheduled_emails готова")

    def _normalize_utc(self, dt: datetime) -> datetime:
        """Привести datetime к UTC (с tzinfo)."""
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    # ------------------------------------------------------------------
    # Публичный API
    # ------------------------------------------------------------------

    @staticmethod
    def _encode_attachments(attachment_paths: List[str]) -> List[dict]:
        """Read files from disk and encode them as base64 for DB storage."""
        result = []
        for path in attachment_paths:
            if not os.path.exists(path):
                logger.warning(f"⚠️ EmailQueue: вложение не найдено: {path}")
                continue
            ext = os.path.splitext(path)[1].lower()
            mime_type = _MIME_TYPES.get(ext, "application/octet-stream")
            with open(path, "rb") as f:
                content_b64 = base64.b64encode(f.read()).decode("ascii")
            result.append({
                "filename": os.path.basename(path),
                "content_b64": content_b64,
                "mime_type": mime_type,
            })
        return result

    def enqueue(
        self,
        from_email: str,
        to_emails: List[str],
        subject: str,
        body: str,
        scheduled_at_utc: datetime,
        cc_emails: Optional[List[str]] = None,
        bcc_emails: Optional[List[str]] = None,
        is_html: bool = True,
        email_type: Optional[str] = None,
        metadata: Optional[dict] = None,
        external_id: Optional[str] = None,
        max_attempts: int = 3,
        attachment_paths: Optional[List[str]] = None,
    ) -> str:
        """
        Добавить письмо в очередь на отложенную отправку.

        Args:
            from_email:        Email отправителя (должен быть в hr_yandex_smtp_accounts).
            to_emails:         Список получателей.
            subject:           Тема письма.
            body:              Готовое тело письма (HTML или текст).
            scheduled_at_utc:  Когда отправить (UTC). Если прошедшее — отправится при ближайшем запуске DAG.
            cc_emails:         Копия.
            bcc_emails:        Скрытая копия.
            is_html:           True если body — HTML.
            email_type:        Метка типа письма для аналитики/логов.
            metadata:          Произвольный dict (card_id, candidate_name и т.д.).
            external_id:       Идемпотентный ключ. Если передан и уже существует —
                               письмо НЕ дублируется, возвращается ID существующей записи.
            max_attempts:      Максимальное число попыток отправки.

        Returns:
            str: UUID добавленной (или уже существующей) записи.
        """
        if not to_emails:
            raise ValueError("to_emails не может быть пустым")

        now = datetime.now(timezone.utc)
        scheduled = self._normalize_utc(scheduled_at_utc)

        with Session(self._engine) as session:
            # Идемпотентность: не добавляем дубль по external_id
            if external_id:
                existing = (
                    session.query(ScheduledEmail)
                    .filter_by(external_id=external_id)
                    .first()
                )
                if existing:
                    logger.info(
                        f"⏭️ EmailQueue: external_id={external_id!r} уже в очереди "
                        f"(status={existing.status}), пропускаем"
                    )
                    return str(existing.id)

            encoded_attachments = (
                self._encode_attachments(attachment_paths) if attachment_paths else None
            )
            record = ScheduledEmail(
                id=uuid.uuid4(),
                external_id=external_id,
                status="pending",
                scheduled_at_utc=scheduled,
                from_email=from_email,
                to_emails=to_emails,
                cc_emails=cc_emails or [],
                bcc_emails=bcc_emails or [],
                subject=subject,
                body=body,
                is_html=is_html,
                email_type=email_type,
                email_metadata=metadata,
                attachments=encoded_attachments,
                attempt_count=0,
                max_attempts=max_attempts,
                created_at=now,
                updated_at=now,
            )
            session.add(record)
            session.commit()
            record_id = str(record.id)

        recipients_preview = ", ".join(to_emails[:2]) + ("..." if len(to_emails) > 2 else "")
        logger.info(
            f"✅ EmailQueue: [{email_type}] → {recipients_preview} "
            f"на {scheduled.strftime('%d.%m.%Y %H:%M UTC')}"
        )
        return record_id

    def cancel(self, record_id: str) -> bool:
        """
        Отменить письмо в очереди (только pending → cancelled).

        Returns:
            bool: True если письмо найдено и отменено, False если не найдено или уже не pending.
        """
        with Session(self._engine) as session:
            record = (
                session.query(ScheduledEmail)
                .filter_by(id=record_id, status="pending")
                .first()
            )
            if not record:
                return False
            record.status = "cancelled"
            record.updated_at = datetime.now(timezone.utc)
            session.commit()
        logger.info(f"🚫 EmailQueue: письмо {record_id} отменено")
        return True
