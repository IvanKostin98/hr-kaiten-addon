"""
Database initialization script
"""
import os
import sys
from dotenv import load_dotenv

# Загрузка переменных окружения из src/.env
load_dotenv(os.path.join(os.path.dirname(__file__), 'src', '.env'))

# Добавляем src в path для импортов
sys.path.append(os.path.join(os.path.dirname(__file__), 'src'))

import json
from pathlib import Path
from datetime import datetime

from models.database import (
    init_db, get_database_url, get_session, MotivationCoeffs,
    Questionnaire, QuestionnaireStep, QuestionnaireQuestion, 
    QuestionnaireListValues, SpaceSettings, BoardSettings
)
from sqlalchemy import text

def recreate_all_tables(is_recreate=True):
    """Полная пересоздание всех таблиц и view в схеме kaitenhr"""
    if is_recreate:
        print("🔄 РЕЖИМ ПЕРЕСОЗДАНИЯ: Удаляем все существующие таблицы и view...")
        
        from models.database import create_engine_instance, Base
        import sqlalchemy as sa
        
        engine = create_engine_instance()
        
        with engine.connect() as conn:
            # Начинаем транзакцию
            trans = conn.begin()
            
            try:
                # Сначала удаляем все VIEW
                result = conn.execute(sa.text("""
                    SELECT table_name 
                    FROM information_schema.views 
                    WHERE table_schema = 'kaitenhr'
                """))
                
                views = [row[0] for row in result]
                print(f"📋 Найдено VIEW для удаления: {views}")
                
                for view in views:
                    print(f"🗑️ Удаляем VIEW {view}...")
                    conn.execute(sa.text(f"DROP VIEW IF EXISTS kaitenhr.{view} CASCADE"))
                
                # Теперь получаем список всех таблиц в схеме kaitenhr
                result = conn.execute(sa.text("""
                    SELECT table_name 
                    FROM information_schema.tables 
                    WHERE table_schema = 'kaitenhr'
                """))
                
                tables = [row[0] for row in result]
                print(f"📋 Найдено таблиц для удаления: {tables}")
                
                # Удаляем таблицы в правильном порядке (с учетом зависимостей)
                for table in tables:
                    print(f"🗑️ Удаляем таблицу {table}...")
                    conn.execute(sa.text(f"DROP TABLE IF EXISTS kaitenhr.{table} CASCADE"))
                
                trans.commit()
                print("✅ Все таблицы и view удалены!")
                
            except Exception as e:
                trans.rollback()
                print(f"❌ Ошибка при удалении таблиц: {e}")
                raise
        
        print("🔨 Создаем таблицы на основе моделей...")
        # Создаем схему если её нет
        with engine.connect() as connection:
            connection.execute(sa.text("CREATE SCHEMA IF NOT EXISTS kaitenhr"))
            connection.commit()
        
        # Создаем все таблицы на основе моделей
        Base.metadata.create_all(bind=engine)
        print("✅ Схема базы данных пересоздана!")

def create_optimized_view():
    """Создает view для оптимизированной загрузки справочников"""
    session = get_session()
    try:
        # ❌ УДАЛЕНО: questionnaires_view не используется в коде
        # Вместо этого view делаются прямые JOINы в запросах (см. answer_service.py:304)
        # Оставлены только используемые views: question_list_values и latest_answers
        
        # ПРИМЕЧАНИЕ: Если в будущем понадобится оптимизировать запросы через view,
        # можно раскомментировать код ниже:
        # view_sql = """
        # CREATE OR REPLACE VIEW kaitenhr.questionnaires_view AS
        # SELECT 
        #     bs.board_id,
        #     bs.questionnaire_id,
        #     qq.created_at,
        #     qq.question_num,
        #     qq.id as question_id,
        #     qq.step_id,
        #     qq.text,
        #     qq.type,
        #     qq.source,
        #     qq.source_type,
        #     qq.sql_query,
        #     qq.required,
        #     qq.validation,
        #     qq.depended_at_question_num
        # FROM kaitenhr.board_settings bs
        # JOIN kaitenhr.questionnaires q
        #     ON bs.questionnaire_id = q.id 
        #     AND q.is_active = true
        # JOIN kaitenhr.questionnaire_questions qq
        #     ON q.id = qq.questionnaire_id
        # WHERE bs.is_active = true;
        # """
        # session.execute(text(view_sql))
        # session.commit()
        # print("📊 View kaitenhr.questionnaires_view создана успешно")
        
        # Создаем view для статических значений вопросов (обновлено для board_settings)
        static_values_view_sql = """
        CREATE OR REPLACE VIEW kaitenhr.question_list_values AS
        SELECT bs.board_id,
               qq.question_num,
               qle.value as value,
               qle.guid,
               qle.sort_order
        FROM kaitenhr.board_settings bs
        JOIN kaitenhr.questionnaires q
            ON bs.questionnaire_id = q.id
            AND q.is_active = true
        JOIN kaitenhr.questionnaire_questions qq
            ON q.id = qq.questionnaire_id
        JOIN kaitenhr.questionnaire_list_values qle
            ON qq.id = qle.question_id
            AND qle.is_active = true
        WHERE bs.is_active = true;
        """
        
        session.execute(text(static_values_view_sql))
        session.commit()
        print("📊 View kaitenhr.question_list_values создана успешно")
        
        # 🚀 ОПТИМИЗАЦИЯ: View для получения последних ответов для каждой комбинации (карточка + опросник)
        latest_answers_view_sql = """
        CREATE OR REPLACE VIEW kaitenhr.latest_answers AS
        SELECT 
            ja.kaiten_card_id,
            ja.questionnaire_id,
            qs.step_num,
            qs.title AS step_title,
            a.id AS answer_id,
            a.question_num,
            qq.text AS question_text,
            a.answer_value,
            a.answer_guid,
            ja.journal_id
        FROM (
            -- Последний журнал для каждой комбинации (карточка + опросник)
            SELECT DISTINCT ON (kaiten_card_id, questionnaire_id)
                id AS journal_id,
                kaiten_card_id,
                questionnaire_id,
                created_at
            FROM kaitenhr.journal_answers
            ORDER BY kaiten_card_id, questionnaire_id, created_at DESC, id DESC
        ) ja
        JOIN kaitenhr.answers a
            ON ja.journal_id = a.journal_id
        JOIN kaitenhr.questionnaire_questions qq
            ON a.question_num = qq.question_num 
            AND ja.questionnaire_id = qq.questionnaire_id
        JOIN kaitenhr.questionnaire_steps qs
            ON qq.step_id = qs.id;
        
        COMMENT ON VIEW kaitenhr.latest_answers IS 'Ответы на вопросы анкет из последней записи журнала для каждой комбинации (карточка + опросник) с информацией о шагах.';
        """
        
        session.execute(text(latest_answers_view_sql))
        session.commit()
        print("📊 View kaitenhr.latest_answers создана успешно")
        
        # УДАЛЕНО: Вызов create_answers_save_procedure - больше не нужна после 3-query оптимизации
        
    except Exception as e:
        print(f"❌ Ошибка создания view: {e}")
        session.rollback()
    finally:
        session.close()


# УДАЛЕНО: create_answers_save_procedure() - больше не нужна после оптимизации 3-query approach
# Функция создавала stored procedure для bulk обработки answers_raw таблицы

def main():
    """Initialize database with all tables"""
    print("🔧 Initializing HR Addon database...")
    print(f"📍 Database URL: {get_database_url()}")
    
    try:
        init_db()
        print("✅ Database initialized successfully!")
        print("📋 Tables created:")
        print("  - questionnaires")
        print("  - questionnaire_steps") 
        print("  - questionnaire_questions (с новым полем questionnaire_id)")
        print("  - questionnaire_list_values")
        print("  - users")
        print("  - journal_answers")
        print("  - answers")
        print("  - board_settings")
        print("  - motivation_coeffs")
        print("  ❌ Удалены: reference_sources, reference_data (лишние)")
        
        # Создаем view для оптимизированных запросов
        create_optimized_view()
        print("  ✅ Создана view: kaitenhr.questionnaires_view")
        print("  ✅ Создана view: kaitenhr.question_list_values")
        print("  ✅ Создана view: kaitenhr.latest_answers")
        # After schema/table creation, try to import motivation coeffs JSON
        try:
            json_path = Path(__file__).parent / 'core' / 'questionnaire' / 'kaitenhr.motivation_coeffs.json'
            if json_path.exists():
                session = get_session()
                try:
                    existing = session.query(MotivationCoeffs).count()
                except Exception:
                    # Table might not exist or other DB error
                    existing = -1

                if existing == 0:
                    with json_path.open('r', encoding='utf-8') as f:
                        data = json.load(f)
                    inserted = 0
                    for item in data:
                        city = item.get('city')
                        rk = item.get('rk', 0)
                        s_val = item.get('s', 0)
                        # Берем максимальный коэффициент
                        max_coeff = max(rk, s_val) if (rk is not None and s_val is not None) else (rk or s_val or 0)
                        mc = MotivationCoeffs(
                            city=city, 
                            district_coeff=str(rk) if rk is not None else "0", 
                            north_coeff=str(s_val) if s_val is not None else "0"
                        )
                        session.add(mc)
                        inserted += 1
                    session.commit()
                    print(f"Inserted {inserted} motivation coeffs into kaitenhr.motivation_coeffs")
                elif existing > 0:
                    print(f"kaitenhr.motivation_coeffs already has {existing} rows; skipping import.")
                else:
                    print("Could not determine existing rows in kaitenhr.motivation_coeffs; skipping import.")
            else:
                print(f"Motivation coeffs JSON not found at: {json_path}; skipping import.")
        except Exception as e:
            print(f"❌ Error importing motivation coeffs: {e}")

        # Загружаем анкету из questionnaire_dynamic.json
        try:
            from services.questionnaire_service import upload_questionnaire
            questionnaire_path = Path(__file__).parent / 'core' / 'questionnaire' / 'questionnaire_dynamic.json'
            
            if questionnaire_path.exists():
                print("📋 Загрузка анкеты из questionnaire_dynamic.json...")
                result = upload_questionnaire(str(questionnaire_path))
                
                if result.get("success"):
                    print(f"✅ Анкета успешно загружена! ID: {result.get('questionnaire_id')}, версия: {result.get('version')}")
                    
                    # Создаем настройки доски по умолчанию (board_id=1) 
                    session = get_session()
                    try:
                        existing_board = session.query(BoardSettings).filter_by(board_id=1, is_active=True).first()
                        if not existing_board:
                            board_setting = BoardSettings(
                                board_id=1,
                                questionnaire_id=result.get('questionnaire_id'),
                                is_active=True
                            )
                            session.add(board_setting)
                            session.commit()
                            print("✅ Создана настройка доски для board_id=1")
                        else:
                            print(f"ℹ️  Настройка доски board_id=1 уже существует")
                    except Exception as e:
                        print(f"❌ Ошибка создания настройки доски: {e}")
                        session.rollback()
                    finally:
                        session.close()
                else:
                    print(f"❌ Ошибка загрузки анкеты: {result.get('error')}")
            else:
                print(f"❌ Файл анкеты не найден: {questionnaire_path}")
                
        except Exception as e:
            print(f"❌ Ошибка при загрузке анкеты: {e}")

    except Exception as e:
        print(f"❌ Error initializing database: {e}")
        sys.exit(1)

def main_init():
    """Основная функция для инициализации базы данных"""
    import sys
    
    is_recreate = True  # По умолчанию пересоздаем
    
    # Проверяем аргументы командной строки
    if len(sys.argv) > 1:
        if sys.argv[1] == '--no-recreate':
            is_recreate = False
        elif sys.argv[1] == '--recreate':
            is_recreate = True
    
    if is_recreate:
        print("🔄 РЕЖИМ ПЕРЕСОЗДАНИЯ БАЗЫ ДАННЫХ")
        print("⚠️  Это удалит ВСЕ данные в схеме kaitenhr!")
        response = input("Продолжить? (yes/no): ")
        if response.lower() != 'yes':
            print("❌ Операция отменена.")
            return
        
        # Полная пересоздание таблиц
        recreate_all_tables(is_recreate=True)
    
    # Вызываем первую функцию main() которая делает инициализацию
    main()

if __name__ == "__main__":
    main_init()
