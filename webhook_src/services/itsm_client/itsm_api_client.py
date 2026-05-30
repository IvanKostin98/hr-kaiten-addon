import requests
import json
from core.config import settings
from loguru import logger

class ITSMAPI:
    """Универсальный клиент для работы с ITSM API"""
    
    def __init__(self, token: str = None, base_url: str = None):
        # Используем ваши названия переменных
        self.token = token or settings.itsm_token
        self.base_url = base_url or settings.itsm_base_url
        
        logger.info(f"🔗 ITSM API клиент инициализирован:")
        logger.info(f"   URL: {self.base_url}")
        logger.info(f"   Токен: {'установлен' if self.token else 'НЕ установлен'}")
    
    def call(self, method: str, **params):
        """Вызвать любой метод API"""
        data = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": 0
        }
        
        print(f"🔍 Отправляем запрос к {self.base_url}")
        print(f"📤 Метод: {method}")
        print(f"📦 Параметры метода: {params}")
        
        response = requests.post(
            self.base_url,  # Должно быть: https://itsm.example.com/sd/services/rest/exec-post
            params={
                "accessKey": self.token,
                "func": "modules.jsonRpc.process",
                "params": "request,response,user",  # ФИКСИРОВАННАЯ строка для API
                "raw": "true"
            },
            json=data,
            timeout=30
        )
        
        print(f"📥 Получен ответ: {response.status_code}")
        
        if response.status_code == 200:
            result = response.json()
            if result.get("error"):
                print(f"❌ API error: {result['error']}")
                return None
            return result.get("result")
        else:
            print(f"❌ HTTP error {response.status_code}: {response.text[:200]}")
            return None
    
    # ========== УНИВЕРСАЛЬНЫЕ МЕТОДЫ ==========
    
    def create(self, fqn: str, attrs: dict, view=None):
        """Создать объект"""
        if view is None:
            view = ["UUID", "number", "title", "state"]
        return self.call("create", fqn=fqn, attrs=attrs, view=view)
    
    def find(self, fqn: str, query: dict, limit: int = 100, view=None):
        """Найти объекты"""
        if view is None:
            view = ["UUID", "number", "title", "state", "shortDescr"]
        return self.call(
            "find", 
            fqn=fqn, 
            query=query, 
            limit=limit, 
            offset=0, 
            ignoreCase=True, 
            view=view
        )
    
    def get(self, uuid: str, view=None):
        """Получить объект по UUID"""
        if view is None:
            view = ["UUID", "number", "title", "state", "shortDescr", "descriptionRTF"]
        return self.call("get", uuid=uuid, view=view)
    
    def delete(self, uuid: str = None, fqn: str = None, query: dict = None):
        """Удалить объект"""
        if uuid:
            return self.call("delete", uuid=uuid)
        elif fqn and query:
            return self.call("delete", fqn=fqn, query=query)
        return False
    
    # ========== СПЕЦИФИЧНЫЕ ДЛЯ ЗАЯВОК ==========
    
    def create_ticket(self, attrs: dict, ticket_type: str = "request"):
        """Создать заявку"""
        fqn = f"serviceCall${ticket_type}"
        print(f"Создаём заявку типа {ticket_type} с атрибутами:")
        for key, value in attrs.items():
            print(f"  {key}: {value}")
        return self.create(fqn, attrs)
    
    def find_tickets(self, query: dict, limit: int = 100):
        """Найти заявки"""
        return self.find("serviceCall", query, limit)
    
    def get_ticket(self, uuid: str):
        """Получить заявку"""
        return self.get(uuid)
    
    def delete_ticket(self, uuid: str = None, number: str = None):
        """Удалить заявку"""
        if uuid:
            return self.delete(uuid=uuid)
        elif number:
            return self.delete(fqn="serviceCall", query={"number": number})
        return False
    
    def test_connection(self):
        """Тест подключения к API"""
        try:
            cid = settings.itsm_client_employee
            if not str(cid).startswith("employee$"):
                cid = f"employee${cid}"
            result = self.call("get", uuid=cid)
            return result is not None
        except Exception as e:
            print(f"Ошибка подключения: {e}")
            return False