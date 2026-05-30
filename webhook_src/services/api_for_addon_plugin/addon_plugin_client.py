"""
Клиент для работы с addon_plugin API
"""

import asyncio
import json
import os
from typing import Any, Dict, Optional, Tuple, Union

import aiohttp
from aiohttp import ClientConnectorError, ServerConnectionError
from loguru import logger

from core.config import settings

# Повтор при старте Docker (uvicorn ещё не слушает) или кратковременный рестарт аддона
_CONNECT_RETRY_DELAYS_SEC = (0.0, 0.75, 2.0, 4.0)
_CLIENT_TIMEOUT = aiohttp.ClientTimeout(total=120)


class AddonPluginClient:
    """Клиент для взаимодействия с addon_plugin API"""
    
    def __init__(self):
        # URL addon_plugin сервиса
        # По умолчанию используем внешний адрес, в Docker можно переопределить через ADDON_PLUGIN_URL
        self.base_url = os.getenv("ADDON_PLUGIN_URL", "http://localhost:1111")
        self.kaiten_api_key = settings.kaiten_api_key
        self._internal_service_token = (os.getenv("ADDON_INTERNAL_SERVICE_TOKEN") or "").strip()
        
        if not self.kaiten_api_key:
            logger.warning("⚠️ KAITEN_API_KEY не установлен, запросы к addon_plugin могут не работать")
    
    def _get_headers(self) -> Dict[str, str]:
        """Получить заголовки для запросов"""
        headers: Dict[str, str] = {
            "Content-Type": "application/json",
            "x-kaiten-token": self.kaiten_api_key,
        }
        if self._internal_service_token:
            headers["X-Addon-Internal-Token"] = self._internal_service_token
        return headers

    async def _http_get(
        self, url: str, params: Optional[Dict[str, Any]] = None
    ) -> Optional[Tuple[int, str]]:
        headers = self._get_headers()
        last_exc: Optional[BaseException] = None
        for attempt, delay in enumerate(_CONNECT_RETRY_DELAYS_SEC):
            if delay:
                await asyncio.sleep(delay)
            try:
                async with aiohttp.ClientSession(timeout=_CLIENT_TIMEOUT) as session:
                    async with session.get(url, headers=headers, params=params) as response:
                        text = await response.text()
                        return response.status, text
            except (ClientConnectorError, ServerConnectionError, asyncio.TimeoutError, OSError) as e:
                last_exc = e
                logger.warning(
                    f"⚠️ Нет соединения с addon_plugin ({url}), "
                    f"попытка {attempt + 1}/{len(_CONNECT_RETRY_DELAYS_SEC)}: {e}"
                )
        logger.error(f"❌ addon_plugin недоступен после повторов: {last_exc}")
        return None

    async def _http_post_json(self, url: str, payload: Dict[str, Any]) -> Optional[Tuple[int, str]]:
        headers = self._get_headers()
        last_exc: Optional[BaseException] = None
        for attempt, delay in enumerate(_CONNECT_RETRY_DELAYS_SEC):
            if delay:
                await asyncio.sleep(delay)
            try:
                async with aiohttp.ClientSession(timeout=_CLIENT_TIMEOUT) as session:
                    async with session.post(url, json=payload, headers=headers) as response:
                        text = await response.text()
                        return response.status, text
            except (ClientConnectorError, ServerConnectionError, asyncio.TimeoutError, OSError) as e:
                last_exc = e
                logger.warning(
                    f"⚠️ Нет соединения с addon_plugin ({url}), "
                    f"попытка {attempt + 1}/{len(_CONNECT_RETRY_DELAYS_SEC)}: {e}"
                )
        logger.error(f"❌ addon_plugin недоступен после повторов: {last_exc}")
        return None
    
    async def get_questionnaire_structure(self, questionnaire_id: int) -> Optional[Dict[str, Any]]:
        """
        Получить структуру анкеты
        
        Args:
            questionnaire_id: ID анкеты
            
        Returns:
            Структура анкеты или None при ошибке
        """
        try:
            url = f"{self.base_url}/api/questionnaires/{questionnaire_id}"
            got = await self._http_get(url)
            if got is None:
                return None
            status, error_text = got
            if status == 200:
                return json.loads(error_text)
            logger.error(f"❌ Ошибка получения структуры анкеты {questionnaire_id}: {status} - {error_text}")
            return None
        except Exception as e:
            logger.error(f"❌ Ошибка запроса структуры анкеты {questionnaire_id}: {e}")
            return None
    
    async def find_question_num_by_text(self, questionnaire_id: int, question_text: str) -> Optional[int]:
        """
        Найти question_num вопроса по его тексту
        
        Args:
            questionnaire_id: ID анкеты
            question_text: Текст вопроса (например, "Эл. почта новичка")
            
        Returns:
            question_num или None если не найден
        """
        structure = await self.get_questionnaire_structure(questionnaire_id)
        if not structure:
            return None
        
        # Ищем вопрос в структуре
        # Структура может содержать steps с questions внутри
        steps = structure.get("steps", [])
        for step in steps:
            questions = step.get("questions", [])
            for question in questions:
                if question.get("text", "").strip() == question_text.strip():
                    # Может быть questionNumber или question_num
                    question_num = question.get("questionNumber") or question.get("question_num")
                    if question_num:
                        logger.info(f"✅ Найден вопрос '{question_text}' с question_num={question_num}")
                        return question_num
        
        # Если структура плоская (старый формат)
        questions = structure.get("questions", [])
        for question in questions:
            if question.get("text", "").strip() == question_text.strip():
                question_num = question.get("questionNumber") or question.get("question_num")
                if question_num:
                    logger.info(f"✅ Найден вопрос '{question_text}' с question_num={question_num}")
                    return question_num
        
        logger.warning(f"⚠️ Вопрос '{question_text}' не найден в анкете {questionnaire_id}")
        return None
    
    async def find_question_num_by_text_from_board(self, board_id: int, question_text: str) -> Optional[int]:
        """
        Найти question_num вопроса по его тексту через board_id (использует bundle/complete)
        
        Args:
            board_id: ID доски
            question_text: Текст вопроса (например, "Эл. почта новичка")
            
        Returns:
            question_num или None если не найден
        """
        try:
            url = f"{self.base_url}/api/questionnaires/bundle/complete"
            params = {"board_id": board_id}
            got = await self._http_get(url, params=params)
            if got is None:
                return None
            status, error_text = got
            if status != 200:
                logger.error(f"❌ Ошибка получения bundle для доски {board_id}: {status} - {error_text}")
                return None
            bundle = json.loads(error_text)

            # Ищем вопрос в bundle
            questionnaire = bundle.get("questionnaire", {})
            steps = questionnaire.get("steps", [])

            # Логируем все доступные вопросы для отладки
            all_questions = []
            for step in steps:
                questions = step.get("questions", [])
                for question in questions:
                    q_text = question.get("text", "")
                    q_num = question.get("questionNumber") or question.get("question_num")
                    all_questions.append(f"  • '{q_text}' (question_num={q_num})")

            if all_questions:
                logger.debug(f"📋 Доступные вопросы в анкете для доски {board_id}:")
                for q in all_questions:
                    logger.debug(q)

            # Ищем точное совпадение
            for step in steps:
                questions = step.get("questions", [])
                for question in questions:
                    q_text = question.get("text", "").strip()
                    if q_text == question_text.strip():
                        question_num = question.get("questionNumber") or question.get("question_num")
                        if question_num:
                            logger.info(f"✅ Найден вопрос '{question_text}' с question_num={question_num} через bundle")
                            return question_num

            # Пробуем найти частичное совпадение (содержит текст)
            logger.debug(f"🔍 Точное совпадение для '{question_text}' не найдено в bundle, ищем частичное...")
            for step in steps:
                questions = step.get("questions", [])
                for question in questions:
                    q_text = question.get("text", "").strip().lower()
                    search_text = question_text.strip().lower()
                    if search_text in q_text or q_text in search_text:
                        question_num = question.get("questionNumber") or question.get("question_num")
                        if question_num:
                            logger.info(f"✅ Найден похожий вопрос '{question.get('text')}' с question_num={question_num}")
                            return question_num

            logger.debug(f"🔍 Вопрос '{question_text}' не найден в bundle для доски {board_id}, используем fallback через questionnaire_id")
            return None
        except Exception as e:
            logger.error(f"❌ Ошибка запроса bundle для доски {board_id}: {e}")
            return None
    
    async def get_board_questionnaire_id(self, board_id: int) -> Optional[int]:
        """
        Получить ID анкеты для доски через board_settings
        
        Args:
            board_id: ID доски
            
        Returns:
            questionnaire_id или None если не найден
        """
        try:
            url = f"{self.base_url}/api/board-settings/board/{board_id}/questionnaire"
            got = await self._http_get(url)
            if got is None:
                return None
            status, text = got
            if status == 200:
                data = json.loads(text)
                questionnaire_id = data.get("questionnaire_id")
                if questionnaire_id:
                    logger.info(f"✅ Найдена анкета {questionnaire_id} для доски {board_id}")
                return questionnaire_id
            logger.error(f"❌ Ошибка получения анкеты для доски {board_id}: {status}")
            return None
        except Exception as e:
            logger.error(f"❌ Ошибка запроса анкеты для доски {board_id}: {e}")
            return None
    
    async def get_questionnaire_answers(self, card_id: int, kaiten_user_id: int = 1) -> Optional[Dict[str, Any]]:
        """
        Получить текущие ответы на анкету для карточки
        
        Args:
            card_id: ID карточки в Kaiten
            kaiten_user_id: ID пользователя в Kaiten (по умолчанию 1)
            
        Returns:
            Словарь с ответами или None при ошибке
        """
        try:
            url = f"{self.base_url}/api/forms/questionnaire/{card_id}/answers"
            params = {"kaiten_user_id": kaiten_user_id}
            got = await self._http_get(url, params=params)
            if got is None:
                return {}
            status, text = got
            if status == 200:
                data = json.loads(text)
                current_answers = data.get("current_answers", {})
                logger.debug(f"📋 Получено {len(current_answers)} текущих ответов для карточки {card_id}")
                return current_answers
            if status == 404:
                logger.debug(f"📋 Нет сохраненных ответов для карточки {card_id}")
                return {}
            logger.warning(f"⚠️ Ошибка получения ответов для карточки {card_id}: {status} - {text}")
            return {}
        except Exception as e:
            logger.warning(f"⚠️ Ошибка запроса получения ответов для карточки {card_id}: {e}")
            return {}
    
    def _normalize_answer_value(self, answer: Any) -> str:
        """
        Нормализовать значение ответа: извлечь строку из словаря если нужно
        
        Args:
            answer: Ответ может быть строкой или словарем с полем 'value'
            
        Returns:
            Строковое значение ответа
        """
        if isinstance(answer, dict):
            # Если это словарь, извлекаем значение из поля 'value'
            return str(answer.get('value', ''))
        elif answer is None:
            return ''
        else:
            # Если это уже строка или другой тип, преобразуем в строку
            return str(answer)
    
    async def save_questionnaire_answer(
        self,
        card_id: int,
        board_id: int,
        question_num: int,
        answer_value: str,
        kaiten_user_id: int = 1,
        current_step: int = 1
    ) -> bool:
        """
        Сохранить ответ на вопрос анкеты (сохраняет все существующие ответы + новый)
        
        Args:
            card_id: ID карточки в Kaiten
            board_id: ID доски
            question_num: Номер вопроса
            answer_value: Значение ответа
            kaiten_user_id: ID пользователя в Kaiten (по умолчанию 1)
            current_step: Текущий шаг (по умолчанию 1)
            
        Returns:
            True если успешно, False при ошибке
        """
        try:
            # Сначала получаем все текущие ответы, чтобы не потерять их
            current_answers = await self.get_questionnaire_answers(card_id, kaiten_user_id)
            
            # Нормализуем все существующие ответы (извлекаем value из словарей)
            all_answers = {}
            if current_answers:
                for q_num, answer in current_answers.items():
                    # Извлекаем строковое значение из ответа (может быть словарь или строка)
                    normalized_value = self._normalize_answer_value(answer)
                    if normalized_value:  # Сохраняем только непустые значения
                        all_answers[str(q_num)] = normalized_value
            
            # Добавляем новый ответ
            all_answers[str(question_num)] = str(answer_value)
            
            logger.debug(f"📝 Сохраняем {len(all_answers)} ответов для карточки {card_id} (включая новый: {question_num})")
            
            url = f"{self.base_url}/api/forms/questionnaire/{card_id}/save"
            payload = {
                "answers": all_answers,
                "current_step": current_step,
                "kaiten_user_id": kaiten_user_id,
                "board_id": board_id
            }
            got = await self._http_post_json(url, payload)
            if got is None:
                return False
            status, text = got
            if status == 200:
                result = json.loads(text)
                if result.get("success"):
                    logger.info(f"✅ Ответ сохранен для карточки {card_id}, вопрос {question_num} (всего ответов: {len(all_answers)})")
                    return True
                logger.error(f"❌ Ошибка сохранения ответа: {result.get('message', 'Unknown error')}")
                return False
            logger.error(f"❌ Ошибка сохранения ответа для карточки {card_id}: {status} - {text}")
            return False
        except Exception as e:
            logger.error(f"❌ Ошибка запроса сохранения ответа для карточки {card_id}: {e}")
            return False
