from .itsm_api_client import ITSMAPI
from core.config import settings

class ITSMActions:
    """Функции для наших конкретных задач - с параметрами из VBA"""
    
    def __init__(self, token: str = None):
        self.api = ITSMAPI(token)

    @staticmethod
    def _normalize_observers(observers):
        """
        Приводим observers к формату списка UUID:
        ["employee$..."].
        """
        if not observers:
            return []
        normalized = []
        for item in observers:
            if isinstance(item, str):
                if item.startswith("employee$"):
                    normalized.append(item)
                continue
            if isinstance(item, dict):
                uuid = str(item.get("UUID", "")).strip()
                if uuid.startswith("employee$"):
                    normalized.append(uuid)
        return normalized
    
    # ========== 1. СОЗДАНИЕ УЧЁТНОЙ ЗАПИСИ (Prava) ==========
    
    def create_account_request(self, employee_id: str, data: dict):
        """
        Создать заявку на учётную запись (тип Prava)
        Аналог первого макроса VBA
        """
        # Парсим ФИО как в VBA
        full_name_parts = data['full_name'].split()
        last_name = full_name_parts[0] if len(full_name_parts) > 0 else ""
        first_name = full_name_parts[1] if len(full_name_parts) > 1 else ""
        patronymic = full_name_parts[2] if len(full_name_parts) > 2 else ""
        
        # ✅ ИСПОЛЬЗУЕМ ПЕРЕДАННОЕ ОПИСАНИЕ ИЛИ СОЗДАЕМ СТАНДАРТНОЕ
        description = data.get('description', self._get_account_description(data))
        
        # Формируем атрибуты ТОЧНО как в VBA для Prava
        attrs = {
            # Обязательные поля из VBA (для прав)
            "agreement": settings.itsm_agreement,
            "wayAddressing": settings.itsm_way_addressing,
            "service": settings.itsm_service_prava,  # Служба для прав
            
            # Данные сотрудника
            "fio": last_name,                        # Фамилия
            "name": first_name,                      # Имя
            "patronymic": patronymic,                # Отчество
            "position": data['position'],            # Должность
            "subdivision": data['department'],       # Подразделение
            "contactnumber": data.get('phone', ''),  # Телефон
            
            # Контактные данные (как в VBA)
            "advisoryEmpl": settings.itsm_advisory_employee,  # Консультант
            "clientEmail": settings.itsm_hr_email,           # Email клиента
            "client": settings.itsm_client_employee,         # Клиент (HR система)
            "clientName": settings.itsm_client_name,         # Имя клиента
            
            # Чекбоксы (как в VBA)
            "Email": data.get('need_email', True),   # Email (True/False)
            "Account": data.get('need_account', True),  # Учетная запись
            
            # Дополнительные поля
            "shortDescr": f"Создание учётной записи для {data['full_name']}",
            "descriptionRTF": description.strip(),  # ✅ ИСПОЛЬЗУЕМ НАШЕ ОПИСАНИЕ
            "clientEmployee": settings.itsm_client_employee
        }

        observers = self._normalize_observers(data.get("observers"))
        if observers:
            attrs["observers"] = observers
        
        # ✅ ТОЛЬКО ЕСЛИ локация передана и она валидная - добавляем в атрибуты
        location = data.get('location')
        if location and location is not False and location.startswith("Mestopolojenie$"):
            attrs["location"] = location
        
        return self.api.create_ticket(attrs, ticket_type=settings.itsm_ticket_type_prava)
    
    # ========== 2. ЗАПРОС ОБОРУДОВАНИЯ (change) ==========
    
    def create_equipment_request(self, employee_id: str, data: dict):
        """
        Создать заявку на оборудование (тип change)
        Используем другую услугу из конфигурации (ITSM_SERVICE_EQUIPMENT).
        """
        # Формируем тему и описание
        subject = f"Запрос оборудования: {data['equipment']} для сотрудника"
        description = data.get('description', f"""
        <p><strong>Оборудование:</strong> {data['equipment']}</p>
        <p><strong>Количество:</strong> {data['quantity']}</p>
        <p><strong>Причина:</strong> {data['reason']}</p>
        <p><strong>Требуется к:</strong> {data.get('needed_by', 'ASAP')}</p>
        """)
        
        # Атрибуты для оборудования (другая услуга!)
        attrs = {
            # Основные поля (другая услуга!)
            "agreement": settings.itsm_agreement,
            "wayAddressing": settings.itsm_way_addressing,
            "service": settings.itsm_service_equipment,
            
            # Контактные данные
            "clientEmail": settings.itsm_hr_email,
            "client": settings.itsm_client_employee,
            "clientName": settings.itsm_client_name,
            
            # Поля заявки
            "shortDescr": subject,
            "descriptionRTF": description.strip(),
            "clientEmployee": settings.itsm_client_employee,
        }

        observers = self._normalize_observers(data.get("observers"))
        if observers:
            attrs["observers"] = observers
        
        # ✅ ТОЛЬКО ЕСЛИ локация передана и она валидная - добавляем в атрибуты
        location = data.get('location')
        if location and location is not False and location.startswith("Mestopolojenie$"):
            attrs["location"] = location
        
        # Тип заявки задаётся в config (по умолчанию change — см. ITSM + услугу).
        return self.api.create_ticket(
            attrs, ticket_type=settings.itsm_ticket_type_equipment
        )
    
    # ========== ВСПОМОГАТЕЛЬНЫЕ МЕТОДЫ ==========
    
    def _get_account_description(self, data: dict) -> str:
        """Формируем описание для учетной записи"""
        return f"""
        <p><strong>Дата выхода на работу:</strong> {data.get('start_date', 'не указана')}</p>
        <p><strong>Логин:</strong> {data.get('login', 'не указан')}</p>
        <p><strong>Email:</strong> {data.get('email', 'не указан')}</p>
        <p><strong>Должность:</strong> {data.get('position', 'не указана')}</p>
        <p><strong>Подразделение:</strong> {data.get('department', 'не указано')}</p>
        <p><strong>Телефон:</strong> {data.get('phone', 'не указан')}</p>
        <p><strong>Локация:</strong> {data.get('location', 'не указана')}</p>
        """
    
    # ========== ПОИСК ==========
    
    def find_account_requests(self, employee_id: str):
        """Найти заявки на учётные записи сотрудника"""
        return self.api.find_tickets({
            "clientEmployee": f"employee${employee_id}",
            "service": settings.itsm_service_prava  # Ищем по услуге для прав
        }, limit=20)
    
    def find_equipment_requests(self, employee_id: str):
        """Найти заявки на оборудование сотрудника"""
        return self.api.find_tickets({
            "clientEmployee": f"employee${employee_id}",
            "service": settings.itsm_service_equipment  # Ищем по услуге для оборудования
        }, limit=20)
    
    # ========== ОБЩИЕ МЕТОДЫ ==========
    
    def get_ticket_link(self, ticket_uuid: str):
        """Получить ссылку на заявку"""
        uuid_encoded = ticket_uuid.replace('$', '%24')
        return f"{settings.itsm_portal_base_url}/#view:serviceCall${uuid_encoded}"
    
    def test_connection(self, employee_id: str = "10000001"):
        """Проверить подключение"""
        result = self.api.get(f"employee${employee_id}")
        return result is not None