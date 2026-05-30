"""
Service for managing questionnaire answers
"""
from typing import List, Dict, Optional
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from datetime import datetime
from models.database import (
    Users, JournalAnswers, Answers, Questionnaire, 
    QuestionnaireQuestion, QuestionnaireStep
)
from models.queries import AnswerQueries, UserQueries
from core.logging_config import get_logger

log = get_logger(__name__)

class AnswerService:
    """Сервис для работы с ответами на анкеты"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_or_create_user(self, kaiten_user_id: int, name: str, email: str = None, login: str = None) -> Users:
        """
        Получить или создать пользователя
        
        Args:
            kaiten_user_id: ID пользователя в Kait            )
            
            result = self.db.execute(query, {"card_id": kaiten_card_id})
            answers = {}
            
            for row in result:          name: ФИО пользователя
            email: Email пользователя
            login: Логин пользователя
            
        Returns:
            Объект пользователя
        """
        return UserQueries.get_or_create(self.db, kaiten_user_id, name, email, login)
    
    def create_journal(self, kaiten_card_id: int, questionnaire_id: int, user_id: int) -> JournalAnswers:
        """
        ВСЕГДА создаем новую запись в журнале для каждого сохранения
        
        Args:
            kaiten_card_id: ID карточки в Kaiten
            questionnaire_id: ID анкеты
            user_id: ID пользователя
            
        Returns:
            Новый объект журнала ответов
        """
        # НОВАЯ ЛОГИКА: ВСЕГДА создаем новую запись в журнале при каждом сохранении
        journal = JournalAnswers(
            kaiten_card_id=kaiten_card_id,
            questionnaire_id=questionnaire_id,
            user_id=user_id,
            status='draft',
            current_step=1
        )
        self.db.add(journal)
        self.db.flush()  # Получаем ID
        
        return journal
    
    def get_journal_by_card(self, kaiten_card_id: int, user_id: int = None) -> Optional[JournalAnswers]:
        """
        Получить ПОСЛЕДНИЙ журнал ответов по ID карточки (по дате создания)
        
        Args:
            kaiten_card_id: ID карточки в Kaiten
            user_id: ID пользователя (опционально, для фильтрации)
            
        Returns:
            Последний объект журнала ответов или None
        """
        query = self.db.query(JournalAnswers).filter(
            JournalAnswers.kaiten_card_id == kaiten_card_id
        )
        
        if user_id is not None:
            query = query.filter(JournalAnswers.user_id == user_id)
        
        # Возвращаем ПОСЛЕДНЮЮ запись по времени создания
        return query.order_by(JournalAnswers.created_at.desc()).first()
    
    def get_max_answered_question_id(self, journal_id: int) -> int:
        """
        Вернуть максимальный question_num, для которого есть ответы в журнале
        """
        from sqlalchemy import func
        max_qnum = self.db.query(func.max(Answers.question_num)).filter(
            Answers.journal_id == journal_id
        ).scalar()

        return int(max_qnum) if max_qnum else 0
    
    def should_save_question(self, question_num: int, current_step: int, journal_id: int) -> bool:
        """
        Проверить, нужно ли сохранять ответ на вопрос
        
        Args:
            question_num: Номер вопроса (business key)
            current_step: Текущий шаг пользователя
            journal_id: ID журнала ответов
            
        Returns:
            True если вопрос нужно сохранить, False иначе
        """
        # Получаем информацию о вопросе по question_num
        question = self.db.query(QuestionnaireQuestion).filter(
            QuestionnaireQuestion.question_num == question_num
        ).first()
        
        if not question or not question.step:
            log.warning(f"Question {question_num} не найден или не имеет шага")
            return False
        
        question_step = question.step.step_num
        
        # УПРОЩЕНО: Разрешаем сохранение всех вопросов, которые существуют в анкете
        # Убрана сложная логика проверки max_answered_step, так как она не используется
        
        log.info(f"Question {question_num}: step={question_step}, current={current_step} -> РАЗРЕШЕНО")
        
        return True
    
    def save_answer(self, journal_id: int, question_num: int, answer_value: str, user_id: int, answer_guid: str = None) -> Answers:
        """
        Сохранить ответ на вопрос
        
        Args:
            journal_id: ID записи в журнале
            question_num: Номер вопроса (business key)
            answer_value: Значение ответа (текст)
            user_id: ID пользователя
            answer_guid: GUID выбранного значения (для dropdown списков, может быть пустым для кастомных ответов)
            
        Returns:
            Объект ответа
        """
        # Экранируем специальные символы в значении ответа
        if answer_value:
            answer_value = str(answer_value).strip()
        
        # Получаем текущий журнал, чтобы знать kaiten_card_id
        journal = self.db.query(JournalAnswers).filter(
            JournalAnswers.id == journal_id
        ).first()
        
        if not journal:
            raise ValueError(f"Журнал с ID {journal_id} не найден")
        
        # Ищем максимальную версию для этого вопроса по ВСЕЙ КАРТОЧКЕ (все журналы)
        from sqlalchemy import func
        max_version_subquery = self.db.query(
            func.max(Answers.version).label('max_version')
        ).join(JournalAnswers, Answers.journal_id == JournalAnswers.id).filter(
            JournalAnswers.kaiten_card_id == journal.kaiten_card_id,
            Answers.question_num == question_num
        ).scalar()
        
        # Ищем последний ответ на этот вопрос в рамках ВСЕЙ КАРТОЧКИ
        last_answer = self.db.query(Answers).join(
            JournalAnswers, Answers.journal_id == JournalAnswers.id
        ).filter(
            JournalAnswers.kaiten_card_id == journal.kaiten_card_id,
            Answers.question_num == question_num,
            Answers.version == max_version_subquery
        ).first()
        
        # ИСПРАВЛЕНИЕ: Проверяем, изменился ли ответ
        if last_answer:
            # Сравниваем и значение, и GUID
            if (last_answer.answer_value == answer_value and 
                last_answer.answer_guid == answer_guid):
                # Ответ не изменился, возвращаем существующий
                return last_answer
        
        # Версия = максимальная версия по карточке + 1
        new_version = (max_version_subquery + 1) if max_version_subquery else 1
        
        # Создаем новую версию ответа только если он изменился
        answer = Answers(
            journal_id=journal_id,
            question_num=question_num,
            answer_value=answer_value,
            answer_guid=answer_guid,  # Сохраняем GUID отдельно
            version=new_version,
            user_id=user_id
        )
        
        self.db.add(answer)
        self.db.flush()
        
        return answer
    
    def get_questionnaire_data_single_query(self, kaiten_card_id: int, user_id: int, board_id: int) -> Dict:
        """
        Супер-оптимизированное получение ВСЕХ данных анкеты одним JOIN запросом через board_settings
        Этот метод заменяет множественные циклы и запросы одним сложным запросом
        
        Args:
            kaiten_card_id: ID карточки в Kaiten
            user_id: ID пользователя
            board_id: ID доски (для получения настроек анкеты через board_settings)
            
        Returns:
            Полные данные анкеты со структурой, вопросами, опциями и текущими ответами
        """
        from sqlalchemy import text
        
        # СУПЕР-ЗАПРОС: получаем ВСЕ данные одним JOIN-ом через board_settings
        query = text("""
            WITH
            current_answers AS (
                SELECT DISTINCT ON (a.question_num)
                    a.question_num,
                    a.answer_value,
                    a.answer_guid
                FROM kaitenhr.board_settings as bs
                JOIN kaitenhr.journal_answers as ja
                    ON bs.questionnaire_id = ja.questionnaire_id
                    AND ja.kaiten_card_id = :kaiten_card_id
                JOIN kaitenhr.answers a
                    ON ja.id = a.journal_id
                WHERE bs.board_id = :board_id
                ORDER BY a.question_num, a.version DESC
            )
            -- ОСНОВНОЙ ЗАПРОС: вся структура анкеты + опции + ответы
            SELECT
                -- Анкета
                q.id as questionnaire_id,
                q.name as questionnaire_name,
                q.description as questionnaire_description,

                -- Журнал
                COALESCE(ja.id, 0) as journal_id,
                COALESCE(ja.current_step, 1) as current_step,

                -- Агрегированные данные
                json_agg(
                    jsonb_build_object(
                        'step_id', qs.id,
                        'step_num', qs.step_num,
                        'step_title', qs.title,
                        'step_description', qs.description
                    )
                    ORDER BY qs.step_num
                ) as steps,

                json_agg(
                    jsonb_build_object(
                        'question_id', qq.question_num,
                        'step_id', qq.step_id,
                        'text', qq.text,
                        'type', qq.type,
                        'source', qq.source,
                        'source_type', qq.source_type,
                        'sql_query', qq.sql_query,
                        'required', qq.required,
                        'validation', qq.validation,
                        'depended_at_id', qq.depended_at_id,
                        'kaiten_field_id', qq.kaiten_field_id
                    )
                    ORDER BY qq.id
                ) as questions,

                COALESCE(
                    json_agg(
                        jsonb_build_object(
                            'question_num', qlv.question_num,
                            'value', qlv.value,
                            'guid', qlv.guid,
                            'sort_order', qlv.sort_order
                        )
                        ORDER BY qlv.question_num, qlv.sort_order
                    ) FILTER (WHERE qlv.question_num IS NOT NULL),
                    '[]'::json
                ) as static_options,

                COALESCE(
                    json_agg(
                        jsonb_build_object(
                            'question_num', ca.question_num,
                            'value', ca.answer_value,
                            'guid', ca.answer_guid
                        )
                    ) FILTER (WHERE ca.question_num IS NOT NULL),
                    '[]'::json
                ) as current_answers

            FROM kaitenhr.board_settings bs
            JOIN kaitenhr.questionnaires q ON bs.questionnaire_id = q.id
            JOIN kaitenhr.questionnaire_steps qs ON q.id = qs.questionnaire_id
            JOIN kaitenhr.questionnaire_questions qq ON qs.id = qq.step_id
            LEFT JOIN kaitenhr.questionnaire_list_values qlv ON qq.id = qlv.question_id
            LEFT JOIN current_answers ca ON qq.question_num = ca.question_num
            LEFT JOIN kaitenhr.journal_answers as ja
                ON q.id = ja.questionnaire_id
                AND ja.kaiten_card_id = :kaiten_card_id
                AND ja.user_id = :user_id
            WHERE bs.board_id = :board_id
            AND q.is_active = true
            GROUP BY q.id, q.name, q.description, ja.id, ja.current_step
        """)
        
        result = self.db.execute(query, {
            'kaiten_card_id': kaiten_card_id,
            'user_id': user_id,
            'board_id': board_id
        }).fetchone()
        
        if not result:
            return {'error': f'Анкета для доски {board_id} не найдена или не настроена'}
        
        # Если журнала нет - создаем его
        if result.journal_id == 0:
            journal = JournalAnswers(
                kaiten_card_id=kaiten_card_id,
                questionnaire_id=result.questionnaire_id,
                user_id=user_id,
                status='draft',
                current_step=1
            )
            self.db.add(journal)
            self.db.flush()
            journal_id = journal.id
            current_step = 1
        else:
            journal_id = result.journal_id
            current_step = result.current_step
        
        # Преобразуем данные в удобный формат
        steps_by_id = {}
        for step_data in result.steps:
            step_id = step_data['step_id']
            steps_by_id[step_id] = {
                'id': step_id,
                'step_num': step_data['step_num'],
                'title': step_data['step_title'],
                'description': step_data['step_description'],
                'questions': []
            }
        
        # Группируем статические опции по question_id
        options_by_question = {}
        for option_data in result.static_options:
            question_id = option_data['question_id']
            if question_id not in options_by_question:
                options_by_question[question_id] = []
            options_by_question[question_id].append({
                'id': option_data['option_id'],
                'value': option_data['value'],
                'guid': option_data['guid'],
                'sort_order': option_data['sort_order']
            })
        
        # КРИТИЧЕСКИ ВАЖНО: Получаем динамические опции из SQL запросов
        sql_options_by_question = {}
        dependencies_map = {}  # Карта зависимостей для связанных полей
        
        for question_data in result.questions:
            question_id = question_data['question_id']
            source_type = question_data['source_type']
            sql_query = question_data['sql_query']
            depended_at_id = question_data['depended_at_id']
            
            # Регистрируем зависимости
            if depended_at_id:
                if depended_at_id not in dependencies_map:
                    dependencies_map[depended_at_id] = []
                dependencies_map[depended_at_id].append({
                    'question_id': question_id,
                    'sql_query': sql_query
                })
            
            # Загружаем SQL опции для полей с source_type='SQL'
            if source_type == 'SQL' and sql_query and question_data['type'] == 'select':
                try:
                    # Используем sql_cache_manager для получения данных из кэша
                    from services.sql_cache_manager import sql_cache_manager
                    # Используем source из вопроса, если есть, иначе формируем ключ по question_id
                    source_key = question_data.get('source', f"question_{question_id}")
                    sql_options = sql_cache_manager.get_reference_data_by_source(
                        source=source_key,
                        filter_value=None
                    )
                    sql_options_by_question[question_id] = sql_options
                    
                except Exception as e:
                    log.error(f"Ошибка получения опций для вопроса {question_id} из кэша: {e}")
                    sql_options_by_question[question_id] = []
        
        # Группируем вопросы по шагам и добавляем ВСЕ опции (статические + динамические)
        for question_data in result.questions:
            question_id = question_data['question_id']
            step_id = question_data['step_id']
            source_type = question_data['source_type']
            
            # Собираем все опции для вопроса
            all_options = []
            
            # Добавляем статические опции
            if question_id in options_by_question:
                all_options.extend(options_by_question[question_id])
            
            # Добавляем динамические SQL опции
            if question_id in sql_options_by_question:
                for sql_option in sql_options_by_question[question_id]:
                    all_options.append({
                        'id': sql_option.get('id'),
                        'value': sql_option.get('value'),
                        'guid': sql_option.get('guid'),
                        'sort_order': sql_option.get('sort_order', 0),
                        'parent_value': sql_option.get('parent_value'),  # Для фильтрации
                        'filter_data': sql_option.get('filter_data')     # Дополнительные данные
                    })
            
            question = {
                'id': question_id,
                'text': question_data['text'],
                'type': question_data['type'],
                'source': question_data['source'],
                'source_type': source_type,
                'sql_query': question_data['sql_query'],
                'required': question_data['required'],
                'validation': question_data['validation'],
                'depended_at_id': question_data['depended_at_id'],
                'kaiten_field_id': question_data['kaiten_field_id'],
                'options': all_options
            }
            
            if step_id in steps_by_id:
                steps_by_id[step_id]['questions'].append(question)
        
        # Преобразуем текущие ответы
        current_answers = {}
        for answer_data in result.current_answers:
            current_answers[answer_data['question_id']] = {
                'value': answer_data['value'],
                'guid': answer_data['guid']
            }
        
        # Определяем завершенные шаги
        completed_steps = []
        for step in steps_by_id.values():
            step_questions = [q['id'] for q in step['questions']]
            answered_questions = [qid for qid in step_questions if qid in current_answers]
            if answered_questions:  # Если есть хотя бы один ответ в шаге
                completed_steps.append(step['step_num'])
        
        return {
            'success': True,
            'questionnaire': {
                'id': result.questionnaire_id,
                'name': result.questionnaire_name,
                'description': result.questionnaire_description
            },
            'journal_id': journal_id,
            'current_step': current_step,
            'steps': sorted(steps_by_id.values(), key=lambda x: x['step_num']),
            'current_answers': current_answers,
            'completed_steps': sorted(completed_steps),
            'dependencies': dependencies_map  # Карта зависимостей для динамических фильтров
        }

    def get_current_answers(self, journal_id: int) -> Dict[int, Dict[str, any]]:
        """
        Получить текущие (последние) ответы по журналу
        
        Args:
            journal_id: ID записи в журнале
            
        Returns:
            Словарь {question_id: {'value': answer_value, 'guid': answer_guid}}
        """
        # Подзапрос для получения максимальной версии каждого ответа
        subquery = self.db.query(
            Answers.question_num,
            self.db.query(Answers.version).filter(
                Answers.journal_id == journal_id,
                Answers.question_num == Answers.question_num
            ).scalar_subquery().label('max_version')
        ).filter(Answers.journal_id == journal_id).subquery()
        
        # Получаем последние версии ответов
        answers = self.db.query(Answers).join(
            subquery,
            (Answers.question_num == subquery.c.question_num) &
            (Answers.version == subquery.c.max_version)
        ).filter(Answers.journal_id == journal_id).all()
        
        return {
            answer.question_num: {
                'value': answer.answer_value,
                'guid': answer.answer_guid
            } for answer in answers
        }
    
    def get_current_answer_values(self, journal_id: int) -> Dict[int, str]:
        """
        Получить только текстовые значения текущих ответов (для обратной совместимости)
        
        Args:
            journal_id: ID записи в журнале
            
        Returns:
            Словарь {question_id: answer_value}
        """
        answers = self.get_current_answers(journal_id)
        return {qid: data['value'] for qid, data in answers.items()}
    
    def get_completed_steps(self, journal_id: int) -> List[int]:
        """
        Получить номера шагов, которые имеют хотя бы один ответ
        
        Args:
            journal_id: ID записи в журнале
            
        Returns:
            Список номеров шагов
        """
        from sqlalchemy.orm import aliased
        from models.database import QuestionnaireStep
        
        # Подзапрос для получения шагов с ответами
        step_alias = aliased(QuestionnaireStep)
        
        steps = self.db.query(
            step_alias.step_num.distinct()
        ).join(
            QuestionnaireQuestion, step_alias.id == QuestionnaireQuestion.step_id
        ).join(
            Answers, QuestionnaireQuestion.question_num == Answers.question_num
        ).filter(
            Answers.journal_id == journal_id
        ).all()
        
        return [step[0] for step in steps]
    
    def update_journal_step(self, journal_id: int, current_step: int):
        """
        Обновить текущий шаг в журнале
        
        Args:
            journal_id: ID записи в журнале
            current_step: Номер текущего шага
        """
        journal = self.db.query(JournalAnswers).filter(
            JournalAnswers.id == journal_id
        ).first()
        
        if journal:
            journal.current_step = current_step
            journal.updated_at = datetime.utcnow()
    
    def get_user_answers(self, kaiten_card_id: int, kaiten_user_id: int) -> Dict:
        """
        Получить сохраненные ответы из ПОСЛЕДНЕГО журнала для карточки
        
        Args:
            kaiten_card_id: ID карточки в Kaiten
            kaiten_user_id: ID пользователя в Kaiten (для совместимости, не используется)
            
        Returns:
            Словарь с ответами из последнего журнала
        """
        try:
            # Получаем пользователя (для совместимости)
            user = self.db.query(Users).filter(
                Users.kaiten_user_id == kaiten_user_id
            ).first()
            
            if not user:
                return {}
                
            # Получаем ПОСЛЕДНИЙ журнал ответов для карточки (независимо от пользователя)
            journal = self.db.query(JournalAnswers).filter(
                JournalAnswers.kaiten_card_id == kaiten_card_id
            ).order_by(JournalAnswers.created_at.desc()).first()
            
            if not journal:
                return {}
                
            # ОПТИМИЗИРОВАННЫЙ ПОДХОД: Один комплексный запрос вместо множественных
            from sqlalchemy import func
            
            # Создаем подзапрос для максимальных версий
            max_versions = self.db.query(
                Answers.question_num,
                func.max(Answers.version).label('max_version')
            ).filter(
                Answers.journal_id == journal.id
            ).group_by(Answers.question_num).subquery()
            
            # Получаем все нужные данные одним запросом с JOIN-ами
            results = self.db.query(
                Answers,
                QuestionnaireQuestion,
                QuestionnaireStep
            ).join(
                max_versions, 
                (Answers.question_num == max_versions.c.question_num) & 
                (Answers.version == max_versions.c.max_version)
            ).join(
                QuestionnaireQuestion, Answers.question_num == QuestionnaireQuestion.question_num
            ).join(
                QuestionnaireStep, QuestionnaireQuestion.step_id == QuestionnaireStep.id
            ).filter(
                Answers.journal_id == journal.id
            ).all()
            
            # Форматируем ответы в удобный вид
            formatted_answers = {}
            for answer, question, step in results:
                step_num = step.step_num
                question_id = question.question_num  # Используем question_num вместо id
                key = f"step_{step_num}_question_{question_id}"
                
                formatted_answers[key] = {
                    "question_id": answer.question_num,
                    "value": answer.answer_value,
                    "guid": answer.answer_guid,
                    "answer_value": answer.answer_value,
                    "answer_guid": answer.answer_guid
                }
            
            log.info(f"Получены ответы пользователя одним запросом: {len(formatted_answers)} ответов")
            return formatted_answers
            
        except Exception as e:
            log.error(f"Error getting user answers: {str(e)}")
            # Fallback к старому методу если оптимизированный не сработал
            return self._get_user_answers_fallback(kaiten_card_id, kaiten_user_id)
    
    def _get_user_answers_fallback(self, kaiten_card_id: int, kaiten_user_id: int) -> Dict:
        """Fallback метод для получения ответов пользователя (старая логика)"""
        try:
            # Получаем пользователя
            user = self.db.query(Users).filter(
                Users.kaiten_user_id == kaiten_user_id
            ).first()
            
            if not user:
                return {}
                
            # Получаем журнал ответов
            journal = self.db.query(JournalAnswers).filter(
                JournalAnswers.kaiten_card_id == kaiten_card_id,
                JournalAnswers.user_id == user.id
            ).first()
            
            if not journal:
                return {}
                
            # СТАРЫЙ ПОДХОД: Множественные запросы (только для fallback)
            from sqlalchemy import func
            
            # Сначала находим максимальную версию для каждого вопроса
            max_versions = self.db.query(
                Answers.question_num,
                func.max(Answers.version).label('max_version')
            ).filter(
                Answers.journal_id == journal.id
            ).group_by(Answers.question_num).subquery()
            
            # Затем получаем ответы только с максимальными версиями
            answers = self.db.query(Answers).join(
                max_versions, 
                (Answers.question_num == max_versions.c.question_num) & 
                (Answers.version == max_versions.c.max_version)
            ).filter(
                Answers.journal_id == journal.id
            ).all()
            
            # ✅ ИСПРАВЛЕНО N+1: Предзагружаем все questions с их steps одним запросом
            from sqlalchemy.orm import joinedload
            
            question_nums = [answer.question_num for answer in answers]
            
            questions = self.db.query(QuestionnaireQuestion).options(
                joinedload(QuestionnaireQuestion.step)
            ).filter(
                QuestionnaireQuestion.question_num.in_(question_nums)
            ).all()
            
            # Создаем словарь для O(1) доступа
            questions_map = {q.question_num: q for q in questions}
            
            # Форматируем ответы в удобный вид
            formatted_answers = {}
            for answer in answers:
                question = questions_map.get(answer.question_num)
                
                if question and question.step:
                    step_num = question.step.step_num
                    question_id = question.question_num  # Используем question_num вместо id
                    key = f"step_{step_num}_question_{question_id}"
                    
                    formatted_answers[key] = {
                        "question_id": answer.question_num,
                        "value": answer.answer_value,
                        "guid": answer.answer_guid,
                        "answer_value": answer.answer_value,
                        "answer_guid": answer.answer_guid
                    }
            
            return formatted_answers
            
        except Exception as e:
            log.error(f"Error in fallback user answers: {str(e)}")
            return {}
    
    def commit(self):
        """Сохранить изменения в базе данных"""
        try:
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            log.error(f"Error committing changes: {str(e)}")
            raise e
    
    def rollback(self):
        """Откатить изменения в базе данных"""
        try:
            self.db.rollback()
        except Exception as e:
            log.error(f"Error rolling back changes: {str(e)}")
    
    def save_answers_batch_optimized(self, journal_id: int, answers_dict: Dict, user_id: int) -> Dict:
        """
        СУПЕР-ОПТИМИЗИРОВАННОЕ массовое сохранение ответов (ОДИН JSON запрос!)
        
        Args:
            journal_id: ID журнала ответов
            answers_dict: Словарь {question_id: answer_data}
            user_id: ID пользователя
            
        Returns:
            Результат операции с количеством сохраненных ответов
        """
        try:
            from sqlalchemy import text
            from psycopg2.extras import Json
            
            # Получаем журнал (используем готовую функцию)
            journal = self.db.query(JournalAnswers).filter(
                JournalAnswers.id == journal_id
            ).first()
            
            if not journal:
                raise ValueError(f"Журнал с ID {journal_id} не найден")
            
            # Фильтруем и подготавливаем ответы для JSON
            filtered_answers = []
            for question_id_str, answer_data in answers_dict.items():
                if not answer_data:
                    continue
                    
                question_id = int(question_id_str)
                
                # Извлекаем значения из answer_data
                if isinstance(answer_data, dict):
                    answer_value = answer_data.get('value', '')
                    answer_guid = answer_data.get('guid')
                else:
                    answer_value = str(answer_data)
                    answer_guid = None
                
                if answer_value:  # Сохраняем только непустые значения
                    filtered_answers.append({
                        'question_id': question_id,
                        'value': answer_value,
                        'guid': answer_guid
                    })
            
            if not filtered_answers:
                return {'success': True, 'saved_answers': 0, 'message': 'Нет ответов для сохранения'}
            
            # СУПЕР-ЗАПРОС: Массовая вставка через JSON с автоматической версионностью
            insert_query = text("""
                INSERT INTO kaitenhr.answers 
                    (journal_id, question_num, answer_value, answer_guid, user_id, version, created_at, updated_at)
                SELECT 
                    :journal_id,
                    (q.value->>'question_id')::int,
                    q.value->>'value',
                    CASE 
                        WHEN q.value->>'guid' IS NOT NULL AND q.value->>'guid' != '' AND q.value->>'guid' != 'null'
                        THEN (q.value->>'guid')::uuid 
                        ELSE NULL 
                    END,
                    :user_id,
                    COALESCE(max_versions.max_version + 1, 1),
                    NOW(),
                    NOW()
                FROM jsonb_array_elements(:answers_json) AS q
                LEFT JOIN LATERAL (
                    SELECT MAX(a.version) as max_version
                    FROM kaitenhr.answers a
                    JOIN kaitenhr.journal_answers ja ON a.journal_id = ja.id
                    WHERE ja.kaiten_card_id = :kaiten_card_id
                      AND a.question_num = (q.value->>'question_id')::int
                ) max_versions ON true
                WHERE q.value->>'value' IS NOT NULL 
                  AND q.value->>'value' != ''
            """)
            
            # Выполняем супер-запрос с JSON данными (правильно через psycopg2.Json)
            result = self.db.execute(insert_query, {
                'journal_id': journal_id,
                'user_id': user_id,
                'kaiten_card_id': journal.kaiten_card_id,
                'answers_json': Json(filtered_answers)  # Используем psycopg2.Json вместо json.dumps
            })
            
            saved_count = result.rowcount
            self.db.flush()
            
            return {
                'success': True,
                'saved_answers': saved_count,
                'message': f'Сохранено ответов: {saved_count}'
            }
            
        except Exception as e:
            self.db.rollback()
            log.error(f"Ошибка при массовом сохранении ответов: {e}")
            return {
                'success': False,
                'saved_answers': 0,
                'error': str(e)
            }

    # =================================================================
    # МЕТОДЫ ДЛЯ ПОЛУЧЕНИЯ ОТВЕТОВ (перенесены из QuestionnaireService)
    # =================================================================

    def get_latest_answers_for_card(self, kaiten_card_id: int, questionnaire_id: int) -> Dict:
        """
        Получить последние ответы для карточки через оптимизированную view.
        
        ОПТИМИЗИРОВАНО: Использует view latest_answers для получения ответов одним запросом
        вместо множественных JOIN операций.
        
        Args:
            kaiten_card_id: ID карточки в Kaiten
            questionnaire_id: ID опросника (обязательно для фильтрации)
            
        Returns:
            Словарь с ответами в формате {question_num: {value, guid, step_num}}
        """
        try:
            from sqlalchemy import text
            
            # 🚀 ОПТИМИЗИРОВАННЫЙ запрос через view с step_num и фильтром по questionnaire_id
            query = text("""
                SELECT question_num, answer_value, answer_guid, step_num
                FROM kaitenhr.latest_answers 
                WHERE kaiten_card_id = :card_id
                  AND questionnaire_id = :questionnaire_id
                ORDER BY question_num
            """)
            
            result = self.db.execute(query, {"card_id": kaiten_card_id, "questionnaire_id": questionnaire_id})
            
            answers = {}
            
            for row in result:
                question_num = row[0]
                answer_value = row[1] 
                answer_guid = row[2]
                step_num = row[3]
                
                # Только новый формат: числовой ключ с step_num внутри
                answers[question_num] = {
                    'value': answer_value,
                    'guid': answer_guid,
                    'step_num': step_num
                }
            log.info(f"📋 Получены {len(answers)} ответов для карточки {kaiten_card_id}, questionnaire_id={questionnaire_id} через view latest_answers")
            return answers
            
        except Exception as e:
            log.error(f"❌ Ошибка при получении ответов для карточки {kaiten_card_id}: {str(e)}")
            return {}
    
    def get_answers_with_max_step(self, kaiten_card_id: int, questionnaire_id: int, max_steps_count: int = None) -> tuple:
        """
        Получить ответы и максимальный шаг одним вызовом.
        
        Args:
            kaiten_card_id: ID карточки в Kaiten
            questionnaire_id: ID опросника (обязательно для фильтрации)
            max_steps_count: Максимальное количество шагов в анкете (для ограничения)
            
        Returns:
            Кортеж (answers_dict, max_answered_step)
        """
        answers = self.get_latest_answers_for_card(kaiten_card_id, questionnaire_id)
        max_step = self.calculate_max_step_from_answers(answers, max_steps_count)
        return answers, max_step

    @staticmethod
    def calculate_max_step_from_answers(answers: Dict, max_steps_count: int = None) -> int:
        """
        Вычислить максимальный номер шага из уже полученных ответов.
        
        Статическая функция для использования когда ответы уже загружены,
        чтобы не делать дополнительный запрос к базе.
        
        Args:
            answers: Словарь ответов в формате {question_num: {step_num: int, ...}}
            max_steps_count: Максимальное количество шагов в анкете (для ограничения)
            
        Returns:
            Максимальный номер шага или 0 если ответов нет
        """
        try:
            if not answers:
                return 0
                
            # Ищем максимальный step_num среди непустых ответов
            max_step = 0
            for question_num, answer_data in answers.items():
                if isinstance(answer_data, dict):
                    answer_value = answer_data.get('value')
                    step_num = answer_data.get('step_num', 0)
                    
                    # Учитываем только непустые ответы
                    if answer_value is not None and str(answer_value).strip() != '':
                        max_step = max(max_step, step_num)
            
            # Ограничиваем максимальным количеством шагов
            if max_steps_count and max_step > max_steps_count:
                max_step = max_steps_count
                
            return max_step
            
        except Exception as e:
            log.error(f"❌ Ошибка при вычислении максимального шага из ответов: {str(e)}")
            return 0

    def get_last_update_timestamp(self, kaiten_card_id: str):
        """
        Получить время последнего обновления ответов для карточки Kaiten
        
        Args:
            kaiten_card_id: ID карточки в Kaiten
            
        Returns:
            Время последнего обновления или None
        """
        try:
            from sqlalchemy import text
            
            timestamp_query = self.db.execute(text("""
                SELECT MAX(ja.updated_at) as last_updated
                FROM kaitenhr.journal_answers ja
                WHERE ja.kaiten_card_id = :card_id
            """), {"card_id": kaiten_card_id})
            
            timestamp_result = timestamp_query.fetchone()
            return timestamp_result[0] if timestamp_result and timestamp_result[0] else None
            
        except Exception as e:
            log.error(f"❌ Ошибка при получении времени обновления для карточки {kaiten_card_id}: {str(e)}")
            return None
    
    def format_answers_as_markdown(self, answers_dict: Dict[str, any], questionnaire_id: int, board_id: int = None) -> str:
        """
        Форматировать ответы анкеты в markdown-таблицу для описания карточки Kaiten
        
        Использует кэш для получения структуры вопросов (быстро, без запросов к БД)
        
        Формат таблицы:
        | № | Вопрос | Ответ |
        |---|--------|-------|
        | 1.1 | ФИО | Иванов Иван |
        | 2.1 | Пол | Мужской |
        
        Args:
            answers_dict: Словарь ответов из request (question_num -> value или {value, guid})
            questionnaire_id: ID анкеты
            board_id: ID доски (опционально, для получения из кэша)
            
        Returns:
            Строка с markdown-таблицей
        """
        try:
            if not answers_dict:
                log.warning(f"Пустой словарь ответов для questionnaire={questionnaire_id}")
                return ""
            
            # Пытаемся получить структуру из кэша (быстро!)
            questionnaire_data = None
            if board_id:
                try:
                    from services.data_cache_service import data_cache
                    import asyncio
                    
                    # Проверяем, запущен ли уже event loop
                    try:
                        loop = asyncio.get_running_loop()
                        # Если loop уже запущен (FastAPI), создаем task
                        import concurrent.futures
                        with concurrent.futures.ThreadPoolExecutor() as pool:
                            questionnaire_data = pool.submit(
                                lambda: asyncio.run(data_cache.get_questionnaire_data(board_id, questionnaire_id))
                            ).result(timeout=5)
                    except RuntimeError:
                        # Нет запущенного loop, можем использовать asyncio.run
                        questionnaire_data = asyncio.run(
                            data_cache.get_questionnaire_data(board_id, questionnaire_id)
                        )
                    
                    if questionnaire_data:
                        log.info(f"✅ Структура анкеты {questionnaire_id} получена из кэша")
                except Exception as e:
                    log.warning(f"⚠️ Не удалось получить из кэша: {e}, fallback на БД")
            
            # Если кэш не сработал, запрашиваем из БД
            if not questionnaire_data:
                log.info(f"📊 Получаем структуру анкеты {questionnaire_id} из БД")
                from sqlalchemy import text
                
                query = text("""
                    SELECT
                        qs.step_num,
                        qq.question_num,
                        qq.text as question_text
                    FROM kaitenhr.questionnaire_questions qq
                    JOIN kaitenhr.questionnaire_steps qs ON qq.step_id = qs.id
                    WHERE qs.questionnaire_id = :questionnaire_id
                    ORDER BY qs.step_num, qq.question_num
                """)
                
                result = self.db.execute(query, {"questionnaire_id": questionnaire_id})
                
                # Формируем структуру вопросов из БД
                questions_map = {}
                for row in result:
                    questions_map[row.question_num] = {
                        'step_num': row.step_num,
                        'text': row.question_text
                    }
            else:
                # Формируем структуру вопросов из кэша
                questions_map = {}
                steps_list = questionnaire_data.get('steps', [])
                
                for step in steps_list:
                    # ИСПРАВЛЕНО: В кэше поле называется 'step_num', не 'step'!
                    step_num = step.get('step_num')
                    for question in step.get('questions', []):
                        # ИСПРАВЛЕНО: используем questionNumber вместо id
                        question_num = question.get('questionNumber')
                        if question_num:
                            questions_map[question_num] = {
                                'step_num': step_num,
                                'text': question.get('text', 'Вопрос'),
                                'type': question.get('type', 'string')
                            }
            
            # Формируем таблицу с примечанием и жирными заголовками
            rows = []
            rows.append("> *Ручные изменения в описании карточки не допускаются*")
            rows.append("")  # Пустая строка между примечанием и таблицей
            rows.append("| **№** | **Вопрос** | **Ответ** |")
            rows.append("|-------|------------|-----------|")
            
            # Сортируем вопросы по номеру для правильного порядка
            sorted_questions = sorted(questions_map.items(), key=lambda x: x[0])
            row_index = 0  # Порядковый номер строки в таблице (1, 2, 3...)

            for question_num, question_info in sorted_questions:
                # Проверяем, есть ли ответ на этот вопрос
                question_key = str(question_num)
                if question_key not in answers_dict:
                    continue  # Пропускаем вопросы без ответов
                
                # Получаем значение ответа
                answer_data = answers_dict[question_key]
                if isinstance(answer_data, dict):
                    answer_value = answer_data.get('value', '')
                else:
                    answer_value = str(answer_data) if answer_data else ''
                
                # Пропускаем пустые ответы
                if not answer_value or not answer_value.strip():
                    continue
                
                # Преобразуем boolean значения в Да/Нет
                question_type = question_info.get('type', 'string')
                if question_type == 'boolean':
                    if answer_value.lower() == 'true' or answer_value == '1':
                        answer_value = 'Да'
                    elif answer_value.lower() == 'false' or answer_value == '0':
                        answer_value = 'Нет'
                
                question_text = question_info['text'] or "Вопрос"
                
                # Экранируем специальные символы markdown
                question_text = question_text.replace("|", "\\|").replace("\n", " ")
                answer_value = answer_value.replace("|", "\\|").replace("\n", " ")
                
                row_index += 1
                question_label = str(row_index)  # Порядковый номер строки (1, 2, 3...)
                
                rows.append(f"| {question_label} | {question_text} | {answer_value} |")
            
            # Если нет ответов, возвращаем пустую строку
            if len(rows) <= 2:
                log.warning(f"Нет заполненных ответов для форматирования (questionnaire={questionnaire_id})")
                return ""
            
            markdown_table = "\n".join(rows) + "\n\n"
            log.info(f"✅ Сформирована markdown-таблица с {len(rows) - 2} ответами для questionnaire {questionnaire_id}")
            log.info(f"📋 Первые 3 строки таблицы:\n{chr(10).join(rows[:5])}")
            
            return markdown_table
            
        except Exception as e:
            log.error(f"❌ Ошибка форматирования ответов в markdown для questionnaire {questionnaire_id}: {str(e)}")
            log.error("Traceback:", exc_info=True)
            return ""
