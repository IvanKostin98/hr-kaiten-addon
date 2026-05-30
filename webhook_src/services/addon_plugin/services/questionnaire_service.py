"""
Service for questionnaire management
"""
import json
from typing import List, Dict, Optional, Union, Any
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import text, func
from datetime import datetime
from models.database import (
    Questionnaire, QuestionnaireStep, QuestionnaireQuestion, QuestionnaireListValues
)
from models.queries import QuestionnaireQueries, QuestionnaireStepQueries, QuestionnaireQuestionQueries
from .data_cache_service import data_cache
from core.logging_config import get_logger

log = get_logger(__name__)

class QuestionnaireService:
    """
    Сервис для работы с анкетами с поддержкой версий и динамических справочников
    
    Uses Dependency Injection for database session management.
    """
    
    def __init__(self, db: Session):
        """
        Initialize service with database session
        
        Args:
            db: SQLAlchemy session (injected via FastAPI Depends)
        """
        self.db = db
    
    def get_questionnaire_by_name(self, name: str, include_inactive: bool = False) -> Optional[Questionnaire]:
        """
        Получить анкету по имени
        
        Args:
            name: Название анкеты
            include_inactive: Включать неактивные анкеты в поиск
            
        Returns:
            Объект анкеты или None если не найдена
        """
        return QuestionnaireQueries.get_by_name(self.db, name, include_inactive)
    
    def get_questionnaire_by_id(self, questionnaire_id: int, include_inactive: bool = False) -> Optional[Questionnaire]:
        """
        Получить анкету по ID
        
        Args:
            questionnaire_id: ID анкеты
            include_inactive: Включать неактивные анкеты в поиск
            
        Returns:
            Объект анкеты или None если не найдена
        """
        questionnaire = QuestionnaireQueries.get_by_id(self.db, questionnaire_id)
        if questionnaire and not include_inactive and not questionnaire.is_active:
            return None
        return questionnaire

    def get_validation_rules_for_questionnaire(self, questionnaire_id: int) -> Dict[str, Dict[str, Any]]:
        """
        Получить правила валидации по вопросам анкеты для проверки ответов перед сохранением.
        Возвращает: { question_num_str: { "required": bool, "pattern": str|None, "message": str } }
        """
        from sqlalchemy.orm import joinedload

        query = self.db.query(Questionnaire).options(
            joinedload(Questionnaire.steps).joinedload(QuestionnaireStep.questions)
        ).filter(Questionnaire.id == questionnaire_id)
        questionnaire = query.first()
        if not questionnaire:
            return {}

        rules: Dict[str, Dict[str, Any]] = {}
        for step in sorted(questionnaire.steps, key=lambda x: x.step_num):
            for question in sorted(step.questions, key=lambda x: x.question_num):
                qnum_str = str(question.question_num)
                message = f'Неверный формат для поля "{question.text}"'
                rules[qnum_str] = {
                    "required": bool(question.required),
                    "pattern": question.validation if question.validation else None,
                    "message": message,
                }
        return rules

    def upload_questionnaire(self, questionnaire_data: Union[List, Dict], name: str, overwrite: bool = False) -> Dict:
        """
        Загрузить анкету из JSON в базу данных с поддержкой версий
        
        Args:
            questionnaire_data: Данные анкеты из JSON (новый или старый формат)
            name: Название анкеты
            overwrite: Создать новую версию существующей анкеты
            
        Returns:
            Dict с результатом операции
        """
        # Проверяем, существует ли активная анкета с таким именем
        existing = self.get_questionnaire_by_name(name)
        
        if existing and not overwrite:
            # Если анкета существует и не разрешено создавать новую версию, возвращаем ошибку
            return {"success": False, "exists": True, "questionnaire_id": existing.id}
        
        try:
            if existing and overwrite:
                # ПРАВИЛЬНАЯ ЛОГИКА: деактивируем старые версии, создаем новую версию с новыми ID
                first_version_id = existing.first_version_id or existing.id
                
                # Находим максимальную версию для данной анкеты
                max_version = self.db.query(func.max(Questionnaire.version_num)).filter(
                    Questionnaire.first_version_id == first_version_id
                ).scalar() or existing.version_num
                
                # Деактивируем только текущую активную анкету (чтобы новая стала единственной активной)
                existing.is_active = False
                
                # Создаем новую версию с увеличенным номером версии
                new_version = max_version + 1
                
                questionnaire = Questionnaire(
                    name=name,
                    description=questionnaire_data.get('description', '') if isinstance(questionnaire_data, dict) else '',
                    is_active=True,
                    version_num=new_version,
                    first_version_id=first_version_id
                )
                
                message = f"Создана новая версия анкеты '{name}' (v{new_version})"
            else:
                # Создаем новую анкету (первая версия)
                questionnaire = Questionnaire(
                    name=name,
                    description=questionnaire_data.get('description', '') if isinstance(questionnaire_data, dict) else '',
                    is_active=True,
                    version_num=1,
                    first_version_id=None  # Будет установлен после получения ID
                )
                
                message = f"Анкета '{name}' успешно создана (v1)"
            
            self.db.add(questionnaire)
            self.db.flush()  # Получаем ID
            
            # Устанавливаем first_version_id равным собственному ID для первой версии
            if not existing:
                questionnaire.first_version_id = questionnaire.id
            
            # Группируем вопросы по шагам
            steps_dict = {}
            
            # JSON формат - объект со steps
            for step_data in questionnaire_data.get('steps', []):
                step_num = step_data.get('step')
                if not step_num:
                    raise ValueError("Step must have 'step' field")
                
                questions_list = step_data.get('questions', [])
                
                steps_dict[step_num] = {
                    'questions': questions_list,
                    'skipping': step_data.get('skipping')
                }
            
            # Создаем шаги
            for step_num, step_info in steps_dict.items():
                # Получаем вопросы и настройки пропуска
                if isinstance(step_info, list):
                    # Старая логика для массива вопросов
                    questions = step_info
                    skipping = None
                else:
                    # Новая логика с настройками пропуска
                    questions = step_info['questions']
                    skipping = step_info.get('skipping')
                
                # Генерируем название шага из названий вопросов
                if isinstance(questionnaire_data, list):
                    # Новый формат - берем text из вопросов
                    question_titles = [q['text'] for q in questions]
                else:
                    # Старый формат
                    question_titles = [q['text'] for q in questions]
                
                step_title = " / ".join(question_titles) if question_titles else f"Шаг {step_num}"
                
                # Создаем шаг с настройками пропуска
                step = QuestionnaireStep(
                    questionnaire_id=questionnaire.id,
                    step_num=step_num,
                    title=step_title,
                    description="",
                    skip_filter_question_num=skipping.get('filter_question_num') if skipping else None,
                    skip_filter_question_values=skipping.get('filter_question_values') if skipping else None
                )
                self.db.add(step)
                self.db.flush()
                
                # Создаем вопросы
                for question_data in questions:
                    question_num = question_data.get('questionNumber')
                    if not question_num:
                        raise ValueError(f"questionNumber отсутствует в вопросе: {question_data['text']}")
                    
                    # Автоматически определяем source_type для manual_input полей
                    source = question_data.get('source')
                    source_type = question_data.get('source_type')
                    
                    if source == 'manual_input' and not source_type:
                        source_type = 'MANUAL'
                    elif source_type is None and source != 'manual_input':
                        source_type = 'SQL'
                    
                    # Обрабатываем зависимости из формата dependsOn
                    # ВАЖНО: dependsOn.questionId в старом формате - это database ID,
                    # но при загрузке из JSON мы должны интерпретировать это как questionNumber
                    depended_at_question_num = None
                    if 'dependsOn' in question_data:
                        depends_on = question_data['dependsOn']
                        if isinstance(depends_on, dict) and 'questionId' in depends_on:
                            # Интерпретируем questionId как questionNumber для загрузки из JSON
                            depended_at_question_num = depends_on['questionId']
                    
                    question = QuestionnaireQuestion(
                        question_num=question_num,
                        questionnaire_id=questionnaire.id,
                        step_id=step.id,
                        text=question_data['text'],
                        type=question_data['type'],
                        source=source,
                        source_type=source_type,
                        sql_query=question_data.get('sql_query'),
                        required=question_data.get('required', False),
                        validation=question_data.get('validation'),
                        depended_at_question_num=depended_at_question_num
                    )
                    
                    self.db.add(question)
                    self.db.flush()
                    
                    # Сохраняем оригинальную зависимость для второго прохода уже не нужно
                    # if hasattr(question, '_original_depended_at_id'):
                    #     pass  # уже есть
                    # else:
                    #     question._original_depended_at_id = question_data.get('depended_at_id')
                    
                    # Добавляем статические значения если есть
                    if 'list_values' in question_data:
                        for list_value in question_data['list_values']:
                            value_obj = QuestionnaireListValues(
                                question_id=question.id,
                                value=list_value['value'],
                                sort_order=list_value.get('sort_order', 0)
                            )
                            self.db.add(value_obj)
            
            # Зависимости уже установлены напрямую через question_id
            self.db.commit()
            
            return {
                "success": True, 
                "questionnaire_id": questionnaire.id,
                "version": questionnaire.version_num,
                "message": message
            }
            
        except Exception as e:
            self.db.rollback()
            log.error(f"Ошибка при сохранении анкеты: {str(e)}")
            return {"success": False, "error": str(e)}
    
    def delete_questionnaire(self, questionnaire_id: int) -> bool:
        """
        Удалить анкету (деактивировать)
        
        Args:
            questionnaire_id: ID анкеты для удаления
            
        Returns:
            bool: True если анкета успешно удалена, False в случае ошибки
        """
        try:
            # Находим анкету
            questionnaire = self.db.query(Questionnaire).filter(
                Questionnaire.id == questionnaire_id
            ).first()
            
            if not questionnaire:
                log.warning(f"Анкета с ID {questionnaire_id} не найдена")
                return False
            
            # Деактивируем анкету (мягкое удаление)
            questionnaire.is_active = False
            
            # Также деактивируем все связанные версии (если есть)
            if questionnaire.first_version_id:
                all_versions = self.db.query(Questionnaire).filter(
                    Questionnaire.first_version_id == questionnaire.first_version_id
                ).all()
                for version in all_versions:
                    version.is_active = False
            
            self.db.commit()
            log.info(f"Анкета с ID {questionnaire_id} успешно деактивирована")
            return True
            
        except Exception as e:
            self.db.rollback()
            log.error(f"Ошибка при удалении анкеты {questionnaire_id}: {str(e)}")
            return False
    
    def get_questionnaires(self) -> List[Dict]:
        """Получить список всех активных анкет"""
        try:
            questionnaires = self.db.query(Questionnaire).filter(
                Questionnaire.is_active == True
            ).all()
            
            if not questionnaires:
                return []
            
            return [
                {
                    'id': q.id,
                    'name': q.name,
                    'description': q.description or '',
                    'version_num': q.version_num,
                    'first_version_id': q.first_version_id,
                    'created_at': q.created_at.isoformat() if q.created_at else None,
                    'updated_at': q.updated_at.isoformat() if q.updated_at else None,
                    'steps_count': len(q.steps) if q.steps else 0
                }
                for q in questionnaires
            ]
        except Exception as e:
            log.error(f"Ошибка получения списка анкет: {e}")
            raise Exception(f"Не удалось получить список анкет: {str(e)}")

    def get_questionnaire_json(self, questionnaire_id: int) -> Dict:
        """
        Получить анкету в формате JSON для скачивания
        
        Args:
            questionnaire_id: ID анкеты
            
        Returns:
            Данные анкеты в формате JSON
        """
        from sqlalchemy.orm import joinedload
        
        # Используем eager loading для избежания N+1 запросов
        questionnaire = self.db.query(Questionnaire).options(
            joinedload(Questionnaire.steps).joinedload(QuestionnaireStep.questions).joinedload(QuestionnaireQuestion.list_values)
        ).filter(
            Questionnaire.id == questionnaire_id
        ).first()
        
        if not questionnaire:
            raise ValueError(f"Questionnaire with id {questionnaire_id} not found")
        
        steps_data = []
        for step in sorted(questionnaire.steps, key=lambda x: x.step_num):
            questions_data = []
            for question in sorted(step.questions, key=lambda x: x.question_num):
                question_data = {
                    'questionNumber': question.question_num,
                    'text': question.text,
                    'type': question.type,
                    'required': question.required
                }
                
                if question.source:
                    question_data['source'] = question.source
                if question.source_type:
                    question_data['source_type'] = question.source_type
                if question.sql_query:
                    question_data['sql_query'] = question.sql_query
                if question.validation:
                    question_data['validation'] = question.validation
                
                # Добавляем зависимости в формате dependsOn
                if question.depended_at_question_num:
                    question_data['dependsOn'] = {
                        'questionId': question.depended_at_question_num,
                        'expectedValue': None
                    }
                
                # Добавляем list_values для STATIC вопросов
                if question.list_values:
                    question_data['list_values'] = [
                        {
                            'value': lv.value,
                            'sort_order': lv.sort_order
                        }
                        for lv in sorted(question.list_values, key=lambda x: x.sort_order)
                    ]
                
                questions_data.append(question_data)
            
            step_data = {
                'step': step.step_num,
                'questions': questions_data,
                'title': step.title
            }
            
            steps_data.append(step_data)
        
        return {
            'version': questionnaire.version_num,
            'description': questionnaire.description or '',
            'steps': steps_data
        }
    
    def get_questionnaire_versions(self, name: str) -> List[Dict]:
        """
        Получить все версии анкеты по имени
        
        Args:
            name: Название анкеты
            
        Returns:
            Список всех версий анкеты
        """
        questionnaires = self.db.query(Questionnaire).filter(
            Questionnaire.name == name
        ).order_by(Questionnaire.version_num.desc()).all()
        
        return [
            {
                'id': q.id,
                'name': q.name,
                'version_num': q.version_num,
                'is_active': q.is_active,
                'created_at': q.created_at.isoformat(),
                'updated_at': q.updated_at.isoformat()
            }
            for q in questionnaires
        ]

    def validate_questionnaire_json(self, data) -> tuple[bool, str]:
        """
        Проверить корректность JSON анкеты
        
        Args:
            data: Данные анкеты
            
        Returns:
            (is_valid, error_message)
        """
        try:
            if 'steps' not in data:
                return False, "Missing 'steps' field"
            
            if not isinstance(data['steps'], list):
                return False, "'steps' must be an array"
            
            if len(data['steps']) == 0:
                return False, "At least one step is required"
            
            # Проверяем каждый шаг
            for i, step in enumerate(data['steps']):
                if 'step' not in step:
                    return False, f"Step {i}: missing 'step' field"
                
                if 'questions' not in step:
                    return False, f"Step {i}: missing 'questions' field"
                
                if not isinstance(step['questions'], list):
                    return False, f"Step {i}: 'questions' must be an array"
                
                # Проверяем каждый вопрос
                for j, question in enumerate(step['questions']):
                    required_fields = ['questionNumber', 'text', 'type']
                    
                    for field in required_fields:
                        if field not in question:
                            return False, f"Step {i}, Question {j}: missing '{field}' field"
                    
                    # Проверяем тип вопроса
                    valid_types = ['string', 'numeric', 'date', 'boolean', 'select', 'multiselect']
                    if question['type'] not in valid_types:
                        return False, f"Step {i}, Question {j}: invalid type '{question['type']}'"
            
            return True, "Valid questionnaire"
            
        except Exception as e:
            return False, f"JSON validation error: {str(e)}"
    
    def get_all_question_options(self, questionnaire_id: int) -> Dict:
        """
        Получить все варианты ответов для всех вопросов анкеты
        Оптимизированная версия для работы с LocalStorage
        
        Args:
            questionnaire_id: ID анкеты
            
        Returns:
            Словарь с вариантами ответов для каждого вопроса
        """
        try:
            from sqlalchemy.orm import joinedload
            from models.database import ReferenceData, ReferenceSource
            from .question_values_service import QuestionValuesService
            
            # Получаем все вопросы анкеты с их вариантами
            questionnaire = self.db.query(Questionnaire).options(
                joinedload(Questionnaire.steps).joinedload(QuestionnaireStep.questions)
            ).filter(Questionnaire.id == questionnaire_id).first()
            
            # Загружаем статические значения
            values_service = QuestionValuesService(self.db)
            static_values = values_service.get_static_values_data()
            
            # Создаем индекс статических значений по question_num
            static_values_map = {}
            for value in static_values:
                question_num = value.get('question_num')
                if question_num not in static_values_map:
                    static_values_map[question_num] = []
                static_values_map[question_num].append(value)
            
            if not questionnaire:
                log.error(f"Анкета с ID {questionnaire_id} не найдена")
                return {}
            
            result = {
                "static_lists": {},  # Статические списки (question_list_values)
                "reference_data": {},  # Справочные данные (reference_data)
                "dependencies": {}  # Карта зависимостей вопросов
            }
            
            # Собираем все источники справочных данных, которые используются в анкете
            reference_sources = set()
            
            for step in questionnaire.steps:
                for question in step.questions:
                    # Статические списки из question_list_values
                    if question.question_num in static_values_map:
                        static_options = []
                        for value in static_values_map[question.question_num]:
                            static_options.append({
                                "id": question.question_num,  # Используем question_num как ID
                                "value": value['value'],
                                "guid": value.get('guid'),
                                "sort_order": value.get('sort_order', 0)
                            })
                        
                        # Сортируем по sort_order
                        static_options.sort(key=lambda x: x["sort_order"])
                        result["static_lists"][question.question_num] = static_options
                    
                    # Справочные данные из reference_data
                    if question.source and question.source != "TODO: ЗАПОЛНИ МЕНЯ!":
                        reference_sources.add(question.source)
                    
                    # Зависимости вопросов
                    if question.depended_at_id:
                        result["dependencies"][question.id] = question.depended_at_id
            
            # Получаем все справочные данные одним запросом
            if reference_sources:
                reference_data = self.db.query(ReferenceData).join(
                    ReferenceSource
                ).filter(
                    ReferenceSource.source_code.in_(reference_sources),
                    ReferenceData.is_active == True
                ).order_by(ReferenceData.source_id, ReferenceData.id).all()
                
                # Группируем по источникам
                for ref_item in reference_data:
                    source_code = ref_item.source.source_code
                    if source_code not in result["reference_data"]:
                        result["reference_data"][source_code] = []
                    
                    result["reference_data"][source_code].append({
                        "id": ref_item.id,
                        "value": ref_item.display_text,
                        "guid": ref_item.value,  # В reference_data value это GUID
                        "filter_data": ref_item.filter_data or {}
                    })
            
            # Создаем карту вопрос -> источник данных для быстрого доступа
            question_sources = {}
            for step in questionnaire.steps:
                for question in step.questions:
                    if question.source and question.source != "TODO: ЗАПОЛНИ МЕНЯ!":
                        question_sources[question.id] = question.source
            
            result["question_sources"] = question_sources
            
            log.info(f"Загружены варианты для {len(result['static_lists'])} статических списков и {len(result['reference_data'])} справочников")
            return result
            
        except Exception as e:
            log.error(f"Ошибка при получении вариантов ответов для анкеты {questionnaire_id}: {str(e)}")
            return {}

    def filter_options_by_dependency(self, source_code: str, filter_value: str, all_options: Dict) -> List[Dict]:
        """
        Фильтровать варианты ответов по зависимости
        
        Args:
            source_code: Код источника данных
            filter_value: Значение для фильтрации
            all_options: Все варианты ответов из get_all_question_options
            
        Returns:
            Отфильтрованный список вариантов
        """
        try:
            if source_code not in all_options.get("reference_data", {}):
                return []
            
            all_items = all_options["reference_data"][source_code]
            filtered_items = []
            
            for item in all_items:
                filter_data = item.get("filter_data", {})
                # Если нет фильтра или фильтр соответствует значению
                if not filter_data or filter_data.get("parent_value") == filter_value:
                    filtered_items.append(item)
            
            return filtered_items
            
        except Exception as e:
            log.error(f"Ошибка при фильтрации вариантов {source_code} по {filter_value}: {str(e)}")
            return []
    

    
    async def get_complete_bundle(self, questionnaire_id: int, board_id: int, allow_inactive: bool = False) -> Dict:
        """
        Получить полный bundle анкеты включая:
        - Структуру анкеты (steps, questions) 
        - Справочные данные (options) для конкретного board_id
        - Правила обязательности
        - Условия пропусков и зависимости
        - Правила валидации
        
        ОПТИМИЗИРОВАНО: Использует кэш для быстрого доступа к данным
        
        Args:
            questionnaire_id: ID анкеты
            board_id: ID доски для получения корректных справочников
            allow_inactive: Разрешить загрузку неактивных опросников (для старых ответов)
            
        Returns:
            Полный bundle данных анкеты
        """
        log.info(f"get_complete_bundle ЗАПУЩЕН: questionnaire_id={questionnaire_id}, board_id={board_id}, allow_inactive={allow_inactive}")
        
        try:
            # ПОПЫТКА 1: Получаем данные из кэша
            log.info(f"DEBUG 1: Проверяем кэш для questionnaire_id={questionnaire_id}, board_id={board_id}")
            cached_data = await data_cache.get_questionnaire_data(board_id, questionnaire_id)
            
            # DEBUG: анализ содержимого кэша (breakpoint removed)
            
            if cached_data and 'preloaded_options' in cached_data and cached_data['preloaded_options']:
                log.info(f"Bundle для анкеты {questionnaire_id}/доски {board_id} получен из кэша")
                log.info(f"DEBUG 1.2: preloaded_options в кэше: {len(cached_data['preloaded_options'])} ключей")
                return cached_data
            
            # ПОПЫТКА 2: Если в кэше нет или данные неполные - генерируем из БД
            if cached_data:
                log.warning(f"DEBUG 1.3: Данные в кэше неполные (нет preloaded_options). Генерируем из БД...")
            else:
                log.warning(f"DEBUG 1.3: Данных в кэше нет. Генерируем из БД...")
            
            # Генерируем полные данные из БД
            complete_bundle = await self._generate_complete_bundle_from_db(questionnaire_id, board_id, allow_inactive)
            
            # DEBUG: проверка перед сохранением в кэш (breakpoint removed)
            
            if complete_bundle and 'error' not in complete_bundle:
                # Сохраняем в кэш для следующих запросов
                log.info(f"Сохраняем данные в кэш: board_id={board_id}, questionnaire_id={questionnaire_id}")
                await data_cache.set_questionnaire_data(board_id, questionnaire_id, complete_bundle)
                log.info(f"Полные данные анкеты {questionnaire_id}/доски {board_id} сохранены в кэш")
                return complete_bundle
            else:
                log.error(f"Ошибка генерации bundle: {complete_bundle}")
                return complete_bundle  # Возвращаем ошибку если не удалось сгенерировать
            
        except Exception as e:
            log.error(f"Ошибка создания complete bundle для анкеты {questionnaire_id}, board_id {board_id}: {e}")
            return {'error': str(e)}

    async def _generate_complete_bundle_from_db(self, questionnaire_id: int, board_id: int, allow_inactive: bool = False) -> Dict:
        """
        Генерирует полные данные анкеты из БД включая preloaded_options.
        Вынесено в отдельный метод для переиспользования из кэша и напрямую.
        
        Args:
            questionnaire_id: ID анкеты
            board_id: ID доски
            allow_inactive: Разрешить загрузку неактивных опросников
        """
        log.warning(f"Генерируем данные из БД для анкеты {questionnaire_id}/доски {board_id} (allow_inactive={allow_inactive})")
        
        try:
            from sqlalchemy.orm import joinedload
            from services.question_values_service import QuestionValuesService
            from services.board_settings_service import BoardSettingsService
            
            # Проверяем что анкета действительно настроена для данного board_id
            board_service = BoardSettingsService(self.db)
            configured_questionnaire_id = board_service.get_questionnaire_for_board(board_id)
            
            if configured_questionnaire_id != questionnaire_id:
                log.warning(f"Запрошенная анкета {questionnaire_id} не совпадает с настроенной {configured_questionnaire_id} для board_id {board_id}")
                # Но продолжаем выполнение - возможно это специальный случай
            
            # Получаем анкету с полной структурой одним запросом
            query = self.db.query(Questionnaire).options(
                joinedload(Questionnaire.steps).joinedload(QuestionnaireStep.questions)
            ).filter(Questionnaire.id == questionnaire_id)
            
            # Добавляем фильтр по активности только если не разрешены неактивные
            if not allow_inactive:
                query = query.filter(Questionnaire.is_active == True)
            
            questionnaire = query.first()
            
            if not questionnaire:
                return {
                    'error': f'Анкета с ID {questionnaire_id} не найдена или неактивна'
                }
            
            # Получаем справочные данные для конкретного board_id
            values_service = QuestionValuesService(self.db)
            board_values = values_service.get_question_values_for_board(board_id)
            
            # ОТЛАДКА: Логируем что получили из QuestionValuesService
            log.info(f"DEBUG (DB): board_values получены для board_id={board_id}")
            log.info(f"DEBUG (DB): board_values keys: {list(board_values.keys()) if board_values else 'None'}")
            if board_values:
                sql_sources = board_values.get('sql_sources', [])
                static_values = board_values.get('static_values', [])
                log.info(f"DEBUG (DB): sql_sources count: {len(sql_sources)}")
                log.info(f"DEBUG (DB): static_values count: {len(static_values)}")
                
                # Детализируем SQL sources
                if sql_sources:
                    for i, source in enumerate(sql_sources[:3]):  # Первые 3 источника
                        source_name = source.get('source', 'unknown')
                        values_count = len(source.get('values', []))
                        log.info(f"DEBUG (DB): sql_source[{i}]: '{source_name}' = {values_count} values")
            else:
                log.error("DEBUG (DB): board_values пустой или None!")
            
            steps_data = []
            validation_rules = {'field_rules': {}, 'global_rules': []}
            dependencies = {'question_dependencies': {}, 'step_dependencies': {}}
            
            for step in sorted(questionnaire.steps, key=lambda x: x.step_num):
                questions_data = []
                step_conditions = {'skip_conditions': [], 'access_conditions': []}
                
                for question in sorted(step.questions, key=lambda x: x.question_num):
                    question_data = {
                        'id': question.id,  # Database ID
                        'questionNumber': question.question_num,  # Business key для фронтенда
                        'text': question.text,
                        'type': question.type,
                        'required': question.required,
                        'validation': question.validation or '',
                        'source': question.source or '',
                        'source_type': question.source_type or '',
                        'dependencies': [],
                        'conditions': {
                            'skip_if': None,
                            'show_if': None
                        }
                    }
                    
                    # Добавляем зависимости
                    if question.depended_at_question_num:
                        question_data['dependencies'].append({
                            'depends_on_question_id': question.depended_at_question_num,
                            'condition_type': 'show_if_equals',  # тип условия
                            'expected_value': None  # будет заполнено из настроек
                        })
                        
                        dependencies['question_dependencies'][question.question_num] = {
                            'depends_on': question.depended_at_question_num,
                            'condition': 'show_if_equals'
                        }
                    
                    # Добавляем правила валидации
                    if question.validation:
                        validation_rules['field_rules'][question.question_num] = {
                            'pattern': question.validation,
                            'message': f'Неверный формат для поля "{question.text}"'
                        }
                    
                    # Проверяем пропуски на уровне шага (из QuestionnaireStep)
                    if step.skip_filter_question_num and step.skip_filter_question_values:
                        # Десериализуем JSON если это строка
                        filter_values = step.skip_filter_question_values
                        if isinstance(filter_values, str):
                            try:
                                filter_values = json.loads(filter_values)
                            except json.JSONDecodeError:
                                filter_values = []
                        
                        if filter_values:  # Проверяем что массив не пустой
                            step_conditions['skip_conditions'].append({
                                'question_id': step.skip_filter_question_num,
                                'operator': 'in',
                                'expected_values': filter_values
                            })
                    
                    questions_data.append(question_data)
                
                step_data = {
                    'step_num': step.step_num,
                    'title': step.title or f'Шаг {step.step_num}',
                    'description': step.description or '',
                    'questions': questions_data,
                    'conditions': step_conditions
                }
                
                steps_data.append(step_data)
            
            # Формируем preloaded_options для board_id
            log.info(f"DEBUG 3 (DB): Начинаем формирование preloaded_options")
            preloaded_options = self._get_preloaded_options_for_board(questionnaire, board_values)

            # ОТЛАДКА: Логируем результат формирования preloaded_options
            log.info(f"DEBUG 4 (DB): preloaded_options сформированы")
            log.info(f"DEBUG 4.1 (DB): preloaded_options тип: {type(preloaded_options)}")
            log.info(f"DEBUG 4.2 (DB): preloaded_options keys: {list(preloaded_options.keys()) if isinstance(preloaded_options, dict) else 'НЕ DICT!'}")
            log.info(f"DEBUG 4.3 (DB): preloaded_options размер: {len(preloaded_options) if isinstance(preloaded_options, dict) else 'НЕ DICT!'}")

            # Подробности по первым нескольким опциям
            if isinstance(preloaded_options, dict) and preloaded_options:
                for key in list(preloaded_options.keys())[:3]:
                    options = preloaded_options[key]
                    log.info(f"DEBUG 4.4 (DB): '{key}' = {len(options)} options")
                    if options and len(options) > 0:
                        first_option = options[0]
                        log.info(f"DEBUG 4.5 (DB): first option example: {first_option}")

            if not preloaded_options:
                log.error("DEBUG 4.6 (DB): preloaded_options пустой! Проверьте _get_preloaded_options_for_board")
            
            # Формируем итоговый complete bundle
            complete_bundle = {
                'questionnaire': {
                    'id': questionnaire.id,
                    'name': questionnaire.name,
                    'version': questionnaire.version_num,
                    'description': questionnaire.description
                },
                'steps': steps_data,
                'preloaded_options': preloaded_options,
                'validation_rules': validation_rules,
                'dependencies': dependencies,
                'meta': {
                    'bundle_timestamp': datetime.utcnow().isoformat(),
                    'board_id': board_id,
                    'total_questions': sum(len(step['questions']) for step in steps_data),
                    'total_steps': len(steps_data),
                    'estimated_time': f'{len(steps_data) * 2} минут'
                }
            }

            log.info(f"Создан complete bundle из БД для анкеты {questionnaire_id}, board_id {board_id}: {len(steps_data)} шагов, {complete_bundle['meta']['total_questions']} вопросов")

            return complete_bundle
            
        except Exception as e:
            log.error(f"Ошибка создания complete bundle из БД для анкеты {questionnaire_id}, board_id {board_id}: {e}")
            return {'error': str(e)}

    
    
    def _get_preloaded_options_for_board(self, questionnaire: Questionnaire, board_values: Dict) -> Dict[str, List[Dict]]:
        """
        Формирует preloaded_options для конкретной доски
        
        Args:
            questionnaire: Объект анкеты
            board_values: Данные из QuestionValuesService для board_id
            
        Returns:
            Словарь с опциями для всех select полей
        """
        log.info(f"_get_preloaded_options_for_board ЗАПУЩЕН")
        log.info(f"DEBUG: questionnaire есть: {questionnaire is not None}")
        log.info(f"DEBUG: board_values есть: {board_values is not None}")
        if board_values:
            log.info(f"DEBUG: board_values ключи: {list(board_values.keys())}")
            log.info(f"DEBUG: board_values типы: {[(k, type(v)) for k, v in board_values.items()]}")
        else:
            log.error("ERROR: board_values пустой или None!")

        preloaded_options = {}

        # Обрабатываем статические значения
        static_values = board_values.get('static_values', []) if board_values else []
        log.info(f"DEBUG: static_values найдено {len(static_values)} записей")
        static_by_question = {}
        for item in static_values:
            question_num = item.get('question_num')  # ИСПРАВЛЕНО: используем question_num
            if question_num is None:
                continue
            if question_num not in static_by_question:
                static_by_question[question_num] = []
            static_by_question[question_num].append({
                'value': item.get('value'),
                'guid': item.get('guid'),
                'sort_order': item.get('sort_order', 0)
            })

        # Обрабатываем SQL источники для board_id
        sql_sources = board_values.get('sql_sources', []) if board_values else []
        sql_by_source = {}
        for source_group in sql_sources:
            source_name = source_group.get('source')
            if source_name:
                sql_by_source[source_name] = source_group.get('values', [])

        # Проходим по всем вопросам и добавляем опции
        for step in questionnaire.steps:
            for question in step.questions:
                # Поддерживаем как select, так и multiselect (многовыборные списки)
                if question.type in ('select', 'multiselect'):
                    question_key = f"question_{question.question_num}"

                    # Сначала проверяем статические значения
                    if question.question_num in static_by_question:
                        options = sorted(static_by_question[question.question_num], key=lambda x: x.get('sort_order', 0))
                        preloaded_options[question_key] = options
                        # Добавляем также по source если есть
                        if question.source and question.source != 'manual_input':
                            preloaded_options[question.source] = options

                    # Затем проверяем SQL источники
                    elif question.source and question.source in sql_by_source:
                        options = sql_by_source[question.source]
                        preloaded_options[question_key] = options
                        preloaded_options[question.source] = options

        log.info("preloaded_options сформированы")
        return preloaded_options


def upload_questionnaire(file_path: str) -> Dict:
    """
    Функция-обертка для загрузки анкеты из JSON файла.
    Используется в init_db.py для первоначальной загрузки анкет.
    
    NOTE: Создает собственную сессию для standalone использования.
    
    Args:
        file_path: Путь к JSON файлу с анкетой
        
    Returns:
        Dict с результатом операции
    """
    from models.database import get_session
    
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            questionnaire_data = json.load(f)
        
        # Создаем отдельную сессию для standalone использования (init_db.py)
        db = get_session()
        try:
            service = QuestionnaireService(db)
            name = questionnaire_data.get('questionnaire', {}).get('name', 'Unnamed Questionnaire')
            
            result = service.upload_questionnaire(questionnaire_data, name, overwrite=True)
            return result
        finally:
            db.close()
        
    except Exception as e:
        log.error(f"Ошибка при загрузке анкеты из файла {file_path}: {str(e)}")
        return {"success": False, "error": str(e)}


# Алиас для обратной совместимости (на случай если где-то используется старое имя)
upload_questionnaire_from_file = upload_questionnaire
