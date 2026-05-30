"""
Менеджер токенов пользователей для Kaiten HR Addon
Обеспечивает безопасную работу с API токенами пользователей
"""

import os
import httpx
import asyncio
from typing import Optional, Dict, Any
from datetime import datetime, timedelta
from cryptography.fernet import Fernet
import base64
import hashlib

class UserTokenManager:
    """
    Управление токенами пользователей согласно ТЗ.
    Использует LocalStorage на фронтенде и валидацию через Kaiten API.
    """
    
    def __init__(self):
        """Инициализация менеджера токенов"""
        self.kaiten_api_base = "https://{domain}.kaiten.ru/api/v1"
        self.rate_limit = int(os.getenv('KAITEN_RATE_LIMIT_PER_SECOND', 5))
        self.timeout = int(os.getenv('KAITEN_TIMEOUT_SECONDS', 30))
        self.retry_attempts = int(os.getenv('KAITEN_RETRY_ATTEMPTS', 3))
        
        # Генерируем ключ шифрования на основе секрета
        secret = os.getenv('SECRET_KEY')
        if not secret:
            raise ValueError("SECRET_KEY environment variable is required")
        key = hashlib.sha256(secret.encode()).digest()
        self.cipher = Fernet(base64.urlsafe_b64encode(key))
    
    def encrypt_token(self, token: str) -> str:
        """Шифрование токена для безопасного хранения"""
        try:
            return self.cipher.encrypt(token.encode()).decode()
        except Exception as e:
            raise ValueError(f"Ошибка шифрования токена: {str(e)}")
    
    def decrypt_token(self, encrypted_token: str) -> str:
        """Расшифровка токена"""
        try:
            return self.cipher.decrypt(encrypted_token.encode()).decode()
        except Exception as e:
            raise ValueError(f"Ошибка расшифровки токена: {str(e)}")
    
    async def validate_token(self, token: str, domain: str) -> Dict[str, Any]:
        """
        Валидация токена через Kaiten API (проверенный метод из прототипа)
        
        Args:
            token: API токен пользователя
            domain: Домен Kaiten (например, "company.kaiten.ru")
            
        Returns:
            Dict с результатом валидации и информацией о пользователе
        """
        kaiten_url = f"https://{domain}/api/v1/user-roles"
        
        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(
                    kaiten_url,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json"
                    },
                    timeout=self.timeout
                )
                
                if response.status_code == 200:
                    user_roles = response.json()
                    roles_count = len(user_roles) if isinstance(user_roles, list) else 0
                    
                    # Извлекаем user_id из первой роли (все роли принадлежат одному пользователю)
                    user_info = {}
                    if isinstance(user_roles, list) and len(user_roles) > 0:
                        first_role = user_roles[0]
                        user_info = {
                            'id': first_role.get('user_id'),
                            'full_name': first_role.get('user', {}).get('full_name', 'Unknown User'),
                            'email': first_role.get('user', {}).get('email'),
                            'username': first_role.get('user', {}).get('username')
                        }
                    
                    # Если не удалось извлечь из ролей, пробуем альтернативный endpoint
                    if not user_info.get('id'):
                        try:
                            # Пробуем /api/v1/users/current или /api/v1/me
                            for endpoint in ['users/current', 'me']:
                                user_url = f"https://{domain}/api/v1/{endpoint}"
                                user_response = await client.get(
                                    user_url,
                                    headers={
                                        "Authorization": f"Bearer {token}",
                                        "Content-Type": "application/json"
                                    },
                                    timeout=self.timeout
                                )
                                
                                if user_response.status_code == 200:
                                    user_data = user_response.json()
                                    user_info = {
                                        'id': user_data.get('id'),
                                        'full_name': user_data.get('full_name', 'Unknown User'),
                                        'email': user_data.get('email'),
                                        'username': user_data.get('username')
                                    }
                                    break
                        except Exception as e:
                            print(f"⚠️ Не удалось получить user info через альтернативные endpoints: {e}")
                    
                    return {
                        "valid": True,
                        "roles_count": roles_count,
                        "user_info": user_info,
                        "domain": domain,
                        "validated_at": datetime.utcnow().isoformat()
                    }
                    
                elif response.status_code in [401, 403]:
                    return {
                        "valid": False,
                        "error": "Токен некорректен или истек",
                        "status_code": response.status_code
                    }
                else:
                    return {
                        "valid": False,
                        "error": f"Ошибка API Kaiten: {response.status_code}",
                        "status_code": response.status_code
                    }
                    
            except httpx.RequestError as e:
                return {
                    "valid": False,
                    "error": f"Ошибка сети: {str(e)}",
                    "status_code": 0
                }
            except Exception as e:
                return {
                    "valid": False,
                    "error": f"Неожиданная ошибка: {str(e)}",
                    "status_code": 0
                }
    
    def validate_token_format(self, token: str) -> Dict[str, Any]:
        """
        Проверка формата токена (клиентская валидация)
        
        Args:
            token: Токен для проверки
            
        Returns:
            Dict с результатом проверки формата
        """
        if not token or not token.strip():
            return {
                "valid": False,
                "error": "Токен не может быть пустым"
            }
        
        token = token.strip()
        
        # Проверка минимальной длины
        if len(token) < 10:
            return {
                "valid": False,
                "error": "Токен слишком короткий (минимум 10 символов)"
            }
        
        # Проверка допустимых символов (как в прототипе)
        import re
        if not re.match(r'^[a-zA-Z0-9._-]+$', token):
            return {
                "valid": False,
                "error": "Токен может содержать только буквы, цифры, точки, дефисы и подчеркивания"
            }
        
        return {
            "valid": True,
            "message": "Формат токена корректен"
        }
    
    def extract_domain_from_context(self, kaiten_context: Optional[Dict] = None) -> str:
        """
        Извлечение домена из контекста Kaiten или URL
        
        Args:
            kaiten_context: Контекст от Kaiten SDK (если доступен)
            
        Returns:
            Домен в формате "company.kaiten.ru"
        """
        # TODO: Получить домен из Kaiten SDK контекста
        # Пока используем заглушку - в реальности будет извлекаться из контекста
        return os.getenv('KAITEN_DOMAIN', 'company.kaiten.ru')
    
    async def save_user_token(self, user_id: int, token: str, domain: str) -> Dict[str, Any]:
        """
        Сохранение валидного токена пользователя
        
        Args:
            user_id: ID пользователя в Kaiten (число)
            token: Валидный API токен
            domain: Домен Kaiten
            
        Returns:
            Dict с результатом сохранения
        """
        try:
            # Шифруем токен
            encrypted_token = self.encrypt_token(token)
            
            # Формируем данные для сохранения в LocalStorage
            token_data = {
                "encrypted_token": encrypted_token,
                "domain": domain,
                "user_id": user_id,
                "created_at": datetime.utcnow().isoformat(),
                "last_validated": datetime.utcnow().isoformat()
            }
            
            return {
                "success": True,
                "token_data": token_data,
                "message": "Токен успешно сохранен"
            }
            
        except Exception as e:
            return {
                "success": False,
                "error": f"Ошибка сохранения токена: {str(e)}"
            }
    
    def get_user_token_from_storage(self, storage_data: Dict[str, Any]) -> Optional[str]:
        """
        Получение расшифрованного токена из данных LocalStorage
        
        Args:
            storage_data: Данные из LocalStorage
            
        Returns:
            Расшифрованный токен или None при ошибке
        """
        try:
            encrypted_token = storage_data.get("encrypted_token")
            if not encrypted_token:
                return None
                
            return self.decrypt_token(encrypted_token)
            
        except Exception:
            # Токен поврежден или ключ изменился
            return None
