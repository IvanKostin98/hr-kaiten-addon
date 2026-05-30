"""
API routes for questionnaire forms (updated for space-based settings)
"""
from fastapi import APIRouter, HTTPException, Form, Query, BackgroundTasks, Depends, Header
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session
from typing import List, Dict, Optional, Union
from pydantic import BaseModel
import json
from services.questionnaire_service import QuestionnaireService
from services.answer_service import AnswerService
from services.answer_validator import AnswerValidator
from models.database import Users, QuestionnaireStep, JournalAnswers, get_db
from pathlib import Path

from core.auth.auth_dependency import verify_kaiten_token

class SaveQuestionnaireRequest(BaseModel):
    answers: Dict[str, Union[str, Dict[str, Optional[str]]]]
    current_step: int
    kaiten_user_id: int
    questionnaire_id: Optional[int] = None  # Будет определен автоматически по board_id
    board_id: int  # Обязательный параметр для определения анкеты
    # Добавляем данные пользователя для автосоздания
    user_name: Optional[str] = None
    user_email: Optional[str] = None
    user_login: Optional[str] = None

router = APIRouter(prefix="/api/forms", tags=["forms"])

@router.post("/questionnaire/{kaiten_card_id}/save")
async def save_questionnaire_answers(
    kaiten_card_id: int,
    request: SaveQuestionnaireRequest,
    x_kaiten_token: str = Header(...),
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """Сохранить ответы на вопросы анкеты"""
    try:
        print(f"\n🔵 === BACKEND: ПОЛУЧИЛИ ЗАПРОС (v2.0 с обновлением Kaiten) ===")
        print(f"  kaiten_card_id: {kaiten_card_id}")
        print(f"  current_step: {request.current_step}")
        print(f"  kaiten_user_id: {request.kaiten_user_id}")
        print(f"  board_id: {request.board_id}")
        print(f"  Количество ответов: {len(request.answers)}")
        
        for question_id, answer_data in request.answers.items():
            if isinstance(answer_data, dict):
                print(f"    Вопрос {question_id}: value='{answer_data.get('value', '')}', guid='{answer_data.get('guid', '')}'")
            else:
                print(f"    Вопрос {question_id}: value='{answer_data}'")
        
        answer_service = AnswerService(db)
        
        # Получаем ID анкеты для доски через board_settings
        from services.board_settings_service import BoardSettingsService
        board_service = BoardSettingsService(db)
        
        actual_questionnaire_id = board_service.get_questionnaire_for_board(request.board_id)
        if not actual_questionnaire_id:
            raise HTTPException(
                status_code=404,
                detail=f"Не найдена настройка анкеты для доски {request.board_id}"
            )
        
        # Определяем режим работы: обычное сохранение или миграция
        is_migration = request.questionnaire_id is not None
        old_questionnaire_id = request.questionnaire_id  # Старый ID для маппинга
        
        if is_migration:
            print(f"  🔄 МИГРАЦИЯ: Переход со старого опросника на новый")
            print(f"  📌 Старый questionnaire_id (из фронта): {old_questionnaire_id}")
            print(f"  📌 Новый questionnaire_id (из board_settings): {actual_questionnaire_id}")
            questionnaire_id = actual_questionnaire_id  # Журнал создаем с НОВЫМ ID
        else:
            questionnaire_id = actual_questionnaire_id
            print(f"  questionnaire_id (из board_settings): {questionnaire_id}")
        
        # Получаем или создаем пользователя
        user = answer_service.get_or_create_user(
            kaiten_user_id=request.kaiten_user_id,
            name=request.user_name or f"User {request.kaiten_user_id}",
            email=request.user_email,
            login=request.user_login
        )
        print(f"  👤 Пользователь: ID={user.id}, kaiten_user_id={user.kaiten_user_id}, name='{user.name}'")
        
        # Получаем или создаем журнал ответов с НОВЫМ questionnaire_id
        journal = answer_service.create_journal(kaiten_card_id, questionnaire_id, user.id)
        print(f"  📋 Журнал ID: {journal.id}, questionnaire_id: {journal.questionnaire_id}")
        
        # Убеждаемся, что журнал зафиксирован в БД
        try:
            answer_service.commit()
        except Exception:
            try:
                answer_service.rollback()
            except:
                pass
        
        # ОПТИМИЗИРОВАННОЕ сохранение ответов (3 запроса вместо N*5)
        answers_dict = request.answers
        print(f"\n🔵 === BACKEND: МАССОВОЕ СОХРАНЕНИЕ ОТВЕТОВ ===")
        print(f"  Получено ответов для обработки: {len(answers_dict)}")
        
        # 🔄 ЕСЛИ МИГРАЦИЯ - перемаппим question_num из старых в новые
        if is_migration:
            print(f"\n🔄 === НАЧИНАЕМ ПЕРЕМАППИНГ QUESTION_NUM ===")
            print(f"  Старый questionnaire_id: {old_questionnaire_id}")
            print(f"  Новый questionnaire_id: {questionnaire_id}")
            
            # Получаем маппинг старых question_num -> новые question_num по question_text
            from models.database import QuestionnaireQuestion
            
            # Загружаем старые вопросы (по question_num из answers_dict)
            old_question_nums = [int(qnum) for qnum in answers_dict.keys()]
            old_questions = db.query(QuestionnaireQuestion).filter(
                QuestionnaireQuestion.questionnaire_id == old_questionnaire_id,
                QuestionnaireQuestion.question_num.in_(old_question_nums)
            ).all()
            
            # Создаем маппинг: text -> старый question_num
            old_text_to_num = {q.text: q.question_num for q in old_questions}
            print(f"  📋 Найдено {len(old_questions)} старых вопросов")
            
            # Загружаем новые вопросы из актуального опросника
            new_questions = db.query(QuestionnaireQuestion).filter(
                QuestionnaireQuestion.questionnaire_id == questionnaire_id
            ).all()
            
            # Создаем маппинг: text -> новый question_num
            new_text_to_num = {q.text: q.question_num for q in new_questions}
            print(f"  📋 Найдено {len(new_questions)} новых вопросов")
            
            # Перемаппим ключи в answers_dict: старый question_num -> новый question_num
            remapped_answers = {}
            for old_qnum_str, answer_data in answers_dict.items():
                old_qnum = int(old_qnum_str)
                
                # Находим text старого вопроса
                old_question = next((q for q in old_questions if q.question_num == old_qnum), None)
                if not old_question:
                    print(f"  ⚠️ Старый вопрос {old_qnum} не найден, пропускаем")
                    continue
                
                # Находим новый question_num по тому же text
                new_qnum = new_text_to_num.get(old_question.text)
                if new_qnum is None:
                    print(f"  ⚠️ Вопрос '{old_question.text}' не найден в новом опроснике, пропускаем")
                    continue
                
                remapped_answers[str(new_qnum)] = answer_data
                print(f"  ✅ Перемаппили: {old_qnum} → {new_qnum} ('{old_question.text}')")
            
            answers_dict = remapped_answers
            print(f"  🎉 Перемаппинг завершен: {len(answers_dict)} ответов готовы к сохранению\n")
        
        # Валидация ответов перед сохранением (required + regex из анкеты)
        questionnaire_service = QuestionnaireService(db)
        validation_rules = questionnaire_service.get_validation_rules_for_questionnaire(questionnaire_id)
        if validation_rules:
            is_valid, validation_errors = AnswerValidator.validate(answers_dict, validation_rules)
            if not is_valid:
                print(f"  ⚠️ Ошибки валидации: {validation_errors}")
                return JSONResponse(
                    status_code=422,
                    content={
                        "detail": "Ошибки валидации",
                        "errors": validation_errors,
                    },
                )
        
        # Используем оптимизированный batch-метод
        save_result = answer_service.save_answers_batch_optimized(
            journal_id=journal.id,
            answers_dict=answers_dict,
            user_id=user.id
        )
        
        if not save_result['success']:
            print(f"❌ Ошибка массового сохранения: {save_result.get('error')}")
            return JSONResponse(
                status_code=500,
                content={'success': False, 'error': save_result.get('error', 'Unknown error')}
            )
        
        saved_count = save_result['saved_answers']
        print(f"  ✅ {save_result['message']}")
        
        # Используем current_step из запроса - фронтенд точно знает где находится пользователь
        # НЕ пересчитываем на основе БД, так как get_completed_steps возвращает step_num, а не порядковые номера
        next_step = request.current_step
        print(f"  📊 Используем current_step из запроса: {next_step}")
        
        # Обновляем текущий шаг в журнале
        answer_service.update_journal_step(journal.id, next_step)
        
        answer_service.commit()
        
        print(f"\n🔵 === BACKEND: ЗАВЕРШЕНИЕ ===")
        print(f"  Сохранено ответов: {saved_count}")
        print(f"  Текущий шаг обновлен на: {next_step}")
        print(f"  Транзакция зафиксирована")
        print(f"  🔍 DEBUG: Переходим к обновлению описания Kaiten...")
        
        # 📝 ОБНОВЛЕНИЕ ОПИСАНИЯ КАРТОЧКИ В KAITEN
        try:
            print(f"\n📝 === ОБНОВЛЕНИЕ ОПИСАНИЯ КАРТОЧКИ KAITEN ===")
            print(f"  🔍 Начинаем формирование markdown таблицы...")
            
            # Форматируем ответы в markdown таблицу (используя кэш!)
            markdown_table = answer_service.format_answers_as_markdown(
                answers_dict=answers_dict,
                questionnaire_id=questionnaire_id,
                board_id=request.board_id  # Передаем board_id для получения из кэша
            )
            
            if markdown_table:
                print(f"  ✅ Сформирована таблица ({len(markdown_table)} символов)")
                print(f"  🔍 Импортируем необходимые модули...")
                
                # Обновляем карточку через Kaiten API
                from services.kaiten_api_service import KaitenApiService
                from services.auth_manager import AuthManager
                from core.auth.UserTokenManager import UserTokenManager
                
                print(f"  🔍 Расшифровываем токен...")
                # Расшифровываем токен (он зашифрован через Fernet)
                token_manager = UserTokenManager()
                try:
                    decrypted_token = token_manager.decrypt_token(x_kaiten_token)
                    print(f"  🔑 DEBUG: Токен расшифрован успешно")
                except Exception as e:
                    print(f"  ❌ Ошибка расшифровки токена: {e}")
                    decrypted_token = x_kaiten_token  # Fallback на оригинальный
                
                # Создаем auth_manager с расшифрованным токеном
                auth_manager = AuthManager()
                auth_manager.set_user_token(decrypted_token)
                
                kaiten_service = KaitenApiService(auth_manager)
                
                # Определяем Kaiten домен (из env или дефолтный)
                import os
                kaiten_domain = os.getenv('KAITEN_DOMAIN', 'company.kaiten.ru')
                kaiten_service.set_base_url(kaiten_domain)
                
                # Обновляем описание карточки
                update_success = kaiten_service.update_card_description(
                    card_id=kaiten_card_id,
                    description=markdown_table
                )
                
                if update_success:
                    print(f"  ✅ Описание карточки {kaiten_card_id} успешно обновлено в Kaiten")
                else:
                    print(f"  ⚠️ Не удалось обновить описание карточки {kaiten_card_id} в Kaiten")
            else:
                print(f"  ⚠️ Пустая таблица, описание карточки не обновляется")
                
        except Exception as e:
            # Не падаем, если обновление Kaiten не удалось
            import traceback
            print(f"  ⚠️ Ошибка обновления описания карточки в Kaiten: {str(e)}")
            print(f"  📊 Traceback:\n{traceback.format_exc()}")
            from core.logging_config import get_logger
            log = get_logger(__name__)
            log.error(f"Не удалось обновить описание карточки {kaiten_card_id} в Kaiten: {str(e)}", exc_info=True)

        # Присвоение метки карточке по ответу на вопрос «Укажите функцию (тег)»
        try:
            import os
            from services.card_tag_service import extract_tag_value_from_answers
            tag_value = extract_tag_value_from_answers(
                questionnaire_service, questionnaire_id, answers_dict
            )
            if tag_value:
                from services.kaiten_api_service import KaitenApiService
                from services.auth_manager import AuthManager
                from core.auth.UserTokenManager import UserTokenManager
                token_manager = UserTokenManager()
                try:
                    decrypted_token = token_manager.decrypt_token(x_kaiten_token)
                except Exception:
                    decrypted_token = x_kaiten_token
                auth_manager = AuthManager()
                auth_manager.set_user_token(decrypted_token)
                kaiten_service = KaitenApiService(auth_manager)
                kaiten_domain = os.getenv("KAITEN_DOMAIN", "company.kaiten.ru")
                kaiten_service.set_base_url(kaiten_domain)
                if kaiten_service.add_card_tag(kaiten_card_id, tag_value):
                    print(f"  Метка '{tag_value}' присвоена карточке {kaiten_card_id}")
                else:
                    print(f"  Не удалось присвоить метку '{tag_value}' карточке {kaiten_card_id}")
        except Exception as tag_err:
            from core.logging_config import get_logger
            get_logger(__name__).warning(
                "Присвоение метки карточке %s пропущено: %s", kaiten_card_id, tag_err
            )

        result = {
            "success": True,
            "message": "Ответы сохранены успешно",
            "saved_answers": saved_count
        }
        
        print(f"  Возвращаем результат: {result}")
        return result
        
    except Exception as e:
        import traceback
        from core.logging_config import get_logger
        log = get_logger(__name__)
        log.error(f"Ошибка сохранения ответов: {str(e)}")
        log.error(f"Traceback: {traceback.format_exc()}")
        try:
            answer_service.rollback()
        except:
            pass
        raise HTTPException(status_code=500, detail=f"Ошибка сохранения: {str(e)}")


@router.get("/questionnaire/{kaiten_card_id}/answers")
async def get_questionnaire_answers(
    kaiten_card_id: int,
    kaiten_user_id: int = Query(..., description="ID пользователя в Kaiten"),
    db: Session = Depends(get_db),
    current_user: Users = Depends(verify_kaiten_token)
):
    """
    Получение ответов пользователя на анкету по kaiten_card_id
    """
    try:
        print(f"[INFO] GET answers для kaiten_card_id={kaiten_card_id}, user={kaiten_user_id}")
        
        # Проверяем доступность базы данных
        from services.background_data_loader import background_loader
        db_available = await background_loader._check_database_connection()
        
        if not db_available:
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "База данных не доступна, обратитесь к администратору!",
                    "error_type": "DATABASE_UNAVAILABLE",
                    "user_message": "База данных не доступна, обратитесь к администратору!",
                    "kaiten_card_id": kaiten_card_id,
                    "timestamp": __import__('datetime').datetime.now().isoformat()
                }
            )
        
        # 🚀 ОПТИМИЗАЦИЯ: Используем оптимизированный метод из AnswerService
        from services.answer_service import AnswerService
        answer_service = AnswerService(db)
        
        # Получаем questionnaire_id из последнего журнала
        existing_journal = db.query(JournalAnswers).filter(
            JournalAnswers.kaiten_card_id == kaiten_card_id
        ).order_by(JournalAnswers.created_at.desc()).first()
        
        if not existing_journal:
            return {
                "kaiten_card_id": kaiten_card_id,
                "kaiten_user_id": kaiten_user_id,
                "current_answers": {},
                "status": "no_data",
                "message": "Нет ответов для данной карточки"
            }
        
        # Получаем ответы пользователя через оптимизированную view с фильтром по questionnaire_id
        answers = answer_service.get_latest_answers_for_card(kaiten_card_id, existing_journal.questionnaire_id)
        
        return {
            "kaiten_card_id": kaiten_card_id,
            "kaiten_user_id": kaiten_user_id,
            "current_answers": answers,
            "status": "success",
            "message": "API endpoint works, but logic needs improvement"
        }
        
    except Exception as e:
        import traceback
        from core.logging_config import get_logger
        log = get_logger(__name__)
        log.error(f"Ошибка получения ответов: {str(e)}")
        log.error(f"Traceback: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Ошибка получения ответов: {str(e)}")