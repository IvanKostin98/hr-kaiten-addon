"""
Database models for HR addon
"""
import uuid
import os
from datetime import datetime, timezone
from dotenv import load_dotenv
from sqlalchemy import create_engine, Column, Integer, String, Text, Boolean, DateTime, ForeignKey, JSON, text, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship, sessionmaker

# Загрузка переменных окружения
load_dotenv()

Base = declarative_base()

class Questionnaire(Base):
    """Метаданные анкеты"""
    __tablename__ = 'questionnaires'
    __table_args__ = (
        # Уникальность имени только для активных анкет
        Index('ix_questionnaires_name_active', 'name', unique=True, postgresql_where=text('is_active = true')),
        # Уникальность version_num в рамках одной группы версий
        Index('ix_questionnaires_version_unique', 'first_version_id', 'version_num', unique=True),
        {'schema': 'kaitenhr'}
    )
    
    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)  # Убираем unique=True
    description = Column(Text)
    version_num = Column(Integer, nullable=False, default=1)  # Номер версии
    first_version_id = Column(Integer, ForeignKey('kaitenhr.questionnaires.id'), nullable=True)  # ID первой версии
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    is_active = Column(Boolean, default=True)
    
    # Связи
    steps = relationship("QuestionnaireStep", back_populates="questionnaire", cascade="all, delete-orphan")
    questions = relationship("QuestionnaireQuestion", back_populates="questionnaire")  # НОВАЯ СВЯЗЬ!
    # Связь с первой версией
    first_version = relationship("Questionnaire", remote_side=[id], backref="versions")

class QuestionnaireStep(Base):
    """Шаги анкеты"""
    __tablename__ = 'questionnaire_steps'
    __table_args__ = {'schema': 'kaitenhr'}
    
    id = Column(Integer, primary_key=True)
    questionnaire_id = Column(Integer, ForeignKey('kaitenhr.questionnaires.id'), nullable=False)
    step_num = Column(Integer, nullable=False)
    title = Column(String(255))
    description = Column(Text)
    # Настройки пропуска шага  
    skip_filter_question_num = Column(Integer, nullable=True, comment="Номер вопроса от которого зависит пропуск шага")
    skip_filter_question_values = Column(JSON, nullable=True, comment="Массив значений вопроса при которых шаг пропускается")
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Связи
    questionnaire = relationship("Questionnaire", back_populates="steps")
    questions = relationship("QuestionnaireQuestion", back_populates="step", cascade="all, delete-orphan")

class QuestionnaireQuestion(Base):
    """Вопросы анкеты"""
    __tablename__ = 'questionnaire_questions'
    __table_args__ = (
        # Уникальность question_num в рамках одной анкеты
        Index('ix_questionnaire_questions_unique', 'questionnaire_id', 'question_num', unique=True),
        {'schema': 'kaitenhr'}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)  # Суррогатный автогенерируемый ключ
    questionnaire_id = Column(Integer, ForeignKey('kaitenhr.questionnaires.id'), nullable=False)
    question_num = Column(Integer, nullable=False)  # Номер вопроса из JSON (был id)
    step_id = Column(Integer, ForeignKey('kaitenhr.questionnaire_steps.id'), nullable=False)
    text = Column(Text, nullable=False)
    type = Column(String(50), nullable=False)  # string, numeric, date, boolean, select
    source = Column(String(255))  # Код справочника
    source_type = Column(String(20), nullable=True, default='SQL')  # SQL или STATIC
    sql_query = Column(Text, nullable=True)  # SQL запрос для SQL источников
    required = Column(Boolean, default=False)
    validation = Column(String(255))  # Regex для валидации
    depended_at_question_num = Column(Integer, nullable=True)  # зависимость от question_num другого вопроса
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Связи
    questionnaire = relationship("Questionnaire", back_populates="questions")
    step = relationship("QuestionnaireStep", back_populates="questions")
    list_values = relationship("QuestionnaireListValues", back_populates="question", cascade="all, delete-orphan")
    # answers связь убрана - теперь используем question_num для поиска
    
    def get_dependent_question(self):
        """Получить вопрос, от которого зависит этот вопрос"""
        if not self.depended_at_question_num:
            return None
        return self.questionnaire.questions.filter_by(question_num=self.depended_at_question_num).first()
    
    def __getattr__(self, name):
        """Отлавливаем обращения к старым полям для отладки"""
        if name == 'depends_on':
            import traceback
            print(f"❌ ОБРАЩЕНИЕ К СТАРОМУ ПОЛЮ depends_on!")
            print("Traceback:")
            traceback.print_stack()
            raise AttributeError(f"'QuestionnaireQuestion' object has no attribute '{name}'. Use 'depended_at_question_num' instead.")
        raise AttributeError(f"'QuestionnaireQuestion' object has no attribute '{name}'")

class QuestionnaireListValues(Base):
    """Возможные значения для вопросов типа select/dropdown"""
    __tablename__ = 'questionnaire_list_values'
    __table_args__ = (
        # Уникальность значения в рамках одного вопроса
        Index('ix_questionnaire_values_unique', 'question_id', 'value', unique=True),
        {'schema': 'kaitenhr'}
    )
    
    id = Column(Integer, primary_key=True)
    question_id = Column(Integer, ForeignKey('kaitenhr.questionnaire_questions.id'), nullable=False)
    value = Column(String(255), nullable=False, comment="Отображаемое значение (например, 'Мужской')")
    guid = Column(String(36), nullable=True, comment="GUID для интеграции с внешними системами")
    sort_order = Column(Integer, default=0, comment="Порядок сортировки")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Связи
    question = relationship("QuestionnaireQuestion", back_populates="list_values")

# УДАЛЕНЫ ЛИШНИЕ КЛАССЫ:
# - class ReferenceSource(Base)
# - class ReferenceData(Base)

class Users(Base):
    """Модель пользователей"""
    __tablename__ = 'users'
    __table_args__ = (
        Index('ix_users_token_hash', 'token_hash'),
        {'schema': 'kaitenhr'}
    )
    
    id = Column(Integer, primary_key=True)
    kaiten_user_id = Column(Integer, unique=True, nullable=False, comment="ID пользователя в Kaiten")
    name = Column(String(255), nullable=False, comment="ФИО пользователя")
    email = Column(String(255), nullable=True, comment="Email пользователя")
    login = Column(String(100), nullable=True, comment="Логин пользователя")
    token_hash = Column(String(64), nullable=True, index=True, comment="SHA256 hash of Kaiten API token for authentication")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class JournalAnswers(Base):
    """Модель журнала ответов на анкеты (основная запись)"""
    __tablename__ = 'journal_answers'
    __table_args__ = (
        # Обычный индекс для поиска по карточке (без unique ограничения)
        Index('ix_journal_card_user', 'kaiten_card_id', 'user_id', unique=False),
        {'schema': 'kaitenhr'}
    )
    
    id = Column(Integer, primary_key=True)
    kaiten_card_id = Column(Integer, nullable=False, comment="ID карточки в Kaiten")
    questionnaire_id = Column(Integer, ForeignKey('kaitenhr.questionnaires.id'), nullable=False, comment="ID шаблона анкеты")
    user_id = Column(Integer, ForeignKey('kaitenhr.users.id'), nullable=False, comment="ID пользователя, который создал запись")
    status = Column(String(50), default='draft', comment="Статус заполнения: draft, completed, archived")
    current_step = Column(Integer, default=1, comment="Текущий шаг заполнения")
    is_locked = Column(Boolean, default=False, comment="Заблокирована ли анкета для редактирования")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Связи
    questionnaire = relationship("Questionnaire", back_populates="journal_answers")
    user = relationship("Users", back_populates="journal_answers")
    answers = relationship("Answers", back_populates="journal", cascade="all, delete-orphan")


class Answers(Base):
    """Модель ответов на вопросы анкет (версионированные ответы)"""
    __tablename__ = 'answers'
    __table_args__ = {'schema': 'kaitenhr'}
    
    id = Column(Integer, primary_key=True)
    journal_id = Column(Integer, ForeignKey('kaitenhr.journal_answers.id'), nullable=False, comment="ID записи в журнале")
    question_num = Column(Integer, nullable=False, comment="Номер вопроса (business key, НЕ database ID)")
    answer_value = Column(Text, nullable=True, comment="Значение ответа (текст)")
    answer_guid = Column(String(36), nullable=True, comment="GUID ответа из справочника")
    version = Column(Integer, default=1, comment="Версия ответа")
    user_id = Column(Integer, ForeignKey('kaitenhr.users.id'), nullable=False, comment="ID пользователя, который дал ответ")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Связи
    journal = relationship("JournalAnswers", back_populates="answers")
    # question связь убрана - используем question_num для поиска, а не FK
    user = relationship("Users", back_populates="answers")


# Обновляем существующие модели для связей
Questionnaire.journal_answers = relationship("JournalAnswers", back_populates="questionnaire")
# QuestionnaireQuestion.answers связь убрана - используем question_num для поиска
Users.journal_answers = relationship("JournalAnswers", back_populates="user")
Users.answers = relationship("Answers", back_populates="user")


# УДАЛЕНЫ ЛИШНИЕ КЛАССЫ:
# - class ReferenceData(Base)
# - class AnswersRaw(Base) - больше не нужна после оптимизации до 3-запросной схемы

class SpaceSettings(Base):
    """Настройки пространств (spaces)"""
    __tablename__ = 'space_settings'
    __table_args__ = (
        # Уникальность space_id только для активных настроек
        Index('ix_space_settings_space_active', 'space_id', unique=True, postgresql_where=text('is_active = true')),
        {'schema': 'kaitenhr'}
    )
    
    id = Column(Integer, primary_key=True)
    space_id = Column(Integer, nullable=False)  # Убираем unique=True, теперь уникальность только для активных
    questionnaire_id = Column(Integer, ForeignKey('kaitenhr.questionnaires.id'), nullable=True)  # Выбранная анкета
    is_active = Column(Boolean, default=True)  # Добавляем поле активности
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Связи
    questionnaire = relationship("Questionnaire")


class BoardSettings(Base):
    """Настройки досок (boards) - основная архитектура системы"""
    __tablename__ = 'board_settings'
    __table_args__ = (
        # Уникальность board_id только для активных настроек
        Index('ix_board_settings_board_active', 'board_id', unique=True, postgresql_where=text('is_active = true')),
        {'schema': 'kaitenhr'}
    )
    
    id = Column(Integer, primary_key=True)
    board_id = Column(Integer, nullable=False)  # ID доски из Kaiten SDK
    questionnaire_id = Column(Integer, ForeignKey('kaitenhr.questionnaires.id'), nullable=True)  # Выбранная анкета
    is_active = Column(Boolean, default=True)  # Поле активности
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Связи
    questionnaire = relationship("Questionnaire")


class MotivationCoeffs(Base):
    """Коэффициенты мотивации (загружаются из JSON)"""
    __tablename__ = 'motivation_coeffs'
    __table_args__ = {'schema': 'kaitenhr'}

    id = Column(Integer, primary_key=True)
    city = Column(String(255), nullable=False, comment="Название города")
    district_coeff = Column(String(50), nullable=True, comment="Районный коэффициент")
    north_coeff = Column(String(50), nullable=True, comment="Северный коэффициент")
    created_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<MotivationCoeffs(city={self.city}, district_coeff={self.district_coeff}, north_coeff={self.north_coeff})>"

class ScheduledEmail(Base):
    """Очередь писем для отложенной отправки через Airflow DAG."""
    __tablename__ = "scheduled_emails"
    __table_args__ = (
        Index("ix_scheduled_emails_status_scheduled", "status", "scheduled_at_utc"),
        {"schema": "kaitenhr"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_id = Column(
        String(255), nullable=True, unique=True,
        comment="Идемпотентный ключ (card_id+email_type+recipient)"
    )
    status = Column(
        String(20), nullable=False, default="pending",
        comment="pending | processing | sent | failed | cancelled"
    )
    scheduled_at_utc = Column(DateTime(timezone=True), nullable=False, comment="Время отправки (UTC)")
    from_email = Column(String(255), nullable=False)
    to_emails = Column(JSON, nullable=False, comment="Список получателей")
    cc_emails = Column(JSON, nullable=True, comment="Копия")
    bcc_emails = Column(JSON, nullable=True, comment="Скрытая копия")
    subject = Column(String(500), nullable=False)
    body = Column(Text, nullable=False, comment="Готовый HTML или текст письма")
    is_html = Column(Boolean, default=True)
    email_type = Column(String(100), nullable=True, comment="Тип письма: first_steps, survey_week и т.д.")
    email_metadata = Column(JSON, nullable=True, comment="Доп. данные: card_id, candidate_name, event")
    attachments = Column(JSON, nullable=True, comment="Вложения: [{filename, content_b64, mime_type}]")
    attempt_count = Column(Integer, default=0)
    max_attempts = Column(Integer, default=3)
    last_error = Column(Text, nullable=True)
    locked_at = Column(DateTime(timezone=True), nullable=True)
    locked_by = Column(String(100), nullable=True)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )
    updated_at = Column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )


# Настройка базы данных
def get_database_url():
    """Получить URL подключения к базе данных"""
    # Сначала пробуем готовый DATABASE_URL
    database_url = os.getenv('DATABASE_URL')
    if database_url:
        return database_url
    
    # Если нет, строим из отдельных параметров
    db_host = os.getenv('DB_HOST', 'localhost')
    db_port = os.getenv('DB_PORT', '5432')
    db_name = os.getenv('DB_NAME', 'kaiten_hr')
    db_user = os.getenv('DB_USER', 'postgres')
    db_password = os.getenv('DB_PASSWORD', 'postgres')
    
    return f"postgresql://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"

def create_engine_instance():
    """Создать экземпляр SQLAlchemy engine с connection pooling"""
    database_url = get_database_url()
    return create_engine(
        database_url, 
        echo=False,  # Отключаем SQL логи чтобы избежать конфликтов с loguru
        client_encoding='utf8',
        connect_args={"client_encoding": "utf8"},
        # 🚀 ОПТИМИЗАЦИЯ: Connection pooling для уменьшения числа подключений
        pool_size=10,          # Размер пула постоянных соединений
        max_overflow=20,       # Максимальное число дополнительных соединений
        pool_pre_ping=True,    # Проверка соединений перед использованием
        pool_recycle=3600      # Пересоздание соединений каждый час
    )

# 🚀 ОПТИМИЗАЦИЯ: Глобальный engine для переиспользования соединений
_global_engine = None

def get_global_engine():
    """Получить глобальный engine (создаётся единожды)"""
    global _global_engine
    if _global_engine is None:
        _global_engine = create_engine_instance()
    return _global_engine

def get_session():
    """
    DEPRECATED: Используйте get_db() для Dependency Injection
    Получить сессию базы данных через глобальный engine
    """
    engine = get_global_engine()
    SessionLocal = sessionmaker(bind=engine)
    return SessionLocal()

def get_db():
    """
    FastAPI Dependency для получения DB сессии.
    Автоматически закрывает сессию после запроса.
    
    Usage:
        @router.get("/endpoint")
        async def endpoint(db: Session = Depends(get_db)):
            ...
    """
    engine = get_global_engine()
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db():
    """Инициализировать базу данных"""
    engine = get_global_engine()
    
    # Создаем схему kaitenhr если её нет
    with engine.connect() as connection:
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS kaitenhr"))
        connection.commit()
    
    # Создаем таблицы
    Base.metadata.create_all(bind=engine)
    print("Database schema 'kaitenhr' and tables created successfully!")

if __name__ == "__main__":
    init_db()
