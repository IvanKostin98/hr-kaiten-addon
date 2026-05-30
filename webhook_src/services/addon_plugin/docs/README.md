# Kaiten HR Addon — Документация проекта

## Обзор

**Kaiten HR Addon** — это веб-аддон для интеграции HR-анкетирования в систему Kaiten. Позволяет создавать кастомные анкеты, привязывать их к доскам Kaiten, собирать ответы от пользователей и отображать результаты в карточках.

### Основные возможности

- 🔐 **Аутентификация**: токены пользователей Kaiten, безопасное хранение в БД
- 📋 **Управление анкетами**: создание, редактирование, загрузка/выгрузка JSON
- 🎯 **Привязка к доскам**: настройка анкет для конкретных досок Kaiten
- 💾 **База данных**: PostgreSQL с оптимизированной схемой (views, indexes)
- ⚡ **Кэширование**: in-memory cache + background loader для быстрой работы
- 🔌 **REST API**: FastAPI с автодокументацией (Swagger/OpenAPI)
- 🌐 **Веб-интерфейс**: фронтенд на vanilla JS для заполнения анкет

### Технологический стек

- **Backend**: Python 3.11+, FastAPI, SQLAlchemy 2.0
- **Database**: PostgreSQL 12+ (схема `kaitenhr`, оптимизированные views)
- **Кэширование**: In-memory словари + singleton cache manager
- **Background jobs**: asyncio tasks для предзагрузки справочников
- **Frontend**: Vanilla JavaScript + HTML templates
- **Deployment**: Docker + docker-compose, uvicorn ASGI server
- **Dependency Injection**: конструкторная DI для сервисов (FastAPI Depends)

---

## Архитектура проекта

### Структура каталогов

```
kaiten-hr-addon/src/
│
├── app.py                      # Точка входа FastAPI приложения
├── init_db.py                  # Инициализация БД (схемы, таблицы, views)
├── clear_cache.py              # Утилита очистки кэша
├── requirements.txt            # Python зависимости
├── Dockerfile                  # Docker образ для приложения
├── docker-compose.yml          # Полный стек (app + PostgreSQL)
├── .env.example                # Шаблон переменных окружения
│
├── api/                        # HTTP endpoints (FastAPI роутеры)
│   ├── __init__.py
│   ├── auth_routes.py          # Аутентификация (логин/логаут)
│   ├── form_routes.py          # Сохранение и получение ответов анкет
│   ├── questionnaire_routes.py # CRUD для анкет (создание, редактирование, удаление)
│   ├── board_settings_routes.py# Привязка анкет к доскам
│   ├── kaiten_routes.py        # Интеграция с Kaiten API (spaces, boards, токены)
│   ├── reference_routes.py     # Справочники и опции для вопросов
│   ├── cache_routes.py         # Управление кэшем (статус, reload)
│   └── test_routes.py          # Dev-эндпоинты для тестирования SQL
│
├── services/                   # Бизнес-логика (DI через конструктор)
│   ├── __init__.py
│   ├── answer_service.py       # Работа с ответами (сохранение, история, журналы)
│   ├── questionnaire_service.py# Логика анкет (bundle, latest answers, timestamps)
│   ├── question_values_service.py # Загрузка опций вопросов из JSON/SQL
│   ├── board_settings_service.py # Настройки досок (какая анкета на какой доске)
│   ├── kaiten_api_service.py   # HTTP клиент для Kaiten API
│   ├── auth_manager.py         # Управление токенами пользователей
│   ├── data_cache_service.py   # In-memory кэш (singleton)
│   ├── sql_cache_manager.py    # Кэш SQL-запросов (singleton, background)
│   └── background_data_loader.py # Background tasks для предзагрузки данных
│
├── models/                     # ORM модели и БД
│   ├── __init__.py             # Экспорт всех ORM моделей
│   ├── database.py             # Настройка SQLAlchemy, get_db(), get_session()
│   └── queries.py              # DAL слой: сырые SQL-запросы и оптимизации
│
├── core/                       # Вспомогательные модули
│   ├── logging_config.py       # Настройка логирования (файл + консоль)
│   ├── security_middleware.py  # Middleware для безопасности (CORS, headers)
│   └── auth/
│       └── UserTokenManager.py # Менеджер токенов (устаревший, используйте auth_manager)
│
├── frontend/                   # Веб-интерфейс аддона
│   ├── addon.json              # Манифест аддона для Kaiten
│   ├── js/
│   │   ├── client.js           # HTTP клиент для API запросов
│   │   ├── hr-questionnaire.js # Логика заполнения анкеты
│   │   ├── hr-utils.js         # Вспомогательные функции
│   │   └── localStorage-manager.js # Работа с localStorage
│   └── views/
│       ├── hr-questionnaire.html   # Форма анкеты
│       ├── hr-board-settings.html  # Настройки досок
│       └── hr-logout.html          # Страница выхода
│
├── migrations/                 # SQL миграции (ручные или Alembic)
│   └── ... (SQL скрипты)
│
├── logs/                       # Логи приложения
│   └── kaiten_hr_addon.log
│
└── docs/                       # Документация проекта
    ├── README.md               # Этот файл
    ├── plan.md                 # План разработки и backlog
    ├── DEVELOPMENT_GUIDELINES.md # Правила разработки и code style
    └── Схема данных v3.drawio  # Диаграмма БД (draw.io)
```

---

## Слои архитектуры

### 1. API Layer (`api/`)

**Роль**: HTTP endpoints, валидация запросов, маршрутизация

**Паттерны**:
- FastAPI роутеры с декораторами `@router.get/post/put/delete`
- Dependency Injection через `db: Session = Depends(get_db)`
- Pydantic модели для request/response валидации
- Автодокументация через OpenAPI/Swagger (доступна на `/docs`)

**Ключевые endpoints**:
- `POST /api/auth/login` — аутентификация пользователя Kaiten
- `GET /api/questionnaires/bundle/complete` — получить анкету + справочники (cache-first)
- `POST /api/forms/save` — сохранить ответы пользователя
- `GET /api/forms/questionnaire/{id}/fast` — быстрая загрузка анкеты (latest answers + cached refs)
- `POST /api/cache/reload` — ручная перезагрузка кэша

### 2. Service Layer (`services/`)

**Роль**: бизнес-логика, работа с БД через ORM, интеграция с внешними API

**Паттерны**:
- Constructor Dependency Injection: `def __init__(self, db: Session)`
- Все сервисы получают `db` через конструктор (кроме singleton кэшей)
- Методы сервисов не управляют транзакциями (это делает FastAPI через `get_db()`)
- Background сервисы (`background_data_loader`, `sql_cache_manager`) создают собственные сессии через `get_session()`

**Ключевые сервисы**:
- `AnswerService` — сохранение/чтение ответов, работа с журналами изменений
- `QuestionnaireService` — CRUD анкет, метод `get_complete_bundle()` (cache-first)
- `QuestionValuesService` — загрузка опций вопросов из JSON/SQL, предзагрузка в кэш
- `BoardSettingsService` — привязка анкет к доскам
- `KaitenApiService` — HTTP клиент для Kaiten API (spaces, boards, users)
- `DataCacheService` — in-memory singleton кэш для справочников
- `SqlCacheManager` — singleton кэш для SQL-запросов (TTL, background refresh)
- `BackgroundDataLoader` — фоновая загрузка справочников при старте приложения

### 3. Data Layer (`models/`)

**Роль**: ORM модели, настройка БД, DAL для сложных запросов

**Компоненты**:
- `database.py` — настройка SQLAlchemy engine, `SessionLocal`, `get_db()` и `get_session()`
- `__init__.py` — экспорт всех ORM моделей (таблицы схемы `kaitenhr`)
- `queries.py` — DAL слой для сырых SQL-запросов и оптимизаций (например, использование views)

**ORM модели** (примеры):
- `Questionnaire` — анкеты
- `Question` — вопросы анкет
- `Answer` — ответы пользователей
- `BoardSettings` — привязка анкет к доскам
- `KaitenUserToken` — токены пользователей Kaiten
- `Journal` — журнал изменений ответов

**Оптимизации БД**:
- View `latest_answers` — последние ответы пользователя для карточки (одним запросом)
- Индексы на `kaiten_card_id`, `user_id`, `updated_at` для быстрых выборок
- Использование `DISTINCT ON` в PostgreSQL для получения последних записей

### 4. Core Layer (`core/`)

**Роль**: инфраструктурные компоненты, логирование, безопасность

**Компоненты**:
- `logging_config.py` — настройка логирования в файл + консоль, форматирование
- `security_middleware.py` — CORS, security headers, middleware FastAPI
- `auth/UserTokenManager.py` — устаревший менеджер токенов (используйте `services/auth_manager.py`)

### 5. Frontend Layer (`frontend/`)

**Роль**: веб-интерфейс для заполнения анкет и настройки досок

**Технологии**: Vanilla JavaScript, HTML templates, localStorage для кэширования

**Ключевые модули**:
- `client.js` — HTTP клиент для вызова API
- `hr-questionnaire.js` — рендеринг формы, валидация, сохранение ответов
- `localStorage-manager.js` — кэширование справочников на клиенте

---

## Dependency Injection (DI)

Проект использует **конструкторную DI** для управления жизненным циклом БД-сессий.

### Паттерн для сервисов

```python
class MyService:
    def __init__(self, db: Session):
        self.db = db
    
    def get_data(self, id: int):
        return self.db.query(Model).filter_by(id=id).first()
```

### Паттерн для API endpoints

```python
@router.get("/data/{id}")
async def get_data(
    id: int,
    db: Session = Depends(get_db)
):
    service = MyService(db)
    return service.get_data(id)
```

### Background tasks

Background задачи **НЕ используют** request-scoped сессии. Они создают собственные:

```python
def background_task():
    db = get_session()
    try:
        service = MyService(db)
        service.do_work()
    finally:
        db.close()
```

**Важно**: singleton кэши (`DataCacheService`, `SqlCacheManager`) управляют сессиями сами.

---

## Кэширование

Проект использует двухуровневое кэширование для быстрой работы.

### 1. In-memory cache (`DataCacheService`)

- Singleton, живет в памяти приложения
- Хранит справочники, анкеты, настройки досок
- Предзагружается при старте через `BackgroundDataLoader`
- TTL для разных типов данных (например, 5 минут для справочников)

### 2. SQL cache (`SqlCacheManager`)

- Singleton, кэширует результаты SQL-запросов
- Используется для тяжелых выборок (например, каталоги из 1С)
- Background refresh по расписанию
- Ключ кэша = SQL запрос + параметры

### Cache-first подход

Эндпоинт `GET /api/questionnaires/bundle/complete`:
1. Проверить кэш → если есть, вернуть
2. Если нет, загрузить из БД
3. Положить в кэш
4. Вернуть результат

Это снижает нагрузку на БД и ускоряет отклик при открытии формы.

---

## База данных

### Схема `kaitenhr`

Основные таблицы:
- `questionnaires` — анкеты (название, описание, JSON структура)
- `questions` — вопросы анкет (тип, опции, валидация)
- `answers` — ответы пользователей (связь с карточкой Kaiten)
- `board_settings` — привязка анкет к доскам
- `kaiten_user_tokens` — токены пользователей (шифрование)
- `journals` — журнал изменений ответов (аудит)

### Оптимизированные views

- `latest_answers` — последние ответы для карточки (DISTINCT ON)
- Используется в `QuestionnaireService.get_latest_answers_for_card()`

### Миграции

- Ручные SQL-скрипты в `migrations/`
- Инициализация через `init_db.py` (создает схему, таблицы, views)

---

## Разработка

### Требования

- Python 3.11+
- PostgreSQL 12+
- pip, venv

### Быстрый старт

1. Клонировать репозиторий:
   ```powershell
   git clone <repo-url>
   cd kaiten-hr-addon\src
   ```

2. Создать venv и установить зависимости:
   ```powershell
   python -m venv venv
   venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

3. Настроить `.env`:
   ```powershell
   copy .env.example .env
   # Отредактировать .env (DATABASE_URL, KAITEN_API_URL, и т.д.)
   ```

4. Инициализировать БД:
   ```powershell
   python init_db.py
   ```

5. Запустить сервер:
   ```powershell
   python app.py
   # или через uvicorn:
   venv\Scripts\python.exe -m uvicorn app:app --reload --port 1111
   ```

6. Открыть в браузере:
   - API документация: http://localhost:1111/docs
   - Тестовый эндпоинт: http://localhost:1111/api/cache/status

### Тестирование

Рекомендуемые проверки после изменений:

1. **Запуск сервера**:
   ```powershell
   venv\Scripts\python.exe -m uvicorn app:app --reload --port 1111
   ```
   Убедитесь, что background loader загружает данные без ошибок (смотрите логи).

2. **Перезагрузка кэша**:
   ```powershell
   Invoke-RestMethod -Uri 'http://localhost:1111/api/cache/reload' -Method Post -ContentType 'application/json' -Body '{}'
   ```

3. **Получение bundle**:
   ```powershell
   Invoke-RestMethod -Uri 'http://localhost:1111/api/questionnaires/bundle/complete?board_id=100002' -Method Get | ConvertTo-Json -Depth 10
   ```

4. **Проверка логов**:
   - Смотрите `logs/kaiten_hr_addon.log`
   - Проверьте отсутствие SQL N+1 проблем
   - Убедитесь, что кэш используется (логи "Cache hit" / "Cache miss")

### Code style

См. `DEVELOPMENT_GUIDELINES.md` для правил разработки и стиля кода.

---

## Deployment

### Docker (рекомендуется)

1. **Сборка образа**:
   ```powershell
   docker build -t kaiten-hr-addon .
   ```

2. **Запуск с docker-compose** (приложение + PostgreSQL):
   ```powershell
   docker-compose up -d
   ```

3. **Проверка логов**:
   ```powershell
   docker-compose logs -f kaiten-hr-addon
   ```

4. **Остановка**:
   ```powershell
   docker-compose down
   ```

### Production considerations

- Используйте переменные окружения для секретов (не коммитьте `.env`)
- Настройте reverse proxy (nginx) для SSL
- Включите rate limiting на API endpoints
- Настройте мониторинг (например, Prometheus + Grafana)
- Регулярно делайте backup БД
- Рассмотрите использование Redis для кэша вместо in-memory

---

## Troubleshooting

### Сервер не стартует

1. Проверьте `.env` (корректный `DATABASE_URL`)
2. Убедитесь, что PostgreSQL запущен
3. Проверьте логи: `logs/kaiten_hr_addon.log`
4. Проверьте, что порт 1111 свободен

### Background loader падает

1. Проверьте, что `get_session()` вызывается в `try/finally` блоке
2. Убедитесь, что импорты внутри функций идут до использования
3. Проверьте, что сервисы в background tasks получают `db` через конструктор

### Медленная загрузка форм

1. Убедитесь, что кэш работает (логи "Cache hit")
2. Проверьте, что background loader загрузил справочники
3. Используйте `get_complete_bundle()` вместо прямых SQL-запросов
4. Проверьте индексы на таблицах (`kaiten_card_id`, `user_id`)

### SQL N+1 проблемы

1. Используйте `joinedload()` или `selectinload()` для eager loading
2. Проверьте логи SQLAlchemy (количество запросов)
3. Рассмотрите использование view `latest_answers` вместо множественных запросов

---

## Дополнительные ресурсы

- **План разработки**: `docs/plan.md`
- **Правила разработки**: `docs/DEVELOPMENT_GUIDELINES.md`
- **Схема БД**: `docs/Схема данных v3.drawio`
- **API документация**: http://localhost:1111/docs (после запуска сервера)

---

## Контакты и поддержка

Проект: **Kaiten HR Addon**  
Репозиторий: GitLab (internal)

---

*Документация актуальна на: October 2025*
