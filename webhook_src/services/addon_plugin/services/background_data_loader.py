"""
BackgroundDataLoader - фоновый сервис для загрузки данных из БД в кэш.
Запускается при старте приложения и обновляет данные каждые 5 минут.
"""
import asyncio
from datetime import datetime
from typing import Dict, List, Any
import traceback

from models.database import get_session
from .data_cache_service import data_cache
from sqlalchemy import text
from core.logging_config import get_logger

log = get_logger(__name__)

class BackgroundDataLoader:
    """
    Фоновый сервис для загрузки и обновления данных в кэше.
    """
    
    def __init__(self):
        # Обновление справочников - раз в сутки в 5:00
        self.reference_update_hour = 5  # 5:00 утра
        # Обновление меток времени ответов - каждые 5 минут  
        self.answers_check_interval = 5 * 60  # 5 минут в секундах
        self.is_running = False
        self._reference_task: asyncio.Task = None
        self._answers_task: asyncio.Task = None
        
        log.info(f"BackgroundDataLoader инициализирован (справочники: ежедневно в {self.reference_update_hour}:00, ответы: каждые {self.answers_check_interval//60} минут)")
    
    async def start(self):
        """Запустить фоновую загрузку данных."""
        if self.is_running:
            log.warning("BackgroundDataLoader уже запущен")
            return
        
        self.is_running = True
        log.info("Запуск BackgroundDataLoader...")
        
        # Загружаем данные синхронно при запуске
        await self._load_initial_data()
        
        # Запускаем отдельные фоновые задачи
        self._reference_task = asyncio.create_task(self._reference_update_loop())
        self._answers_task = asyncio.create_task(self._answers_check_loop())
        log.info("BackgroundDataLoader запущен с раздельными циклами обновления")
    
    async def stop(self):
        """Остановить фоновую загрузку данных."""
        if not self.is_running:
            return
        
        self.is_running = False
        
        # Останавливаем все задачи
        if self._reference_task:
            self._reference_task.cancel()
            try:
                await self._reference_task
            except asyncio.CancelledError:
                pass
                
        if self._answers_task:
            self._answers_task.cancel()
            try:
                await self._answers_task
            except asyncio.CancelledError:
                pass
                

        
    log.info("BackgroundDataLoader остановлен")
    
    async def get_status(self) -> dict:
        """Получить статус загрузчика данных."""
        return {
            "is_running": self.is_running,
            "reference_update_hour": self.reference_update_hour,
            "answers_check_interval_minutes": self.answers_check_interval // 60,
            "tasks": {
                "reference_task_running": self._reference_task is not None and not self._reference_task.done(),
                "answers_task_running": self._answers_task is not None and not self._answers_task.done()
            },
            "database_available": await self._check_database_connection()
        }

    async def _check_database_connection(self) -> bool:
        """Проверить доступность базы данных."""
        try:
            session = get_session()
            try:
                # Простая проверка подключения
                session.execute(text("SELECT 1"))
                session.commit()
                return True
            except Exception as e:
                log.warning(f"База данных недоступна: {e}")
                return False
            finally:
                session.close()
        except Exception as e:
            log.warning(f"Ошибка подключения к БД: {e}")
            return False
    
    async def _reference_update_loop(self):
        """Цикл обновления справочников - ежедневно в 5:00."""
        import datetime
        
        while self.is_running:
            try:
                # Вычисляем время до следующего обновления в 5:00
                now = datetime.datetime.now()
                next_update = now.replace(hour=self.reference_update_hour, minute=0, second=0, microsecond=0)
                
                # Если 5:00 уже прошло сегодня, планируем на завтра
                if now >= next_update:
                    next_update += datetime.timedelta(days=1)
                
                wait_seconds = (next_update - now).total_seconds()
                log.info(f"Следующее обновление справочников: {next_update.strftime('%Y-%m-%d %H:%M:%S')} (через {wait_seconds/3600:.1f} часов)")
                
                await asyncio.sleep(wait_seconds)
                
                if self.is_running:  # Проверяем после сна
                    log.info("5:00 - Запуск ежедневного обновления справочников")
                    
                    # Проверяем доступность БД перед обновлением
                    if await self._check_database_connection():
                        await self._load_reference_data()
                    else:
                        log.warning("База данных недоступна, пропускаем обновление справочников")
                    
            except asyncio.CancelledError:
                log.info("Задача обновления справочников отменена")
                break
            except Exception as e:
                log.error(f"Ошибка в задаче обновления справочников: {e}")
                log.error(traceback.format_exc())
                log.warning("Ждем час перед повтором при ошибке")
                # Ждем час перед повтором при ошибке
                await asyncio.sleep(3600)

    async def _answers_check_loop(self):
        """Цикл проверки меток времени ответов - каждые 5 минут."""
        while self.is_running:
            try:
                await asyncio.sleep(self.answers_check_interval)
                if self.is_running:  # Проверяем после сна
                    # Проверяем доступность БД перед загрузкой
                    if await self._check_database_connection():
                        await self._load_journal_answers_timestamps()
                    else:
                        log.warning("База данных недоступна, пропускаем обновление меток времени ответов")
                    
            except asyncio.CancelledError:
                log.info("Задача проверки ответов отменена")
                break
            except Exception as e:
                log.error(f"Ошибка в задаче проверки ответов: {e}")
                log.error(traceback.format_exc())
                log.warning("Продолжаем работу несмотря на ошибку")
                # Продолжаем работу даже при ошибке

    async def _load_initial_data(self):
        """Загрузить все данные при инициализации."""
        try:
            log.info("Начинаем начальную загрузку данных из БД в кэш...")
            start_time = datetime.now()
            
            # Проверяем доступность базы данных
            db_available = await self._check_database_connection()
            if not db_available:
                log.warning("База данных недоступна при запуске. Приложение запустится без предзагруженных данных.")
                log.info("Фоновые задачи будут повторять попытки подключения к БД")
                return
            
            # Загружаем настройки досок
            await self._load_board_settings()
            
            # Загружаем данные анкет
            await self._load_questionnaires_data()
            
            # Загружаем справочные данные
            await self._load_reference_data()
            
            # Загружаем метки времени ответов
            await self._load_journal_answers_timestamps()
            
            # Обновляем время последнего обновления
            await data_cache.set_last_updated(datetime.now())
            
            duration = (datetime.now() - start_time).total_seconds()
            stats = await data_cache.get_cache_stats()
            
            log.info(f"Начальная загрузка данных завершена за {duration:.2f}s")
            log.info(f"Статистика кэша: {stats.get('boards_count', 0)} досок, {stats['questionnaires_count']} анкет, {stats.get('board_settings_count', 0)} настроек")
                       
        except Exception as e:
            log.error(f"Ошибка начальной загрузки данных: {e}")
            log.error(traceback.format_exc())
            log.warning("Приложение продолжит работу без предзагруженных данных")

    async def _load_reference_data(self):
        """Загрузить только справочные данные (ежедневное обновление)."""
        try:
            log.info("Обновляем справочные данные...")
            start_time = datetime.now()
            
            # Загружаем справочные данные оптимизированным способом
            await self._load_reference_data_optimized()
            
            duration = (datetime.now() - start_time).total_seconds()
            log.info(f"Обновление справочников завершено за {duration:.2f}s")
            
        except Exception as e:
            log.error(f"Ошибка обновления справочников: {e}")
            log.error(traceback.format_exc())
    
    async def _load_board_settings(self):
        """Загрузить настройки всех пространств."""
        try:
            log.info("⚙️ Загружаем настройки досок...")
            
            # Используем синхронную сессию
            session = get_session()
            try:
                # Получаем все настройки досок
                query_result = session.execute(text("""
                    SELECT board_id, questionnaire_id, is_active, created_at, updated_at
                    FROM kaitenhr.board_settings 
                    ORDER BY board_id, questionnaire_id
                """))
                
                rows = query_result.fetchall()
                
                # Группируем по board_id
                board_settings = {}
                for row in rows:
                    board_id = row[0]  # row['board_id']
                    if board_id not in board_settings:
                        board_settings[board_id] = {
                            'board_id': board_id,
                            'questionnaires': []
                        }
                    
                    board_settings[board_id]['questionnaires'].append({
                        'questionnaire_id': row[1],  # row['questionnaire_id']
                        'is_active': bool(row[2]),   # row['is_active']
                        'created_at': row[3],        # row['created_at']
                        'updated_at': row[4]         # row['updated_at']
                    })
                
                # Сохраняем в кэш
                for board_id, settings in board_settings.items():
                    await data_cache.set_board_settings(board_id, settings)
                
                log.info(f"Загружено настроек для {len(board_settings)} досок")
            
            finally:
                session.close()
        
        except Exception as e:
            log.error(f"Ошибка загрузки настроек досок: {e}")
            raise
    
    async def _load_questionnaires_data(self):
        """Загрузить данные всех анкет."""
        from models.database import get_session
        
        try:
            log.info("📋 Загружаем полные данные анкет...")
            
            # Используем синхронную сессию
            session = get_session()
            try:
                # Получаем все активные анкеты из настроек пространств
                query_result = session.execute(text("""
                    SELECT DISTINCT bs.board_id, bs.questionnaire_id
                    FROM kaitenhr.board_settings bs
                    WHERE bs.questionnaire_id IS NOT NULL 
                      AND bs.is_active = true
                    ORDER BY bs.board_id, bs.questionnaire_id
                """))
                
                settings_rows = query_result.fetchall()
                
                questionnaires_loaded = 0
                
                # Загружаем полные данные для каждой анкеты
                for row in settings_rows:
                    board_id = row[0]         # row['board_id'] 
                    questionnaire_id = row[1] # row['questionnaire_id']
                    
                    log.info(f"📋 Загружаем анкету {questionnaire_id} для доски {board_id}")
                    
                    try:
                        # Используем QuestionnaireService для загрузки ПОЛНЫХ данных включая preloaded_options
                        from services.questionnaire_service import QuestionnaireService
                        
                        # Background job создает собственную сессию
                        db = get_session()
                        try:
                            questionnaire_service = QuestionnaireService(db)
                            
                            # ИСПРАВЛЕНИЕ: Используем _generate_complete_bundle_from_db напрямую
                            # для первичной загрузки кэша (избегаем циркулярности)
                            log.info(f"DEBUG: Вызываем _generate_complete_bundle_from_db для questionnaire_id={questionnaire_id}, board_id={board_id}")
                            questionnaire_data = await questionnaire_service._generate_complete_bundle_from_db(questionnaire_id, board_id)
                        finally:
                            db.close()
                        
                        # DEBUG: Детальная проверка полученных данных
                        log.info(f"DEBUG: get_complete_bundle вернул данные: {questionnaire_data is not None}")
                        if questionnaire_data:
                            log.info(f"DEBUG: Ключи в questionnaire_data: {list(questionnaire_data.keys())}")
                        
                        if questionnaire_data and 'error' not in questionnaire_data:
                            # ПРОВЕРЯЕМ что preloaded_options присутствуют и НЕ пустые
                            preloaded_options = questionnaire_data.get('preloaded_options', {})
                            if preloaded_options and isinstance(preloaded_options, dict):
                                log.info(f"Анкета {questionnaire_id} содержит {len(preloaded_options)} preloaded_options")
                                # Показываем первые несколько опций для проверки
                                for key in list(preloaded_options.keys())[:3]:
                                    options = preloaded_options[key]
                                    log.info(f"DEBUG: '{key}' = {len(options)} options")
                            else:
                                log.warning(f"Анкета {questionnaire_id} НЕ содержит preloaded_options или они пустые!")
                                log.warning(f"🔍 DEBUG: preloaded_options = {preloaded_options}")
                            
                            # DEBUG: проверка перед сохранением в кэш (breakpoint removed)
                            
                            # Сохраняем полные данные в кэш
                            log.info(f"💾 DEBUG: Сохраняем в кэш questionnaire_id={questionnaire_id}, board_id={board_id}")
                            await data_cache.set_questionnaire_data(board_id, questionnaire_id, questionnaire_data)
                            questionnaires_loaded += 1
                            log.info(f"Анкета {questionnaire_id} загружена в кэш для доски {board_id}")
                        else:
                            error_msg = questionnaire_data.get('error', 'Unknown error') if questionnaire_data else 'No data returned'
                            log.warning(f"Анкета {questionnaire_id} не загружена: {error_msg}")
                            
                    except Exception as e:
                        log.error(f"Ошибка загрузки анкеты {questionnaire_id}: {e}")
                        continue
                
                log.info(f"✅ Загружено {questionnaires_loaded} анкет из board_settings в кэш")
                log.info("ℹ️ Исторические анкеты (не из board_settings) будут загружены on-demand при открытии карточек")
            
            finally:
                session.close()
        
        except Exception as e:
            log.error(f"Ошибка загрузки данных анкет: {e}")
            raise
    
    async def _load_journal_answers_timestamps(self):
        """Загрузить метки времени последних изменений ответов по карточкам."""
        try:
            log.info("⏰ Загружаем метки времени ответов...")
            
            # Используем синхронную сессию
            session = get_session()
            try:
                # Получаем последние изменения по каждой карточке (используем updated_at)
                query_result = session.execute(text("""
                    SELECT
                        j.kaiten_card_id,
                        MAX(ans.updated_at) as last_updated
                    FROM kaitenhr.journal_answers j
                    JOIN kaitenhr.answers ans ON j.id = ans.journal_id
                    GROUP BY j.kaiten_card_id
                    ORDER BY j.kaiten_card_id
                """))
                
                timestamps_loaded = 0
                
                for row in query_result.fetchall():
                    card_id = row[0]         # kaiten_card_id
                    last_updated = row[1]    # last_updated
                    
                    # Сохраняем метку времени в кэш
                    await data_cache.set_card_answers_timestamp(card_id, last_updated)
                    timestamps_loaded += 1
                
                log.info(f"Загружено {timestamps_loaded} меток времени ответов")
            
            finally:
                session.close()
        
        except Exception as e:
            log.error(f"Ошибка загрузки меток времени ответов: {e}")
            raise
    
    async def _load_reference_data_optimized(self):
        """Загрузить все справочные данные используя новый QuestionValuesService."""
        from models.database import get_session
        
        try:
            log.info("📚 Загружаем справочные данные через QuestionValuesService...")
            
            from services.question_values_service import QuestionValuesService
            from services.sql_cache_manager import sql_cache_manager
            
            # Background job создает собственную сессию
            db = get_session()
            try:
                # Получаем все данные одним вызовом
                values_service = QuestionValuesService(db)
                all_data = values_service.get_all_question_values()
            finally:
                db.close()
            
            total_rows = 0
            sources_loaded = 0
            
            # Обрабатываем SQL источники по пространствам
            sql_sources_by_space = all_data.get('sql_sources', {})
            log.info(f"📊 Получены SQL источники для {len(sql_sources_by_space)} пространств")
            
            # Объединяем все SQL источники из всех пространств
            combined_sql_sources = {}
            for space_id, space_sources in sql_sources_by_space.items():
                log.info(f"Обрабатываем пространство {space_id}: {len(space_sources)} источников")
                
                for source_data in space_sources:
                    source_name = source_data['source']
                    source_values = source_data['values']
                    
                    if source_name not in combined_sql_sources:
                        combined_sql_sources[source_name] = []
                    
                    # Добавляем значения, избегая дубликатов
                    existing_values = {f"{v['value']}_{v.get('parent_value', '')}" for v in combined_sql_sources[source_name]}
                    for value in source_values:
                        value_key = f"{value['value']}_{value.get('parent_value', '')}"
                        if value_key not in existing_values:
                            combined_sql_sources[source_name].append(value)
                            existing_values.add(value_key)
            
            # Кэшируем объединенные SQL источники
            for source_name, values in combined_sql_sources.items():
                cache_key = f"reference_data_{source_name}"
                sql_cache_manager.cache_result(cache_key, values)
                log.info(f"Кэшировано {len(values)} элементов для SQL справочника '{source_name}'")
                sources_loaded += 1
                total_rows += len(values)
            
            # Обрабатываем статические значения
            static_values = all_data.get('static_values', [])
            if static_values:
                # Группируем статические значения по question_id
                static_by_question = {}
                for item in static_values:
                    question_num = item['question_num']  # Изменили с question_id на question_num
                    if question_num not in static_by_question:
                        static_by_question[question_num] = []
                    static_by_question[question_num].append({
                        'value': item['value'],
                        'guid': item['guid'],
                        'sort_order': item['sort_order']
                    })
                
                # Кэшируем статические справочники
                for question_id, values in static_by_question.items():
                    cache_key = f"reference_data_question_{question_id}"
                    sql_cache_manager.cache_result(cache_key, values)
                    log.info(f"Кэшировано {len(values)} элементов для статического справочника question_{question_id}")
                    sources_loaded += 1
                    total_rows += len(values)
            
            log.info(f"QuestionValuesService загрузил {total_rows} записей для {sources_loaded} справочников")
                
        except Exception as e:
            log.error(f"Ошибка загрузки справочных данных через QuestionValuesService: {e}")
            log.error(traceback.format_exc())
            # Не прерываем выполнение, продолжаем с загрузкой остальных данных

    async def force_reload(self):
        """Принудительно перезагрузить все данные."""
        log.info("Принудительная перезагрузка данных...")
        await data_cache.clear_cache()
        await self._load_initial_data()

# Глобальный экземпляр загрузчика
background_loader = BackgroundDataLoader()
