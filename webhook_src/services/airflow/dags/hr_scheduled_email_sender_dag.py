"""
DAG: scheduled_email_sender
Периодически (каждые 5 минут) опрашивает таблицу kaitenhr.scheduled_emails
и отправляет письма, у которых scheduled_at_utc <= NOW().

Архитектура:
  - Webhook-сервис рендерит письмо и сохраняет его в таблицу через EmailQueueService.
  - Этот DAG — единственная точка отправки: никакого time.sleep(), никаких API-триггеров.
  - Связь с БД через Airflow Connection `mservice_postgresql`.
  - SMTP-пароли хранятся в Airflow Variable `hr_yandex_smtp_accounts` (JSON: email → password).

Таблица состояний (status):
  pending     → письмо ожидает отправки
  processing  → захвачено текущим запуском DAG
  sent        → успешно отправлено
  failed      → исчерпаны все попытки (attempt_count >= max_attempts)
  cancelled   → отменено вручную

Безопасность от дублей:
  - max_active_runs=1 — не более одного запуска DAG одновременно
  - FOR UPDATE SKIP LOCKED — атомарный захват строк
"""

import base64
import json
import smtplib
from datetime import datetime, timezone
from email import encoders as email_encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from airflow import DAG
from airflow.exceptions import AirflowException, AirflowSkipException
from airflow.providers.standard.operators.python import PythonOperator


# ---------------------------------------------------------------------------
# Процессор очереди писем
# ---------------------------------------------------------------------------

class EmailQueueProcessor:
    """
    Обрабатывает очередь писем из kaitenhr.scheduled_emails.
    Все методы работы с БД используют psycopg2-соединение через PostgresHook.
    """

    CONN_ID = "mservice_postgresql"
    SCHEMA = "kaitenhr"
    TABLE = "scheduled_emails"
    BATCH_SIZE = 50
    STUCK_TIMEOUT_MINUTES = 30
    SMTP_SERVER = "smtp.yandex.ru"
    SMTP_PORT = 587

    # ------------------------------------------------------------------
    # Вспомогательные методы
    # ------------------------------------------------------------------

    def _get_conn(self):
        """Получить psycopg2-соединение через Airflow PostgresHook."""
        from airflow.providers.postgres.hooks.postgres import PostgresHook
        return PostgresHook(postgres_conn_id=self.CONN_ID).get_conn()

    def _get_smtp_accounts(self) -> dict:
        """Получить маппинг email → app_password из Airflow Variable."""
        try:
            from airflow.sdk import Variable  # Airflow 3+
        except Exception:
            from airflow.models import Variable  # Airflow 2.x fallback
        raw = Variable.get("hr_yandex_smtp_accounts")
        return json.loads(raw)

    def _ensure_schema_and_table(self, cursor) -> None:
        """Создать схему/таблицу очереди при первом запуске DAG."""
        cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {self.SCHEMA}")
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS {self.SCHEMA}.{self.TABLE} (
                id UUID PRIMARY KEY,
                external_id VARCHAR(255) UNIQUE,
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                scheduled_at_utc TIMESTAMPTZ NOT NULL,
                from_email VARCHAR(255) NOT NULL,
                to_emails JSONB NOT NULL,
                cc_emails JSONB,
                bcc_emails JSONB,
                subject VARCHAR(500) NOT NULL,
                body TEXT NOT NULL,
                is_html BOOLEAN DEFAULT TRUE,
                email_type VARCHAR(100),
                email_metadata JSONB,
                attachments JSONB,
                attempt_count INTEGER DEFAULT 0,
                max_attempts INTEGER DEFAULT 3,
                last_error TEXT,
                locked_at TIMESTAMPTZ,
                locked_by VARCHAR(100),
                sent_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        cursor.execute(f"""
            CREATE INDEX IF NOT EXISTS ix_scheduled_emails_status_scheduled
                ON {self.SCHEMA}.{self.TABLE} (status, scheduled_at_utc)
        """)

    def _build_message(self, row: dict) -> MIMEMultipart:
        """Собрать MIME-сообщение из данных строки очереди."""
        msg = MIMEMultipart()
        msg["From"] = row["from_email"]
        msg["To"] = ", ".join(row["to_emails"])
        msg["Subject"] = row["subject"]
        if row.get("cc_emails"):
            msg["Cc"] = ", ".join(row["cc_emails"])
        content_type = "html" if row["is_html"] else "plain"
        msg.attach(MIMEText(row["body"], content_type, "utf-8"))

        # Вложения хранятся как [{filename, content_b64, mime_type}]
        for att in (row.get("attachments") or []):
            try:
                main_type, sub_type = att["mime_type"].split("/", 1)
                part = MIMEBase(main_type, sub_type)
                part.set_payload(base64.b64decode(att["content_b64"]))
                email_encoders.encode_base64(part)
                part.add_header(
                    "Content-Disposition", "attachment", filename=att["filename"]
                )
                msg.attach(part)
            except Exception as exc:
                print(f"⚠️ Не удалось добавить вложение {att.get('filename')}: {exc}")

        return msg

    def _send_smtp(self, row: dict, smtp_accounts: dict) -> None:
        """Отправить письмо через Яндекс SMTP."""
        app_password = smtp_accounts.get(row["from_email"])
        if not app_password:
            raise ValueError(
                f"Пароль для {row['from_email']!r} не найден "
                f"в Airflow Variable 'hr_yandex_smtp_accounts'"
            )
        msg = self._build_message(row)
        # Отправитель скрытой копией самому себе — чтобы письмо осело во Входящих
        # (SMTP не сохраняет в Отправленных, в Bcc-заголовок не пишем — он остаётся скрытым)
        sender_bcc = [row["from_email"]]
        all_recipients = (
            row["to_emails"]
            + (row.get("cc_emails") or [])
            + (row.get("bcc_emails") or [])
            + sender_bcc
        )
        server = smtplib.SMTP(self.SMTP_SERVER, self.SMTP_PORT)
        try:
            server.starttls()
            server.login(row["from_email"], app_password)
            server.sendmail(row["from_email"], all_recipients, msg.as_string())
        finally:
            server.quit()

    # ------------------------------------------------------------------
    # SQL-операции с очередью
    # ------------------------------------------------------------------

    def _release_stuck_emails(self, cursor) -> int:
        """Вернуть в pending зависшие processing-письма (locked > STUCK_TIMEOUT_MINUTES)."""
        cursor.execute(f"""
            UPDATE {self.SCHEMA}.{self.TABLE}
               SET status     = 'pending',
                   locked_at  = NULL,
                   locked_by  = NULL,
                   updated_at = NOW()
             WHERE status     = 'processing'
               AND locked_at  < NOW() - INTERVAL '{self.STUCK_TIMEOUT_MINUTES} minutes'
        """)
        return cursor.rowcount

    def _acquire_pending_emails(self, cursor) -> list[dict]:
        """
        Атомарно захватить пакет pending-писем, которые уже пора отправлять.
        FOR UPDATE SKIP LOCKED исключает гонку при параллельных запусках.
        """
        cursor.execute(f"""
            WITH pending AS (
                SELECT id
                  FROM {self.SCHEMA}.{self.TABLE}
                 WHERE status        = 'pending'
                   AND scheduled_at_utc <= NOW()
                   AND attempt_count  < max_attempts
                 ORDER BY scheduled_at_utc
                 LIMIT {self.BATCH_SIZE}
                   FOR UPDATE SKIP LOCKED
            )
            UPDATE {self.SCHEMA}.{self.TABLE} e
               SET status        = 'processing',
                   locked_at     = NOW(),
                   locked_by     = 'airflow_dag',
                   attempt_count = attempt_count + 1,
                   updated_at    = NOW()
              FROM pending
             WHERE e.id = pending.id
         RETURNING e.id, e.from_email, e.to_emails, e.cc_emails,
                   e.bcc_emails, e.subject, e.body, e.is_html,
                   e.email_type, e.attempt_count, e.max_attempts, e.attachments
        """)
        columns = [desc[0] for desc in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def _mark_sent(self, cursor, email_id) -> None:
        cursor.execute(f"""
            UPDATE {self.SCHEMA}.{self.TABLE}
               SET status     = 'sent',
                   sent_at    = NOW(),
                   locked_at  = NULL,
                   locked_by  = NULL,
                   last_error = NULL,
                   updated_at = NOW()
             WHERE id = %s
        """, (email_id,))

    def _mark_failed_or_retry(self, cursor, email_id, error: str, attempt_count: int, max_attempts: int) -> None:
        """При исчерпании попыток → failed, иначе → pending для повтора."""
        new_status = "failed" if attempt_count >= max_attempts else "pending"
        cursor.execute(f"""
            UPDATE {self.SCHEMA}.{self.TABLE}
               SET status     = %s,
                   last_error = %s,
                   locked_at  = NULL,
                   locked_by  = NULL,
                   updated_at = NOW()
             WHERE id = %s
        """, (new_status, str(error)[:1000], email_id))

    # ------------------------------------------------------------------
    # Основной цикл обработки
    # ------------------------------------------------------------------

    def process_batch(self) -> dict:
        """
        Обработать один пакет писем из очереди.

        Returns:
            dict с ключами: released, sent, failed, retried
        """
        stats = {"released": 0, "sent": 0, "failed": 0, "retried": 0}
        smtp_accounts = self._get_smtp_accounts()

        conn = self._get_conn()
        try:
            conn.autocommit = False

            with conn.cursor() as cur:
                # 0. Гарантируем наличие схемы/таблицы очереди
                self._ensure_schema_and_table(cur)

                # 1. Освобождаем зависшие письма
                stats["released"] = self._release_stuck_emails(cur)
                if stats["released"]:
                    print(f"♻️  Освобождено зависших писем: {stats['released']}")

                # 2. Атомарно захватываем пакет
                emails = self._acquire_pending_emails(cur)
                conn.commit()

            if not emails:
                print("📭 Нет писем для отправки")
                return stats

            print(f"📬 Взято в обработку: {len(emails)} писем")

            # 3. Отправляем каждое письмо
            for email_data in emails:
                email_id = email_data["id"]
                recipients = email_data["to_emails"]
                label = f"[{email_data['email_type']}] → {', '.join(recipients[:2])}"

                try:
                    self._send_smtp(email_data, smtp_accounts)
                    with conn.cursor() as cur:
                        self._mark_sent(cur, email_id)
                    conn.commit()
                    stats["sent"] += 1
                    print(f"✅ Отправлено: {label}")

                except Exception as exc:
                    attempt = email_data["attempt_count"]
                    max_att = email_data["max_attempts"]
                    with conn.cursor() as cur:
                        self._mark_failed_or_retry(cur, email_id, exc, attempt, max_att)
                    conn.commit()
                    if attempt >= max_att:
                        stats["failed"] += 1
                        print(f"❌ Ошибка (попытки исчерпаны {attempt}/{max_att}): {label} — {exc}")
                    else:
                        stats["retried"] += 1
                        print(f"⚠️  Ошибка (попытка {attempt}/{max_att}, повтор): {label} — {exc}")

        finally:
            conn.close()

        return stats


# ---------------------------------------------------------------------------
# Задача Airflow
# ---------------------------------------------------------------------------

def process_email_queue(**context) -> None:
    """Задача Airflow: обработать очередь писем."""
    processor = EmailQueueProcessor()
    stats = processor.process_batch()

    context["task_instance"].xcom_push(key="stats", value=stats)
    print(
        f"📊 Итого: released={stats['released']}, "
        f"sent={stats['sent']}, "
        f"failed={stats['failed']}, "
        f"retried={stats['retried']}"
    )

    # Нечего было отправлять в этом запуске -> серый статус (skipped).
    if stats["sent"] == 0 and stats["failed"] == 0 and stats["retried"] == 0:
        raise AirflowSkipException("Нет писем для отправки в текущем запуске")

    # Если в батче есть неотправленные письма, задача должна быть не "зелёной":
    # success = все письма отправлены в этом запуске.
    if stats["failed"] > 0 or stats["retried"] > 0:
        raise AirflowException(
            "Есть неотправленные письма в текущем запуске: "
            f"failed={stats['failed']}, retried={stats['retried']}"
        )


# ---------------------------------------------------------------------------
# Определение DAG
# ---------------------------------------------------------------------------

with DAG(
    dag_id="scheduled_email_sender",
    default_args={
        "owner": "kaiten_webhook",
        "depends_on_past": False,
        "email_on_failure": False,
        "email_on_retry": False,
        "retries": 0,
    },
    description=(
        "Периодическая отправка писем из очереди kaitenhr.scheduled_emails. "
        "Запускается каждые 5 минут."
    ),
    schedule="*/5 * * * *",
    start_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    tags=["email", "yandex", "scheduled", "hr"],
) as dag:

    process_task = PythonOperator(
        task_id="process_email_queue",
        python_callable=process_email_queue,
        doc_md="""
        ## Обработка очереди писем

        Каждые 5 минут:
        1. Освобождает зависшие `processing`-письма (> 30 мин).
        2. Атомарно захватывает до 50 `pending`-писем с `scheduled_at_utc <= NOW()`.
        3. Отправляет каждое через Яндекс SMTP.
        4. Обновляет статус: `sent` / `pending` (повтор) / `failed` (исчерпаны попытки).

        ### Источник данных
        Таблица `kaitenhr.scheduled_emails` в подключении `mservice_postgresql`.

        ### Пароли SMTP
        Airflow Variable `hr_yandex_smtp_accounts` (JSON: `{"email": "app_password"}`).

        ### XCom
        `stats` — словарь с количеством released / sent / failed / retried.
        """,
    )
