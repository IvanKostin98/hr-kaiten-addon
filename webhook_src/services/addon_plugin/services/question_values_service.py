"""
QuestionValuesService - чистый сервис для получения вариантов ответов вопросов
Два типа запросов:
1. SQL источники (UNION ALL запрос из hr_demo.employees)
2. Статические значения (через kaitenhr.question_list_values view)
"""

import logging
from typing import Dict, List, Any
from sqlalchemy import text
from sqlalchemy.orm import Session

from core.logging_config import get_logger

log = get_logger(__name__)

class QuestionValuesService:
    """Сервис для получения всех вариантов ответов на вопросы"""
    
    # Кэш для избежания повторных запросов
    _cache = {
        'sql_sources': None,
        'static_values': None,
        'all_data': None
    }
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_sql_sources_data(self) -> Dict[int, List[Dict[str, Any]]]:
        """
        Получить все SQL-источники данных динамически сгенерированным запросом
        Возвращает данные сгруппированные по board_id
        
        Returns:
            Словарь где ключ - board_id, значение - список источников:
            {
                1: [
                  {
                    "source": "legal_entities", 
                    "values": [
                      {"parent_value": null, "parent_guid": null, "value": "ООО Компания", "guid": "guid-123"}
                    ]
                  }
                ],
                2: [...]
            }
        """
        # Проверяем кэш
        if QuestionValuesService._cache['sql_sources'] is not None:
            log.info("📦 Используем кэшированные SQL источники")
            return QuestionValuesService._cache['sql_sources']
        
        try:
            log.info("🔄 Загружаем SQL источники из БД...")
            log.info("   Используем DISTINCT ON (questionnaire_id, source) для дедупликации")
            # Генерируем динамические SQL запросы сгруппированные по questionnaire_id (НЕ по board_id!)
            # ДЕДУПЛИКАЦИЯ: Используем DISTINCT ON (source, questionnaire_id) чтобы избежать дублей одного источника в одной анкете
            generator_query = text("""
                WITH unique_queries AS (
                    SELECT DISTINCT ON (bs.questionnaire_id, qq.source) 
                        bs.questionnaire_id,
                        qq.source,
                        qq.sql_query
                    FROM kaitenhr.board_settings bs
                    JOIN kaitenhr.questionnaires q ON bs.questionnaire_id = q.id
                    JOIN kaitenhr.questionnaire_steps qs ON q.id = qs.questionnaire_id  
                    JOIN kaitenhr.questionnaire_questions qq ON qs.id = qq.step_id
                    WHERE qq.source_type = 'SQL'
                      AND qq.sql_query IS NOT NULL
                      AND bs.is_active = TRUE
                    ORDER BY bs.questionnaire_id, qq.source, qq.sql_query
                )
                SELECT questionnaire_id, string_agg(
                    'select ''' || source || ''' as source, parent_guid, parent_value, value, guid from ('
                    || sql_query
                    || ') as t',
                    E'\nunion all\n'
                ) as full_sql
                FROM unique_queries
                GROUP BY questionnaire_id
            """)
            
            result = self.db.execute(generator_query)
            rows = result.fetchall()
            log.info(f"   📊 Генератор вернул {len(rows)} questionnaire_id с уникальными SQL")
            
            # Сначала получаем mapping board_id -> questionnaire_id
            board_mapping_query = text("""
                SELECT board_id, questionnaire_id 
                FROM kaitenhr.board_settings 
                WHERE is_active = true AND questionnaire_id IS NOT NULL
            """)
            board_mapping_result = self.db.execute(board_mapping_query)
            board_to_questionnaire = {row[0]: row[1] for row in board_mapping_result}
            
            # Собираем данные по questionnaire_id (избегаем дублирования!)
            questionnaire_sources_data = {}
            
            for row in rows:
                current_questionnaire_id = row[0]
                dynamic_sql = row[1]
                
                log.info(f"   🔍 Обрабатываем questionnaire_id={current_questionnaire_id}")
                log.info(f"      Выполняем ОДИН объединенный SQL запрос...")
                
                # Выполняем SQL для текущего questionnaire_id с JSON агрегацией
                final_query = text(f"""
                    SELECT json_agg(
                        json_build_object(
                            'source', source,
                            'values', values_array
                        )
                        ORDER BY source
                    ) as sources_data
                    FROM (
                        SELECT 
                            source,
                            json_agg(
                                json_build_object(
                                    'parent_value', parent_value,
                                    'parent_guid', parent_guid,
                                    'value', value,
                                    'guid', guid
                                )
                                ORDER BY value
                            ) as values_array
                        FROM (
                            {dynamic_sql}
                        ) combined_data
                        GROUP BY source
                    ) grouped_sources
                """)
                
                final_result = self.db.execute(final_query)
                final_row = final_result.fetchone()
                
                if final_row and final_row[0]:
                    sources_list = final_row[0]
                    source_names = [s['source'] for s in sources_list]
                    log.info(f"      ✅ Загружено {len(sources_list)} источников: {', '.join(source_names)}")
                    questionnaire_sources_data[current_questionnaire_id] = sources_list
                else:
                    log.warning(f"      ⚠️ Нет данных для questionnaire_id={current_questionnaire_id}")
                    questionnaire_sources_data[current_questionnaire_id] = []
            
            # Теперь сопоставляем данные всем board_id
            all_sources_data = {}
            for board_id, questionnaire_id in board_to_questionnaire.items():
                if questionnaire_id in questionnaire_sources_data:
                    sources = questionnaire_sources_data[questionnaire_id]
                    all_sources_data[board_id] = sources
                    log.info(f"   📌 Board {board_id} → Questionnaire {questionnaire_id} → {len(sources)} источников")
                else:
                    all_sources_data[board_id] = []
                    log.warning(f"   ⚠️ Board {board_id} → Questionnaire {questionnaire_id} → НЕТ ДАННЫХ")
            
            log.info(f"✅ SQL источники загружены: {len(questionnaire_sources_data)} опросников → {len(all_sources_data)} досок")
            
            # Сохраняем в кэш
            QuestionValuesService._cache['sql_sources'] = all_sources_data
            
            return all_sources_data
                
        except Exception as e:
            log.error(f"Ошибка при получении динамических SQL источников: {str(e)}")
            return {}
    
    def get_static_values_data(self) -> List[Dict[str, Any]]:
        """
        Получить все статические значения вопросов через view
        
        Returns:
            Список значений в формате:
            [
              {"question_id": 20, "value": "Мужской", "guid": null, "sort_order": 1},
              {"question_id": 20, "value": "Женский", "guid": null, "sort_order": 2}
            ]
        """
        # Проверяем кэш
        if QuestionValuesService._cache['static_values'] is not None:
            log.info("📦 Используем кэшированные статические значения")
            return QuestionValuesService._cache['static_values']
        
        try:
            log.info("Загружаем статические значения из БД...")
            query = text("""
                SELECT board_id, question_num, value, guid, sort_order
                FROM kaitenhr.question_list_values
                ORDER BY board_id, question_num, sort_order, value
            """)
            
            result = self.db.execute(query)
            
            values = []
            seen_combinations = set()
            total_rows = 0
            
            for row in result:
                total_rows += 1
                # Создаем ключ для дедупликации (с board_id!)
                dedup_key = (row.board_id, row.question_num, row.value, row.guid)
                
                if dedup_key not in seen_combinations:
                    values.append({
                        'board_id': row.board_id,  # 🔧 Добавили board_id
                        'question_num': row.question_num,
                        'value': row.value,
                        'guid': row.guid,
                        'sort_order': row.sort_order or 0
                    })
                    seen_combinations.add(dedup_key)
            
            log.info(f"Дедупликация статических значений: {len(values)} уникальных из {total_rows} строк")
            
            # Сохраняем в кэш
            QuestionValuesService._cache['static_values'] = values
            
            return values
                
        except Exception as e:
            log.error(f"Ошибка при получении статических значений: {str(e)}")
            return []
    
    def get_all_question_values(self) -> Dict[str, Any]:
        """
        Получить все варианты ответов - и SQL источники и статические
        Возвращает ВСЕ данные для кэширования
        
        Returns:
            {
                "sql_sources": {board_id: [sources_data]},  # SQL источники по board_id
                "static_values": [...]                      # Все статические данные
            }
        """
        # Проверяем кэш полных данных
        if QuestionValuesService._cache['all_data'] is not None:
            log.info("📦 Используем кэшированные данные (полные)")
            return QuestionValuesService._cache['all_data']
        
        result = {
            "sql_sources": self.get_sql_sources_data(),
            "static_values": self.get_static_values_data()
        }
        
        # Сохраняем в кэш
        QuestionValuesService._cache['all_data'] = result
        
        return result
    
    def get_question_values_for_board(self, board_id: int) -> Dict[str, Any]:
        """
        Получить варианты ответов для конкретной доски
        
        Args:
            board_id: ID доски
            
        Returns:
            {
                "sql_sources": [...],    # SQL источники для указанного board_id
                "static_values": [...]   # Статические данные ТОЛЬКО для этой доски
            }
        """
        all_data = self.get_all_question_values()
        
        # Берем SQL источники для указанной доски
        board_sql_sources = all_data["sql_sources"].get(board_id, [])
        
        # 🔧 ФИЛЬТРУЕМ static_values по board_id (из VIEW question_list_values)
        # View содержит поле board_id - нужно использовать его для фильтрации
        board_static_values = [
            val for val in all_data["static_values"]
            if val.get('board_id') == board_id
        ]
        
        return {
            "sql_sources": board_sql_sources,
            "static_values": board_static_values
        }
    
    @classmethod
    def clear_cache(cls):
        """Очистить кэш (используется при изменении данных)"""
        cls._cache = {
            'sql_sources': None,
            'static_values': None,
            'all_data': None
        }
        log.info("Кэш QuestionValuesService очищен")
    
    @classmethod
    def force_reload(cls):
        """Принудительно перезагрузить данные"""
        cls.clear_cache()
        log.info("🔄 Принудительная перезагрузка данных QuestionValuesService")
