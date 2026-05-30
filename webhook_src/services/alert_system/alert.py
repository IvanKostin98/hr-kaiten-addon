import html
import os
import traceback
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

from loguru import logger

from core.config import settings

# Регистрируем уровень ALERT (оранжевый), чтобы logger.log("ALERT", ...) работал везде, в т.ч. в тестах
logger.level("ALERT", no=35, color="<fg #FFA500>", icon="⚠️")
from emails.yandex_email_client import YandexSendClient


@dataclass(frozen=True)
class AlertContext:
    """Дополнительный контекст события для алерта (всё опционально)."""

    service: Optional[str] = None
    operation: Optional[str] = None
    kaiten_card_id: Optional[str] = None
    candidate_name: Optional[str] = None
    extra: Optional[Dict[str, Any]] = None


def _traceback_text_from_exc(exc: BaseException) -> str:
    try:
        return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    except Exception:
        return "None"


class AlertService:
    """
    Алертинг для HR-системы.
    При сбое операции (письмо, черновик, встреча) отправляет письмо на почту отправителя.
    """

    def __init__(self, send_client: Optional[YandexSendClient] = None):
        self.send_client = send_client or YandexSendClient()

    def _get_sender_credentials(self, kaiten_user_id: str) -> Optional[Dict[str, str]]:
        return settings.user_mapping.get(str(kaiten_user_id))

    def _load_template(self) -> str:
        template_path = os.path.join("services", "alert_system", "templates", "alert_email.html")
        with open(template_path, "r", encoding="utf-8") as f:
            return f.read()

    @staticmethod
    def _safe(v: Any) -> str:
        return "None" if v is None else str(v)

    def _render_html(
        self,
        *,
        title: str,
        human_message: str,
        error_type: str,
        error_message: str,
        traceback_text: str,
        context: AlertContext,
        has_exception: bool = False,
    ) -> str:
        tpl = self._load_template()
        extra_lines = []
        if context.extra:
            for k, v in context.extra.items():
                if k == "recruiter_emails":
                    continue
                extra_lines.append(f"{self._safe(k)}: {self._safe(v)}")
        extra_block = "\n".join(extra_lines) if extra_lines else "—"
        now_str = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
        kaiten_base = getattr(settings, "kaiten_base_url", "https://company.kaiten.ru/api/latest")
        if isinstance(kaiten_base, str) and kaiten_base:
            kaiten_web_base = kaiten_base.replace("/api/latest", "").rstrip("/") or "https://company.kaiten.ru"
        else:
            kaiten_web_base = "https://company.kaiten.ru"
        space_id = getattr(settings, "source_space_id", None) or (context.extra or {}).get("space_id")
        if context.kaiten_card_id and space_id:
            kaiten_card_url = f"{kaiten_web_base}/space/{space_id}/boards/card/{context.kaiten_card_id}"
        elif context.kaiten_card_id:
            kaiten_card_url = f"{kaiten_web_base}/card/{context.kaiten_card_id}"
        else:
            kaiten_card_url = ""
        if has_exception and (error_type or error_message or traceback_text):
            error_section = (
                '<div class="block-title">Ошибка</div>\n'
                '<table class="kv" role="presentation">\n'
                f'<tr><td class="key">Тип</td><td>{html.escape(error_type)}</td></tr>\n'
                f'<tr><td class="key">Сообщение</td><td>{html.escape(error_message)}</td></tr>\n'
                "</table>\n"
                '<div class="block-title">Traceback</div>\n'
                f"<pre>{html.escape(traceback_text)}</pre>"
            )
        else:
            error_section = ""
        card_link_html = f'<a href="{html.escape(kaiten_card_url)}">{html.escape(kaiten_card_url)}</a>' if kaiten_card_url else "—"
        values = {
            "title": html.escape(title),
            "now": html.escape(now_str),
            "human_message": html.escape(human_message),
            "service": html.escape(self._safe(context.service)),
            "operation": html.escape(self._safe(context.operation)),
            "kaiten_card_id": html.escape(self._safe(context.kaiten_card_id)),
            "kaiten_card_link": card_link_html,
            "candidate_name": html.escape(self._safe(context.candidate_name)),
            "extra": html.escape(extra_block),
            "error_section": error_section,
            "signature": "alert_hr_system",
        }
        for key, val in values.items():
            tpl = tpl.replace("{" + key + "}", val)
        return tpl

    async def send_alert(
        self,
        *,
        kaiten_user_id: str,
        title: str,
        human_message: str,
        exc: Optional[BaseException] = None,
        context: Optional[AlertContext] = None,
    ) -> bool:
        """Отправить алерт: письмо С почты MONITOR. Получатель: автор действия → email рекрутера из карточки → fallback."""
        context = context or AlertContext()
        monitor_id = getattr(settings, "alert_sender_user_id", "MONITOR")
        sender_data = self._get_sender_credentials(monitor_id)
        if not sender_data:
            logger.error(f"❌ AlertService: не найдены креды пользователя {monitor_id} (алерты должны идти с USER_MONITOR_EMAIL)")
            return False
        from_email = sender_data.get("yandex_email")
        app_password = sender_data.get("app_email_password")
        if not from_email or not app_password:
            logger.error(f"❌ AlertService: пустые креды для {monitor_id}")
            return False
        to_email = None
        recipient_data = self._get_sender_credentials(kaiten_user_id)
        if recipient_data and recipient_data.get("yandex_email"):
            to_email = recipient_data["yandex_email"]
        if not to_email and context.extra:
            recruiter_emails = context.extra.get("recruiter_emails")
            if isinstance(recruiter_emails, list) and recruiter_emails and recruiter_emails[0]:
                to_email = recruiter_emails[0] if isinstance(recruiter_emails[0], str) else str(recruiter_emails[0])
            elif isinstance(recruiter_emails, str) and recruiter_emails:
                to_email = recruiter_emails
        if not to_email:
            to_email = getattr(settings, "alert_fallback_email", "hr-alerts@example.com")
            logger.info(f"📧 AlertService: получатель алерта — fallback {to_email}")
        to_emails = [to_email]
        subject = f"⚠️ HR ALERT: {title}"
        if exc:
            error_type = type(exc).__name__
            error_message = str(exc)
            tb_text = _traceback_text_from_exc(exc)
        else:
            error_type = ""
            error_message = ""
            tb_text = ""
        body_html = self._render_html(
            title=title,
            human_message=human_message,
            error_type=error_type,
            error_message=error_message,
            traceback_text=tb_text,
            context=context,
            has_exception=exc is not None,
        )
        card_part = f", карточка {context.kaiten_card_id}" if context.kaiten_card_id else ""
        logger.log("ALERT", f"{title} | получатель: {to_email}{card_part}")
        try:
            self.send_client.add_user_credentials(from_email, app_password)
            ok = await self.send_client.send_email(
                from_email=from_email,
                to_emails=to_emails,
                subject=subject,
                body=body_html,
                is_html=True,
            )
            if ok:
                logger.log("ALERT", f"Отправлен: {title}")
            return ok
        except Exception as e:
            logger.error(f"❌ AlertService: ошибка отправки алерта: {e}")
            logger.exception(e)
            return False


class KaitenWebhookAlerts(AlertService):
    """
    Алерты для вебхука Kaiten (онбординг и пребординг).
    Собирает все сценарии уведомлений в одном месте, без дублирования в хендлерах.
    """

    async def alert_meeting_failed(
        self,
        kaiten_user_id: str,
        card_id: str,
        candidate_name: str,
        meeting_kind: str,
        recruiter_emails: Optional[List[str]] = None,
    ) -> bool:
        """Встреча в календаре не создана."""
        extra: Dict[str, Any] = {"meeting": meeting_kind}
        if recruiter_emails:
            extra["recruiter_emails"] = recruiter_emails
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Встреча не поставлена",
            human_message=f"Не удалось создать встречу в календаре: {meeting_kind}. Проверьте календарь и учётные данные.",
            context=AlertContext(
                service="kaiten-webhook",
                operation="create_meeting",
                kaiten_card_id=str(card_id),
                candidate_name=candidate_name,
                extra=extra,
            ),
        )

    async def alert_action_failed(
        self,
        kaiten_user_id: str,
        card_id: str,
        candidate_name: str,
        action_description: str,
        column_name: Optional[str] = None,
        recruiter_emails: Optional[List[str]] = None,
    ) -> bool:
        """Действие не выполнено (письмо, заявка, календарь и т.д.)."""
        human_message = f"Не удалось выполнить действие: {action_description}."
        if column_name:
            human_message += f" Колонка: «{column_name}»."
        human_message += " Проверьте данные карточки, почту и логи; при необходимости повторите действие вручную."
        extra: Dict[str, Any] = {"action": action_description}
        if column_name:
            extra["column"] = column_name
        if recruiter_emails:
            extra["recruiter_emails"] = recruiter_emails
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Действие не выполнено",
            human_message=human_message,
            context=AlertContext(
                service="kaiten-webhook",
                operation="action_failed",
                kaiten_card_id=str(card_id),
                candidate_name=candidate_name,
                extra=extra,
            ),
        )

    async def alert_card_structured_data_missing(
        self,
        kaiten_user_id: str,
        card_id: str,
        column_name: str,
        recruiter_emails: Optional[List[str]] = None,
    ) -> bool:
        """В карточке нет структурированного описания (таблица вопросов/ответов)."""
        human_message = (
            f"В карточке отсутствует структурированное описание (таблица с вопросами и ответами). "
            f"Обработка колонки «{column_name}» пропущена. "
            "Добавьте в описание карточки блок с таблицей (| **№** | **Вопрос** | **Ответ** |) и при необходимости переместите карточку в колонку ещё раз."
        )
        extra: Dict[str, Any] = {"column": column_name}
        if recruiter_emails:
            extra["recruiter_emails"] = recruiter_emails
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Нет структурированных данных в карточке",
            human_message=human_message,
            context=AlertContext(
                service="kaiten-webhook",
                operation="card_structured_data_required",
                kaiten_card_id=card_id,
                candidate_name="—",
                extra=extra,
            ),
        )

    async def alert_approval_emails_missing(
        self,
        kaiten_user_id: str,
        card_id: str,
        candidate_name: str,
        recruiter_emails: Optional[List[str]] = None,
    ) -> bool:
        """Не заполнены email для согласования (руководитель/HRBP)."""
        extra = {"recruiter_emails": recruiter_emails} if recruiter_emails else None
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Не заполнены email для согласования",
            human_message="В карточке не заполнены email для согласования (руководитель/HRBP). Заполните поля и повторите действие.",
            context=AlertContext(
                service="kaiten-webhook",
                operation="email_required",
                kaiten_card_id=str(card_id),
                candidate_name=candidate_name,
                extra=extra,
            ),
        )

    async def alert_manager_email_missing(
        self,
        kaiten_user_id: str,
        card_id: str,
        candidate_name: str,
        recruiter_emails: Optional[List[str]] = None,
    ) -> bool:
        """Не заполнен email руководителя."""
        extra = {"recruiter_emails": recruiter_emails} if recruiter_emails else None
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Не заполнен email руководителя",
            human_message="В карточке не заполнен email руководителя. Заполните поле и повторите действие.",
            context=AlertContext(
                service="kaiten-webhook",
                operation="email_required",
                kaiten_card_id=str(card_id),
                candidate_name=candidate_name,
                extra=extra,
            ),
        )

    async def alert_candidate_email_missing_preboarding(
        self,
        kaiten_user_id: str,
        card_id: str,
        candidate_name: str,
        recruiter_emails: Optional[List[str]] = None,
    ) -> bool:
        """Не заполнен email кандидата — обработка пребординга пропущена."""
        human_message = (
            "В карточке не заполнен email кандидата (поле «Эл. почта кандидата»). "
            "Обработка колонки «Пребординг» пропущена: письма, встречи и заявки не созданы. "
            "Заполните поле в карточке и переместите карточку в колонку ещё раз."
        )
        extra = {"recruiter_emails": recruiter_emails} if recruiter_emails else None
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Не заполнен email кандидата (пребординг)",
            human_message=human_message,
            context=AlertContext(
                service="kaiten-webhook",
                operation="candidate_email_required",
                kaiten_card_id=str(card_id),
                candidate_name=candidate_name,
                extra=extra,
            ),
        )

    async def alert_employee_email_missing(
        self,
        kaiten_user_id: str,
        card_id: str,
        candidate_name: str,
        recruiter_emails: Optional[List[str]] = None,
        skipped_actions: Optional[str] = None,
    ) -> bool:
        """Не заполнен рабочий email сотрудника (эл. почта новичка); при необходимости указываем, что пропущено."""
        human_message = "В карточке не заполнен рабочий email кандидата (поле «Эл. почта новичка»)."
        if skipped_actions:
            human_message += f" В результате не созданы: {skipped_actions}."
        human_message += " Заполните поле в карточке и при необходимости повторите действие или создайте встречу/письмо вручную."
        extra: Optional[Dict[str, Any]] = {"recruiter_emails": recruiter_emails} if recruiter_emails else None
        if extra is not None and skipped_actions:
            extra["skipped_actions"] = skipped_actions
        elif skipped_actions:
            extra = {"skipped_actions": skipped_actions}
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Не заполнен рабочий email кандидата",
            human_message=human_message,
            context=AlertContext(
                service="kaiten-webhook",
                operation="email_required",
                kaiten_card_id=str(card_id),
                candidate_name=candidate_name,
                extra=extra,
            ),
        )

    async def alert_start_date_missing(
        self,
        kaiten_user_id: str,
        card_id: str,
        candidate_name: str,
        column_name: str,
        recruiter_emails: Optional[List[str]] = None,
    ) -> bool:
        """Не заполнена дата выхода — обработка колонки пропущена."""
        human_message = (
            f"В карточке не заполнена дата выхода сотрудника. Обработка колонки «{column_name}» пропущена: "
            "встречи, письма и опросы по этой колонке не созданы.\n\n"
            "Заполните поле **Дата выхода** в карточке (формат ГГГГ-ММ-ДД, например 2025-03-15) и при необходимости "
            "переместите карточку в колонку ещё раз или повторите действие."
        )
        extra = (
            {"recruiter_emails": recruiter_emails, "column": column_name}
            if recruiter_emails
            else {"column": column_name}
        )
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Не заполнена дата выхода в карточке",
            human_message=human_message,
            context=AlertContext(
                service="kaiten-webhook",
                operation="start_date_required",
                kaiten_card_id=str(card_id),
                candidate_name=candidate_name,
                extra=extra,
            ),
        )

    async def alert_start_date_invalid_format(
        self,
        kaiten_user_id: str,
        card_id: str,
        candidate_name: str,
        column_name: str,
        start_date_raw: str,
        recruiter_emails: Optional[List[str]] = None,
    ) -> bool:
        """Дата выхода в неверном формате — обработка колонки пропущена."""
        human_message = (
            f"В карточке указана дата выхода в неверном формате: «{start_date_raw}». "
            f"Обработка колонки «{column_name}» пропущена.\n\n"
            "Исправьте поле **Дата выхода** на формат ГГГГ-ММ-ДД (например 2025-03-15) и при необходимости "
            "переместите карточку в колонку ещё раз."
        )
        extra: Dict[str, Any] = {"column": column_name, "invalid_value": start_date_raw}
        if recruiter_emails:
            extra["recruiter_emails"] = recruiter_emails
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Неверный формат даты выхода в карточке",
            human_message=human_message,
            context=AlertContext(
                service="kaiten-webhook",
                operation="start_date_invalid_format",
                kaiten_card_id=str(card_id),
                candidate_name=candidate_name,
                extra=extra,
            ),
        )

    async def alert_first_day_email_skipped_unsupported_location(
        self,
        kaiten_user_id: str,
        card_id: str,
        candidate_name: str,
        work_mode: str,
        location: str,
        recruiter_emails: Optional[List[str]] = None,
    ) -> bool:
        """Письмо о первом рабочем дне не создано — неподдерживаемая связка режим/локация."""
        work_mode_display = work_mode.strip() or "не указан"
        location_display = location.strip() if location else "не указана"
        human_message = (
            f"Письмо о первом рабочем дне не создано: в карточке указан режим работы «{work_mode_display}» и локация «{location_display}».\n\n"
            "Для автоматического создания письма о первом рабочем дне необходимо, чтобы в карточке было указано одно из:\n"
            "• Режим работы: **Удаленный** — тогда будет использован шаблон для удалённого формата;\n"
            "• Локация: **Москва** (или МСК) — шаблон для офиса в Москве;\n"
            "• Локация: **Омск** — шаблон для офиса в Омске.\n\n"
            "Исправьте режим работы или локацию в карточке и при необходимости создайте письмо вручную."
        )
        extra = (
            {"recruiter_emails": recruiter_emails, "work_mode": work_mode, "location": location}
            if recruiter_emails
            else {"work_mode": work_mode, "location": location}
        )
        return await self.send_alert(
            kaiten_user_id=kaiten_user_id,
            title="Письмо о первом рабочем дне не создано",
            human_message=human_message,
            context=AlertContext(
                service="kaiten-webhook",
                operation="first_day_email_skipped",
                kaiten_card_id=str(card_id),
                candidate_name=candidate_name,
                extra=extra,
            ),
        )
