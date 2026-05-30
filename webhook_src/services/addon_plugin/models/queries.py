"""
Database Access Layer (DAL) - изолированные запросы к БД

Этот модуль содержит все сложные SQL запросы, вынесенные из сервисов.
Принцип: один класс = одна таблица/сущность, методы принимают session как первый аргумент.

Usage:
    from models.queries import QuestionnaireQueries
    
    # В сервисе
    questionnaire = QuestionnaireQueries.get_by_id(db, questionnaire_id)
"""
from typing import List, Optional, Dict
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import and_, or_, func, text
from datetime import datetime

from models.database import (
    Questionnaire, QuestionnaireStep, QuestionnaireQuestion, QuestionnaireListValues,
    Users, JournalAnswers, Answers, BoardSettings
)


class QuestionnaireQueries:
    """Запросы для работы с анкетами"""
    
    @staticmethod
    def get_by_id(db: Session, questionnaire_id: int) -> Optional[Questionnaire]:
        """Получить анкету по ID"""
        return db.query(Questionnaire).filter(
            Questionnaire.id == questionnaire_id
        ).first()
    
    @staticmethod
    def get_active_by_name(db: Session, name: str) -> Optional[Questionnaire]:
        """Получить активную анкету по имени"""
        return db.query(Questionnaire).filter(
            and_(
                Questionnaire.name == name,
                Questionnaire.is_active == True
            )
        ).first()
    
    @staticmethod
    def get_by_name(db: Session, name: str, include_inactive: bool = False) -> Optional[Questionnaire]:
        """Получить анкету по имени с опциональным фильтром активности"""
        query = db.query(Questionnaire).filter(Questionnaire.name == name)
        if not include_inactive:
            query = query.filter(Questionnaire.is_active == True)
        return query.first()
    
    @staticmethod
    def get_with_steps(db: Session, questionnaire_id: int) -> Optional[Questionnaire]:
        """Получить анкету со всеми шагами (eager loading)"""
        return db.query(Questionnaire).options(
            joinedload(Questionnaire.steps)
        ).filter(Questionnaire.id == questionnaire_id).first()
    
    @staticmethod
    def get_with_full_structure(db: Session, questionnaire_id: int) -> Optional[Questionnaire]:
        """Получить анкету со всей структурой (шаги + вопросы + значения)"""
        return db.query(Questionnaire).options(
            joinedload(Questionnaire.steps).joinedload(QuestionnaireStep.questions),
            joinedload(Questionnaire.questions)
        ).filter(Questionnaire.id == questionnaire_id).first()
    
    @staticmethod
    def get_all_active(db: Session) -> List[Questionnaire]:
        """Получить все активные анкеты"""
        return db.query(Questionnaire).filter(
            Questionnaire.is_active == True
        ).all()
    
    @staticmethod
    def get_latest_version(db: Session, first_version_id: int) -> Optional[Questionnaire]:
        """Получить последнюю версию анкеты по ID первой версии"""
        return db.query(Questionnaire).filter(
            Questionnaire.first_version_id == first_version_id
        ).order_by(Questionnaire.version_num.desc()).first()


class QuestionnaireStepQueries:
    """Запросы для работы с шагами анкеты"""
    
    @staticmethod
    def get_by_questionnaire(db: Session, questionnaire_id: int) -> List[QuestionnaireStep]:
        """Получить все шаги анкеты"""
        return db.query(QuestionnaireStep).filter(
            QuestionnaireStep.questionnaire_id == questionnaire_id
        ).order_by(QuestionnaireStep.step_num).all()
    
    @staticmethod
    def get_with_questions(db: Session, questionnaire_id: int) -> List[QuestionnaireStep]:
        """Получить шаги со всеми вопросами (eager loading)"""
        return db.query(QuestionnaireStep).options(
            joinedload(QuestionnaireStep.questions)
        ).filter(
            QuestionnaireStep.questionnaire_id == questionnaire_id
        ).order_by(QuestionnaireStep.step_num).all()


class QuestionnaireQuestionQueries:
    """Запросы для работы с вопросами анкеты"""
    
    @staticmethod
    def get_by_questionnaire(db: Session, questionnaire_id: int) -> List[QuestionnaireQuestion]:
        """Получить все вопросы анкеты"""
        return db.query(QuestionnaireQuestion).filter(
            QuestionnaireQuestion.questionnaire_id == questionnaire_id
        ).order_by(QuestionnaireQuestion.question_num).all()
    
    @staticmethod
    def get_by_question_num(db: Session, questionnaire_id: int, question_num: int) -> Optional[QuestionnaireQuestion]:
        """Получить вопрос по номеру"""
        return db.query(QuestionnaireQuestion).filter(
            and_(
                QuestionnaireQuestion.questionnaire_id == questionnaire_id,
                QuestionnaireQuestion.question_num == question_num
            )
        ).first()
    
    @staticmethod
    def get_by_question_nums(db: Session, questionnaire_id: int, question_nums: List[int]) -> List[QuestionnaireQuestion]:
        """Получить вопросы по списку номеров с предзагрузкой step (для избежания N+1)"""
        return db.query(QuestionnaireQuestion).options(
            joinedload(QuestionnaireQuestion.step)
        ).filter(
            and_(
                QuestionnaireQuestion.questionnaire_id == questionnaire_id,
                QuestionnaireQuestion.question_num.in_(question_nums)
            )
        ).all()
    
    @staticmethod
    def get_sql_sources(db: Session, questionnaire_id: int) -> List[QuestionnaireQuestion]:
        """Получить все вопросы с SQL источниками"""
        return db.query(QuestionnaireQuestion).filter(
            and_(
                QuestionnaireQuestion.questionnaire_id == questionnaire_id,
                QuestionnaireQuestion.source_type == 'SQL',
                QuestionnaireQuestion.sql_query.isnot(None)
            )
        ).all()


class AnswerQueries:
    """Запросы для работы с ответами"""
    
    @staticmethod
    def get_latest_by_card(db: Session, kaiten_card_id: int) -> List[JournalAnswers]:
        """Получить последние ответы для карточки из view latest_answers"""
        # Используем view для получения только последней версии каждого ответа
        result = db.execute(
            text("""
                SELECT kaiten_card_id, answer_id, question_num, answer_value, answer_guid, step_num 
                FROM kaitenhr.latest_answers 
                WHERE kaiten_card_id = :card_id
                ORDER BY question_num
            """),
            {"card_id": kaiten_card_id}
        )
        return result.fetchall()
    
    @staticmethod
    def get_by_card_and_question(db: Session, kaiten_card_id: int, question_num: int) -> Optional[JournalAnswers]:
        """Получить последний ответ для конкретного вопроса"""
        return db.query(JournalAnswers).filter(
            and_(
                JournalAnswers.kaiten_card_id == kaiten_card_id,
                JournalAnswers.question_num == question_num
            )
        ).order_by(JournalAnswers.version.desc()).first()
    
    @staticmethod
    def get_all_for_journal(db: Session, journal_id: int) -> List[JournalAnswers]:
        """Получить все ответы для журнала"""
        return db.query(JournalAnswers).filter(
            JournalAnswers.journal_id == journal_id
        ).order_by(JournalAnswers.question_num).all()
    
    @staticmethod
    def count_answered_questions(db: Session, kaiten_card_id: int) -> int:
        """Подсчитать количество отвеченных вопросов для карточки"""
        return db.query(func.count(func.distinct(JournalAnswers.question_num))).filter(
            JournalAnswers.kaiten_card_id == kaiten_card_id
        ).scalar()


class UserQueries:
    """Запросы для работы с пользователями"""
    
    @staticmethod
    def get_by_kaiten_id(db: Session, kaiten_user_id: int) -> Optional[Users]:
        """Получить пользователя по Kaiten ID"""
        return db.query(Users).filter(
            Users.kaiten_user_id == kaiten_user_id
        ).first()
    
    @staticmethod
    def get_or_create(db: Session, kaiten_user_id: int, name: str, email: str = None, login: str = None) -> Users:
        """Получить или создать пользователя"""
        user = UserQueries.get_by_kaiten_id(db, kaiten_user_id)
        if not user:
            user = Users(
                kaiten_user_id=kaiten_user_id,
                name=name,
                email=email,
                login=login
            )
            db.add(user)
            db.flush()  # Получить ID без commit
        return user


class BoardSettingsQueries:
    """Запросы для работы с настройками досок"""
    
    @staticmethod
    def get_by_board_id(db: Session, board_id: int) -> Optional[BoardSettings]:
        """Получить настройки доски"""
        return db.query(BoardSettings).filter(
            BoardSettings.board_id == board_id
        ).first()
    
    @staticmethod
    def get_all_active(db: Session) -> List[BoardSettings]:
        """Получить все активные настройки досок"""
        return db.query(BoardSettings).filter(
            BoardSettings.is_active == True
        ).all()
    
    @staticmethod
    def get_questionnaire_for_board(db: Session, board_id: int) -> Optional[int]:
        """Получить ID анкеты для доски"""
        settings = BoardSettingsQueries.get_by_board_id(db, board_id)
        return settings.questionnaire_id if settings else None


class QuestionnaireListValuesQueries:
    """Запросы для работы со статическими значениями"""
    
    @staticmethod
    def get_by_question(db: Session, question_id: int) -> List[QuestionnaireListValues]:
        """Получить все статические значения для вопроса"""
        return db.query(QuestionnaireListValues).filter(
            QuestionnaireListValues.question_id == question_id
        ).order_by(QuestionnaireListValues.sort_order).all()
    
    @staticmethod
    def get_by_questionnaire(db: Session, questionnaire_id: int) -> List[QuestionnaireListValues]:
        """Получить все статические значения для анкеты через join"""
        return db.query(QuestionnaireListValues).join(
            QuestionnaireQuestion
        ).filter(
            QuestionnaireQuestion.questionnaire_id == questionnaire_id
        ).order_by(
            QuestionnaireListValues.question_id,
            QuestionnaireListValues.sort_order
        ).all()
