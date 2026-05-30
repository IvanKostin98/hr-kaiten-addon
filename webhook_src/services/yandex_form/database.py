"""
Модуль для работы с базой данных - сохранение данных форм Yandex
"""

import json
import os
from loguru import logger

from bd.connection import ConnectionPG_sync


SCHEMA = "kaitenhr"
TABLE_NAME = "yandex_form_answers"


def ensure_table_exists():
    """Создание таблицы yandex_form_answers в схеме kaitenhr, если её нет"""
    try:
        with ConnectionPG_sync(
            host=os.getenv('DB_HOST'),
            port=os.getenv('DB_PORT'),
            database=os.getenv('DB_NAME'),
            user=os.getenv('DB_USER'),
            password=os.getenv('DB_PASSWORD'),
        ) as conn:
            with conn.cursor() as cur:
                # Создаём схему если её нет
                cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
                
                # Создаём таблицу если её нет
                cur.execute(f"""
                    CREATE TABLE IF NOT EXISTS {SCHEMA}.{TABLE_NAME} (
                        id SERIAL PRIMARY KEY,
                        kafka_id INTEGER,
                        date_of_response VARCHAR(50),
                        username VARCHAR(255),
                        useremail VARCHAR(255),
                        team TEXT,
                        departament VARCHAR(255),
                        name_of_form TEXT NOT NULL,
                        body TEXT,
                        body_json JSONB,
                        path_of_form TEXT,
                        path_of_response TEXT,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                """)
            conn.commit()
            logger.info(f"✅ Таблица {SCHEMA}.{TABLE_NAME} проверена/создана")
    except Exception as e:
        logger.error(f"❌ Ошибка создания таблицы {SCHEMA}.{TABLE_NAME}: {e}")
        logger.exception(e)
        raise


def save_form_data(data: dict, body_str: str, body_json_str: str = None):
    """
    Сохранение данных формы в БД
    
    Args:
        data: Данные из Kafka сообщения
        body_str: Исходный текст body
        body_json_str: Сгенерированный JSON из body (опционально)
    """
    try:
        params = data.get('params', {})
        
        with ConnectionPG_sync(
            host=os.getenv('DB_HOST'),
            port=os.getenv('DB_PORT'),
            database=os.getenv('DB_NAME'),
            user=os.getenv('DB_USER'),
            password=os.getenv('DB_PASSWORD'),
        ) as conn:
            with conn.cursor() as cur:
                # Сохраняем body (текст) и body_json (JSON или NULL при ошибке)
                if body_json_str:
                    # Если JSON успешно сгенерирован - сохраняем как JSONB
                    cur.execute(
                        f"""
                        INSERT INTO {SCHEMA}.{TABLE_NAME} 
                        (kafka_id, date_of_response, username, useremail, team, departament, name_of_form, body, body_json, path_of_form, path_of_response)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                        """,
                        (
                            data.get('id'),  # kafka_id
                            params.get('date_of_response'),  # date_of_response
                            params.get('username'),  # username (ФИО того, кто заполняет)
                            params.get('useremail'),  # useremail (email того, кто проходит опрос)
                            params.get('team'),  # team
                            params.get('departament'),  # departament
                            params.get('name_of_form'),  # name_of_form
                            body_str,  # body (TEXT) - сохраняем исходный текст как есть
                            body_json_str,  # body_json (JSONB) - сгенерированный JSON из текста
                            params.get('path_of_form'),  # path_of_form
                            params.get('path_of_response'),  # path_of_response
                        )
                    )
                else:
                    # Если ошибка парсинга - сохраняем body как текст, body_json = NULL
                    cur.execute(
                        f"""
                        INSERT INTO {SCHEMA}.{TABLE_NAME} 
                        (kafka_id, date_of_response, username, useremail, team, departament, name_of_form, body, body_json, path_of_form, path_of_response)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NULL, %s, %s)
                        """,
                        (
                            data.get('id'),  # kafka_id
                            params.get('date_of_response'),  # date_of_response
                            params.get('username'),  # username (ФИО того, кто заполняет)
                            params.get('useremail'),  # useremail (email того, кто проходит опрос)
                            params.get('team'),  # team
                            params.get('departament'),  # departament
                            params.get('name_of_form'),  # name_of_form
                            body_str,  # body (TEXT) - сохраняем исходный текст как есть
                            params.get('path_of_form'),  # path_of_form
                            params.get('path_of_response'),  # path_of_response
                        )
                    )
            conn.commit()
            logger.info(f"✅ Данные сохранены в БД (kafka_id: {data.get('id')})")
    except Exception as e:
        logger.error(f"❌ Ошибка сохранения в БД: {e}")
        logger.exception(e)
        raise
