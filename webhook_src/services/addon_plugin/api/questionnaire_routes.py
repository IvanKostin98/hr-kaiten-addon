"""
API routes for questionnaire management
"""
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Query, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from typing import List, Dict
import json
import logging
from services.questionnaire_service import QuestionnaireService
from models.database import get_db, Users, JournalAnswers, Questionnaire

from core.logging_config import get_logger
from core.auth.auth_dependency import verify_kaiten_token

log = get_logger(__name__)

router = APIRouter(prefix="/api/questionnaires", tags=["questionnaires"])

@router.get("/", response_model=List[Dict])
async def get_questionnaires(
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """Получить список всех анкет"""
    try:
        service = QuestionnaireService(db)
        questionnaires = service.get_questionnaires()
        
        if not questionnaires:
            return JSONResponse(
                status_code=200,
                content={
                    "message": "В системе пока нет анкет",
                    "questionnaires": [],
                    "count": 0,
                    "suggestion": "Загрузите анкету через API /api/questionnaires/upload"
                }
            )
        
        return JSONResponse(
            status_code=200,
            content={
                "questionnaires": questionnaires,
                "count": len(questionnaires),
                "message": f"Найдено анкет: {len(questionnaires)}"
            }
        )
        
    except Exception as e:
        log.error(f"Ошибка получения анкет: {e}")
        raise HTTPException(
            status_code=500, 
            detail={
                "error": "Ошибка получения списка анкет",
                "message": str(e),
                "suggestion": "Проверьте подключение к базе данных"
            }
        )

@router.post("/upload")
async def upload_questionnaire(
    name: str = Form(...),
    file: UploadFile = File(...),
    overwrite: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """Загрузить анкету из JSON файла с поддержкой версий"""
    print(f"🔍 Upload started: name='{name}', filename='{file.filename}', overwrite={overwrite}")
    try:
        # Проверяем тип файла
        if not file.filename.endswith('.json'):
            print(f"❌ Invalid file type: {file.filename}")
            raise HTTPException(status_code=400, detail="Only JSON files are allowed")
        
        # Читаем содержимое файла
        print("📖 Reading file content...")
        content = await file.read()
        print(f"📄 File size: {len(content)} bytes")
        
        questionnaire_data = json.loads(content.decode('utf-8'))
        print(f"📋 Parsed JSON data type: {type(questionnaire_data)}")
        
        # Валидируем данные
        print("✅ Validating questionnaire data...")
        service = QuestionnaireService(db)
        is_valid, error_message = service.validate_questionnaire_json(questionnaire_data)
        
        if not is_valid:
            print(f"❌ Validation failed: {error_message}")
            raise HTTPException(status_code=400, detail=f"Invalid questionnaire format: {error_message}")
        
        # Проверяем, существует ли активная анкета с таким именем
        existing_questionnaire = service.get_questionnaire_by_name(name)
        
        if existing_questionnaire and not overwrite:
            print(f"⚠️ Active questionnaire with name '{name}' already exists")
            return {
                "success": False,
                "requires_confirmation": True,
                "message": f"Анкета с именем '{name}' уже существует. Вы хотите создать новую версию?",
                "existing_questionnaire": {
                    "id": existing_questionnaire.id,
                    "name": existing_questionnaire.name,
                    "version_num": existing_questionnaire.version_num
                }
            }
        
        print("💾 Saving to database...")
        # Сохраняем в базу данных (создаем новую версию если нужно)
        result = service.upload_questionnaire(questionnaire_data, name, overwrite)
        
        if not result["success"]:
            if result.get("exists"):
                print(f"⚠️ Questionnaire exists, confirmation needed")
                return {
                    "success": False,
                    "requires_confirmation": True,
                    "message": f"Анкета с именем '{name}' уже существует. Вы хотите создать новую версию?",
                    "existing_questionnaire_id": result["questionnaire_id"]
                }
            else:
                print(f"❌ Save failed: {result.get('error', 'Unknown error')}")
                raise HTTPException(status_code=500, detail=result.get("error", "Unknown error"))
        
        print(f"✅ Upload completed: ID={result['questionnaire_id']}, Version={result['version']}")
        
        return {
            "success": True,
            "questionnaire_id": result["questionnaire_id"],
            "version": result["version"],
            "message": result["message"]
        }
        
    except json.JSONDecodeError as e:
        print(f"❌ JSON decode error: {e}")
        raise HTTPException(status_code=400, detail=f"Invalid JSON format: {str(e)}")
    except Exception as e:
        print(f"❌ Unexpected error: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{questionnaire_id}/download")
async def download_questionnaire(questionnaire_id: int, db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)):
    """Скачать анкету в формате JSON"""
    try:
        service = QuestionnaireService(db)
        questionnaire_data = service.get_questionnaire_json(questionnaire_id)
        
        # Возвращаем JSON для скачивания
        return JSONResponse(
            content=questionnaire_data,
            headers={
                "Content-Disposition": f"attachment; filename=questionnaire_{questionnaire_id}.json"
            }
        )
        
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/{questionnaire_id}")
async def delete_questionnaire(questionnaire_id: int, db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)):
    """Удалить анкету"""
    try:
        service = QuestionnaireService(db)
        success = service.delete_questionnaire(questionnaire_id)
        
        if not success:
            raise HTTPException(status_code=404, detail="Questionnaire not found")
        
        return {"success": True, "message": "Questionnaire deleted successfully"}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{questionnaire_id}")
async def get_questionnaire(questionnaire_id: int, db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)):
    """Получить данные анкеты"""
    try:
        service = QuestionnaireService(db)
        questionnaire_data = service.get_questionnaire_json(questionnaire_id)
        return questionnaire_data
        
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/versions/{name}")
async def get_questionnaire_versions(name: str, db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)):
    """Получить все версии анкеты по имени"""
    try:
        service = QuestionnaireService(db)
        versions = service.get_questionnaire_versions(name)
        return {
            "name": name,
            "versions": versions
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/validate")
async def validate_questionnaire(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """Проверить корректность JSON анкеты без сохранения"""
    try:
        # Проверяем тип файла
        if not file.filename.endswith('.json'):
            raise HTTPException(status_code=400, detail="Only JSON files are allowed")
        
        # Читаем содержимое файла
        content = await file.read()
        questionnaire_data = json.loads(content.decode('utf-8'))
        
        # Валидируем данные
        service = QuestionnaireService(db)
        is_valid, error_message = service.validate_questionnaire_json(questionnaire_data)
        
        return {
            "valid": is_valid,
            "message": error_message,
            "steps_count": len(questionnaire_data.get('steps', [])) if is_valid else 0
        }
        
    except json.JSONDecodeError:
        return {
            "valid": False,
            "message": "Invalid JSON format",
            "steps_count": 0
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{questionnaire_id}/options")
async def get_questionnaire_options(questionnaire_id: int, db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)):
    """
    Получить все варианты ответов для всех вопросов анкеты
    Оптимизированная версия для работы с LocalStorage
    """
    try:
        service = QuestionnaireService(db)
        options = service.get_all_question_options(questionnaire_id)
        
        if not options:
            raise HTTPException(status_code=404, detail="Questionnaire not found or has no options")
        
        return {
            "questionnaire_id": questionnaire_id,
            "options": options
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/{questionnaire_id}/options/filter")
async def filter_questionnaire_options(
    questionnaire_id: int,
    filter_request: Dict,
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """
    Фильтровать варианты ответов по зависимости
    
    Ожидаемый формат запроса:
    {
        "source_code": "directions",
        "filter_value": "ООО Рога и Копыта"
    }
    """
    try:
        service = QuestionnaireService(db)
        
        # Получаем все варианты для анкеты
        all_options = service.get_all_question_options(questionnaire_id)
        if not all_options:
            raise HTTPException(status_code=404, detail="Questionnaire not found")
        
        source_code = filter_request.get("source_code")
        filter_value = filter_request.get("filter_value")
        
        if not source_code or not filter_value:
            raise HTTPException(status_code=400, detail="source_code and filter_value are required")
        
        # Фильтруем варианты
        filtered_options = service.filter_options_by_dependency(source_code, filter_value, all_options)
        
        return {
            "questionnaire_id": questionnaire_id,
            "source_code": source_code,
            "filter_value": filter_value,
            "options": filtered_options
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/cache/stats", tags=["cache"])
async def get_cache_stats(current_user: Users = Depends(verify_kaiten_token)):
    """Получить статистику кэша SQL запросов"""
    try:
        from services.sql_cache_manager import sql_cache_manager
        stats = sql_cache_manager.get_cache_stats()
        return stats
        
    except Exception as e:
        log.error(f"Ошибка получения статистики кэша: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/bundle/complete")
async def get_complete_questionnaire_bundle(
    board_id: int,
    kaiten_card_id: int = Query(None, description="ID карточки в Kaiten для определения максимального просмотренного шага"),
    force_new: bool = Query(False, description="Принудительно использовать актуальный опросник (игнорировать journal)"),
    questionnaire_name: str = "HR_Questionnaire",
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """
    Получить полный bundle анкеты для конкретной доски
    с учетом всех правил, условий и валидации
    
    Args:
        board_id: ID доски в Kaiten
        questionnaire_name: Название анкеты (по умолчанию HR_Questionnaire)
        
    Returns:
        Полный bundle анкеты включая:
        - Структуру анкеты (questionnaire, steps, questions)
        - Справочные данные для board_id (preloaded_options) 
        - Правила обязательности (validation_rules)
        - Условия пропусков (dependencies)
        - Метаданные (meta)
    """
    try:
        # Проверяем доступность базы данных в первую очередь
        from services.background_data_loader import background_loader
        db_available = await background_loader._check_database_connection()
        
        if not db_available:
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "База данных не доступна, обратитесь к администратору!",
                    "error_type": "DATABASE_UNAVAILABLE",
                    "user_message": "База данных не доступна, обратитесь к администратору!",
                    "board_id": board_id,
                    "timestamp": __import__('datetime').datetime.now().isoformat()
                }
            )
        
        from services.board_settings_service import BoardSettingsService
        
        # Получаем ID актуальной анкеты для данной доски
        board_service = BoardSettingsService(db)
        actual_questionnaire_id = board_service.get_questionnaire_for_board(board_id)
        
        if not actual_questionnaire_id:
            raise HTTPException(
                status_code=404,
                detail={
                    "error": f"Для доски {board_id} не настроена анкета",
                    "board_id": board_id,
                    "suggestion": "Настройте анкету через /api/board-settings/board/{board_id}/questionnaire",
                    "available_questionnaires_url": "/api/questionnaires/"
                }
            )
        
        # Проверяем, есть ли существующий журнал ответов для этой карточки
        existing_journal = None
        questionnaire_changed = False
        
        if kaiten_card_id and not force_new:
            # Получаем последний журнал для определения questionnaire_id
            existing_journal = db.query(JournalAnswers).filter(
                JournalAnswers.kaiten_card_id == kaiten_card_id
            ).order_by(JournalAnswers.created_at.desc()).first()
        
        # Определяем, какой questionnaire_id использовать
        if existing_journal and not force_new:
            # Если есть журнал и не форсируем новый - используем questionnaire_id из журнала (старый опросник)
            questionnaire_id = existing_journal.questionnaire_id
            # Проверяем, изменился ли опросник для доски
            if questionnaire_id != actual_questionnaire_id:
                questionnaire_changed = True
                log.info(f"⚠️ Опросник для карточки {kaiten_card_id} изменен: было {questionnaire_id}, стало {actual_questionnaire_id}")
        else:
            # Если журнала нет или форсируем новый - используем актуальный questionnaire_id с доски
            questionnaire_id = actual_questionnaire_id
            if force_new:
                log.info(f"🔄 Принудительное использование актуального опросника {actual_questionnaire_id} для карточки {kaiten_card_id}")
        
        # Получаем полный bundle из кэша или БД  
        log.info(f"🔍 ENDPOINT DEBUG v3: Создаём QuestionnaireService и вызываем get_complete_bundle(questionnaire_id={questionnaire_id}, board_id={board_id})")
        service = QuestionnaireService(db)
        # Если загружаем старый опросник (из journal), разрешаем неактивные (будет загружен из кэша или БД)
        allow_inactive = (existing_journal is not None and not force_new)
        complete_bundle = await service.get_complete_bundle(questionnaire_id, board_id, allow_inactive=allow_inactive)
        
        if 'error' in complete_bundle and allow_inactive:
            log.warning(f"Не удалось загрузить исторический опросник {questionnaire_id}, пробуем без проверки активности в БД")
            # Если не нашли в кэше, пробуем загрузить из БД с allow_inactive
            complete_bundle = await service._generate_complete_bundle_from_db(questionnaire_id, board_id, allow_inactive=True)
            if complete_bundle and 'error' not in complete_bundle:
                # Сохраняем в кэш для следующих запросов
                from services.data_cache_service import data_cache
                await data_cache.set_questionnaire_data(board_id, questionnaire_id, complete_bundle)
        log.info(f"🔍 ENDPOINT DEBUG: Получили complete_bundle с ключами: {list(complete_bundle.keys())}")
        log.info(f"🔍 ENDPOINT DEBUG: Тип complete_bundle: {type(complete_bundle)}")
        log.info(f"🔍 ENDPOINT DEBUG: Размер complete_bundle: {len(complete_bundle) if isinstance(complete_bundle, dict) else 'не dict'}")
        if 'preloaded_options' in complete_bundle:
            log.info(f"🔍 ENDPOINT DEBUG: preloaded_options найден! Размер: {len(complete_bundle['preloaded_options'])}")
        else:
            log.error(f"🔍 ENDPOINT DEBUG: preloaded_options ОТСУТСТВУЕТ в complete_bundle!")
        
        if 'error' in complete_bundle:
            raise HTTPException(
                status_code=500,
                detail={
                    "error": complete_bundle['error'],
                    "questionnaire_id": questionnaire_id,
                    "board_id": board_id
                }
            )
        
        # Если предоставлен kaiten_card_id, получаем ответы и максимальный шаг
        max_viewed_step = 1  # По умолчанию
        current_answers = {}  # По умолчанию пустые ответы
        
        # При force_new=true НЕ загружаем старые ответы (начинаем с чистого листа)
        if kaiten_card_id and not force_new:  # user_id НЕ нужен - карточку могут редактировать несколько людей
            try:
                # 🚀 УПРОЩЕНО: Получаем ответы одним вызовом из AnswerService
                from services.answer_service import AnswerService
                answer_service = AnswerService(db)
                current_answers, max_answered_step_num = answer_service.get_answers_with_max_step(
                    kaiten_card_id,
                    questionnaire_id,  # Фильтруем по questionnaire_id чтобы не получить ответы от другого опросника
                    len(complete_bundle.get('steps', []))
                )
                
                if max_answered_step_num > 0 and current_answers:
                    # ⚠️ ВАЖНО: max_answered_step_num это step_num из БД (например 90, 150), а не порядковый номер!
                    # Собираем все step_num из ответов и находим максимальный ПОРЯДКОВЫЙ номер шага
                    answered_step_nums = set()
                    for answer_data in current_answers.values():
                        if isinstance(answer_data, dict):
                            step_num = answer_data.get('step_num')
                            if step_num:
                                answered_step_nums.add(step_num)
                    
                    log.info(f"🔍 DEBUG max_viewed_step: answered_step_nums={sorted(answered_step_nums)}, всего шагов в bundle={len(complete_bundle.get('steps', []))}")
                    
                    # Конвертируем step_num в порядковые номера и находим максимальный
                    max_viewed_step = 0
                    for step_index, step_data in enumerate(complete_bundle.get('steps', []), start=1):
                        step_num = step_data.get('step_num')
                        log.info(f"  Шаг {step_index}: step_num={step_num}, есть в ответах: {step_num in answered_step_nums}")
                        if step_num in answered_step_nums:
                            max_viewed_step = max(max_viewed_step, step_index)
                    
                    # Если не нашли ни одного шага - устанавливаем 1
                    if max_viewed_step == 0:
                        max_viewed_step = 1
                        log.warning(f"⚠️ Не удалось найти соответствие step_num в структуре шагов! Используем max_viewed_step=1")
                    
                    log.info(f"📊 Для карточки {kaiten_card_id}: max_answered_step_num={max_answered_step_num}, max_viewed_step={max_viewed_step}, answers={len(current_answers)}")
                else:
                    log.info(f"📊 Ответы для карточки {kaiten_card_id} не найдены, используем max_viewed_step=1")
                    
            except Exception as e:
                log.warning(f"⚠️ Ошибка определения max_viewed_step для карточки {kaiten_card_id}: {e}")
        elif force_new:
            log.info(f"🔄 force_new=true: НЕ загружаем старые ответы для карточки {kaiten_card_id}, начинаем с чистого листа")
                # В случае ошибки используем значение по умолчанию
        
        # Конвертируем ответы в формат, ожидаемый фронтендом
        frontend_answers = {}
        for question_num, answer_data in current_answers.items():
            if isinstance(answer_data, dict) and 'step_num' in answer_data:
                step_num = answer_data['step_num']
                frontend_key = f"step_{step_num}_question_{question_num}"
                frontend_answers[frontend_key] = {
                    'value': answer_data.get('value'),
                    'guid': answer_data.get('guid')
                }
        
        # Добавляем max_viewed_step и current_answers в ответ
        complete_bundle['max_viewed_step'] = max_viewed_step
        complete_bundle['current_answers'] = frontend_answers
        
        # Добавляем информацию об изменении опросника в meta
        if 'meta' not in complete_bundle:
            complete_bundle['meta'] = {}
        
        complete_bundle['meta']['questionnaire_changed'] = questionnaire_changed
        complete_bundle['meta']['actual_questionnaire_id'] = actual_questionnaire_id
        complete_bundle['meta']['loaded_questionnaire_id'] = questionnaire_id
        
        if questionnaire_changed:
            # Получаем информацию о версии актуального опросника
            actual_questionnaire = db.query(Questionnaire).filter(
                Questionnaire.id == actual_questionnaire_id
            ).first()
            if actual_questionnaire:
                complete_bundle['meta']['actual_version'] = actual_questionnaire.version_num
                complete_bundle['meta']['version_outdated'] = True
        
        log.info(f"✅ Отправлен complete bundle для board_id {board_id}, questionnaire_id {questionnaire_id} (changed={questionnaire_changed})")
        
        return complete_bundle
        
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"❌ Ошибка получения complete bundle для board_id {board_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Внутренняя ошибка при получении bundle для доски {board_id}: {str(e)}"
        )


