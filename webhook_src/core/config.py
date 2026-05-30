import os
import json
from dotenv import load_dotenv
from loguru import logger

load_dotenv()


def _parse_email_list(env_key: str, default: str = "") -> list:
    """Parse comma-separated email list from environment."""
    raw = os.getenv(env_key, default)
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


class Settings:
    def __init__(self):
        # Сервер
        self.host = os.getenv("HOST", "127.0.0.1")
        self.port = int(os.getenv("PORT", "8000"))
        self.debug = os.getenv("DEBUG", "true").lower() == "true"

        # Kaiten API
        self.kaiten_base_url = os.getenv(
            "KAITEN_BASE_URL", "https://company.kaiten.ru/api/latest"
        )
        self.kaiten_api_key = os.getenv("KAITEN_API_KEY")
        self.kaiten_domain = os.getenv("KAITEN_DOMAIN", "company.kaiten.ru")

        # Пространства
        self.source_space_id = os.getenv("SOURCE_SPACE_ID")

        # Доски
        self.trigger_board_preboarding_id = os.getenv("TRIGGER_BOARD_PREBOARDING_ID")
        self.trigger_board_onboarding_id = os.getenv("TRIGGER_BOARD_ONBOARDING_ID")

        # Колонки
        self.preboarding_column_offerprepared_id = os.getenv("PREBOARDING_COLUMN_OFFERPREPARED_ID")
        self.preboarding_column_offerunderapproval_id = os.getenv("PREBOARDING_COLUMN_OFFERUNDERAPPROVAL_ID")
        self.preboarding_column_offersent_id = os.getenv("PREBOARDING_COLUMN_OFFERSENT_ID")
        self.preboarding_column_offeraccepted_id = os.getenv("PREBOARDING_COLUMN_OFFERACCEPTED_ID")
        self.preboarding_column_offernotaccepted_id = os.getenv("PREBOARDING_COLUMN_OFFERNOTACCEPTED_ID")

        self.onboarding_column_preboarding_id = os.getenv("ONBOARDING_COLUMN_PREBOARDING_ID")
        self.onboarding_column_firstday_id = os.getenv("ONBOARDING_COLUMN_FIRSTDAY_ID")
        self.onboarding_column_firstweek_id = os.getenv("ONBOARDING_COLUMN_FIRSTWEEK_ID")
        self.onboarding_column_firstmonth_id = os.getenv("ONBOARDING_COLUMN_FIRSTMONTH_ID")
        self.onboarding_column_secondmonth_id = os.getenv("ONBOARDING_COLUMN_SECONDMONTH_ID")
        self.onboarding_column_passed_id = os.getenv("ONBOARDING_COLUMN_PASSED_ID")
        self.onboarding_column_notpassed_id = os.getenv("ONBOARDING_COLUMN_NOTPASSED_ID")

        logger.info("📋 Настройки колонок прибординга:")
        logger.info(f"   • Оффер подготовлен: {self.preboarding_column_offerprepared_id}")
        logger.info(f"   • Оффер на согласовании: {self.preboarding_column_offerunderapproval_id}")
        logger.info(f"   • Оффер отправлен: {self.preboarding_column_offersent_id}")
        logger.info(f"   • Кандидат принял оффер: {self.preboarding_column_offeraccepted_id}")
        logger.info(f"   • Кандидат НЕ принял оффер: {self.preboarding_column_offernotaccepted_id}")

        logger.info("📋 Настройки колонок онбординга:")
        logger.info(f"   • Pre-boarding: {self.onboarding_column_preboarding_id}")
        logger.info(f"   • Первый день: {self.onboarding_column_firstday_id}")
        logger.info(f"   • Первая неделя: {self.onboarding_column_firstweek_id}")
        logger.info(f"   • Первый месяц: {self.onboarding_column_firstmonth_id}")
        logger.info(f"   • Второй месяц: {self.onboarding_column_secondmonth_id}")
        logger.info(f"   • Прошел ИС: {self.onboarding_column_passed_id}")
        logger.info(f"   • Не прошел ИС: {self.onboarding_column_notpassed_id}")

        # Airflow для отложенной отправки писем
        self.airflow_api_url = os.getenv("AIRFLOW_API_URL", "http://localhost:8080/api/v2")
        self.airflow_username = os.getenv("AIRFLOW_USERNAME")
        self.airflow_token = os.getenv("AIRFLOW_TOKEN")
        self.airflow_password = os.getenv("AIRFLOW_PASSWORD")

        # Маппинг пользователей с часовыми поясами в формате UTC
        self.user_mapping = self._load_user_mapping()

        # Алерты
        self.alert_sender_user_id = os.getenv("ALERT_SENDER_USER_ID", "MONITOR")
        self.alert_fallback_email = os.getenv(
            "ALERT_FALLBACK_EMAIL", "hr-alerts@example.com"
        )

        # Получатели писем онбординга (настраиваются через .env)
        self.plant_b_kdp_cc_emails = _parse_email_list(
            "PLANT_B_KDP_CC_EMAILS",
            "hr-kdp@example.com,hr-team@example.com",
        )
        self.medical_referral_recipient = _parse_email_list(
            "MEDICAL_REFERRAL_RECIPIENT", "medical-referral@example.com"
        )
        self.medical_clinic_recipient = _parse_email_list(
            "MEDICAL_CLINIC_RECIPIENT", "medical-clinic@example.com"
        )
        self.pass_request_omsk_emails = _parse_email_list(
            "PASS_REQUEST_OMSK_EMAILS", "reception@example.com"
        )
        self.pass_request_moscow_emails = _parse_email_list(
            "PASS_REQUEST_MOSCOW_EMAILS", "reception-moscow@example.com"
        )
        self.workplace_omsk_emails = _parse_email_list(
            "WORKPLACE_OMSK_EMAILS", "workplace@example.com"
        )
        self.workplace_moscow_emails = _parse_email_list(
            "WORKPLACE_MOSCOW_EMAILS", "workplace-moscow@example.com"
        )

        # Kafka Consumer
        self.kafka_bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS")
        self.kafka_username = os.getenv("KAFKA_USERNAME")
        self.kafka_password = os.getenv("KAFKA_PASSWORD")
        self.kafka_topic = os.getenv("KAFKA_TOPIC", "kaiten_default")
        self.kafka_group_id = os.getenv("KAFKA_GROUP_ID", "kaiten_webhook_processor")

        # Yandex Form Kafka Consumer
        self.yandex_form_kafka_topic = os.getenv(
            "YANDEX_FORM_KAFKA_TOPIC", "yandex_hr_forms"
        )
        self.yandex_form_kafka_group_id = os.getenv(
            "YANDEX_FORM_KAFKA_GROUP_ID", "yandex_form_processor"
        )

        # ITSM URLs
        self.itsm_prod_url = os.getenv("ITSM_PROD_URL", "https://itsm.example.com/sd/services/rest/exec-post")
        self.itsm_test_url = os.getenv("ITSM_TEST_URL", "https://itsm-test.example.com/sd/services/rest/exec-post")
        self.itsm_portal_base_url = os.getenv(
            "ITSM_PORTAL_BASE_URL", "https://itsm.example.com/sd/operator"
        )

        self.is_production = os.getenv("ENVIRONMENT", "development").lower() == "production"
        self.itsm_base_url = self.itsm_prod_url if self.is_production else self.itsm_test_url

        self.itsm_prod_token = os.getenv("ITSM_PROD_TOKEN")
        self.itsm_test_token = os.getenv("ITSM_TEST_TOKEN")
        self.itsm_token = self.itsm_prod_token if self.is_production else self.itsm_test_token

        logger.info(f"🚀 ITSM режим: {'PRODUCTION' if self.is_production else 'TEST'}")
        logger.info(f"🔗 ITSM URL: {self.itsm_base_url}")

        self.itsm_agreement = os.getenv("ITSM_AGREEMENT", "agreement$10000001")
        self.itsm_way_addressing = os.getenv("ITSM_WAY_ADDRESSING", "wayAdressing$10000002")
        self.itsm_service_prava = os.getenv("ITSM_SERVICE_PRAVA", "slmService$10000003")
        self.itsm_service_equipment = os.getenv(
            "ITSM_SERVICE_EQUIPMENT", "slmService$10000004"
        )
        self.itsm_advisory_employee = os.getenv(
            "ITSM_ADVISORY_EMPLOYEE", "employee$10000001"
        )
        self.itsm_client_employee = os.getenv(
            "ITSM_CLIENT_EMPLOYEE", "employee$10000002"
        )
        self.itsm_default_location_omsk = os.getenv(
            "ITSM_DEFAULT_LOCATION_OMSK", "Mestopolojenie$10000001"
        )
        self.itsm_default_location_msk = os.getenv(
            "ITSM_DEFAULT_LOCATION_MSK", "Mestopolojenie$10000002"
        )
        self.itsm_hr_email = os.getenv("ITSM_HR_EMAIL", "hr-api@example.com")
        self.itsm_client_name = os.getenv("ITSM_CLIENT_NAME", "HR Automation System")

        self.itsm_ticket_type_prava = os.getenv("ITSM_TICKET_TYPE_PRAVA", "Prava")
        self.itsm_ticket_type_equipment = os.getenv("ITSM_TICKET_TYPE_EQUIPMENT", "request")
        self.itsm_ticket_type_change = self.itsm_ticket_type_equipment

        self.card_automove_refresh_time = 60
        self.api_for_addon_check_interval_time = 30
        self.log_to_bd_refresh_time = 180

        self.fio_name_for_kaiten = ["ФИО новичка", "ФИО кандидата", "Введите ваше ФИО"]

    def _load_user_mapping(self):
        """Загружаем USER_MAPPING из раздельных переменных"""
        user_mapping = {}

        for key, value in os.environ.items():
            if key.startswith("USER_") and key.endswith("_EMAIL"):
                user_id = key.replace("USER_", "").replace("_EMAIL", "")

                user_mapping[user_id] = {
                    "yandex_email": value,
                    "app_email_password": os.getenv(f"USER_{user_id}_APP_EMAIL_PASSWORD", ""),
                    "app_calendar_password": os.getenv(f"USER_{user_id}_APP_CALENDAR_PASSWORD", ""),
                    "timezone": os.getenv(f"USER_{user_id}_TIMEZONE", "+3"),
                }

                itsm_uuid = os.getenv(f"USER_{user_id}_ITSM", "").strip()
                if itsm_uuid:
                    if itsm_uuid.startswith("employee$"):
                        user_mapping[user_id]["itsm_uuid"] = itsm_uuid
                        user_mapping[user_id]["itsm_title"] = os.getenv(
                            f"USER_{user_id}_ITSM_TITLE", ""
                        ).strip()
                    else:
                        logger.warning(
                            f"⚠️ Пропускаем USER_{user_id}_ITSM: ожидается UUID вида employee$..., получено: {itsm_uuid!r}"
                        )

        safe_log = {}
        for user_id, user_data in user_mapping.items():
            safe_log[user_id] = {
                "yandex_email": user_data.get("yandex_email"),
                "timezone": user_data.get("timezone"),
                "itsm_uuid": user_data.get("itsm_uuid", ""),
            }

        pretty_json = json.dumps(safe_log, indent=2, ensure_ascii=False)
        logger.info(f"✅ USER_MAPPING загружен:\n{pretty_json}")
        return user_mapping


settings = Settings()
