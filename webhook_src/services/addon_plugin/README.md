Kaiten HR Addon
================

HR анкетирование для Kaiten с кастомными полями и управлением анкетами.

Особенности
-----------

- 🔐 Система аутентификации с токенами
- 📋 Управление анкетами через веб-интерфейс
- 💾 Хранение анкет в базе данных PostgreSQL
- 📁 Загрузка и скачивание анкет в формате JSON
- ⚙️ Настройки через интерфейс аддона

Недавние улучшения
------------------

- Перевод на async cache-first архитектуру для быстрого ответа при открытии формы.
- Добавлена оптимизированная view `latest_answers` в схеме `kaitenhr` для получения последних ответов одной выборкой.
- Введены сервисные методы в `services/questionnaire_service.py`:
  - `get_latest_answers_for_card(kaiten_card_id)` — быстрый доступ к ответам через view
  - `get_last_update_timestamp(kaiten_card_id)` — получение времени последнего обновления ответов
  - `get_complete_bundle(questionnaire_id, board_id)` — асинхронная загрузка анкеты + справочников (кэш-first, fallback на БД)
- Оптимизированы роуты в `api/form_routes.py` для использования новых методов и снижения количества SQL-запросов при открытии формы.

Структура проекта
-----------------

- `app.py` — точка входа приложения (FastAPI + Uvicorn)
- `init_db.py` — инициализация БД, создание схем/вью
- `api/` — HTTP маршруты (FastAPI)
  - `form_routes.py`, `questionnaire_routes.py`, `auth_routes.py`, и т.д.
- `services/` — бизнес-логика и кэш
  - `data_cache_service.py` — асинхронный in-memory кэш + background loader
  - `questionnaire_service.py` — логика работы с анкетами, методы get_complete_bundle и т.д.
  - `answer_service.py`, `board_settings_service.py` и др.
- `models/` — ORM-модели SQLAlchemy (схема `kaitenhr`)
- `core/` — вспомогательные модули (например, токен-менеджер)
- `frontend/` — фронтенд аддона и статические файлы
- `migrations/` — SQL миграции
- `docs/` — проектная документация и спецификации

Требования
----------

- Python 3.11+
- PostgreSQL 12+
- pip

Установка и быстрый старт
------------------------

1. Клонируйте репозиторий и перейдите в папку `src`:

```powershell
git clone <repository-url>
cd kaiten-hr-addon\src
```

2. Создайте виртуальное окружение и установите зависимости:

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

3. Настройте базу данных Postgres:

```powershell
# Создайте базу данных
createdb kaiten_hr

# Скопируйте пример конфигурации
copy .env.example .env
# Отредактируйте .env согласно вашей среде
```

4. Инициализируйте базу данных (создание таблиц, вью):

```powershell
python init_db.py
```

5. Запустите сервер (рекомендуется два отдельных терминала)

- Терминал A — запуск сервера:

```powershell
cd src
venv\Scripts\python.exe app.py
```

- Терминал B — тестовые запросы (не используйте curl в том же терминале, где запущен сервер — это остановит reloader/сервер):

```powershell
curl "http://localhost:1111/api/forms/questionnaire/1/fast?kaiten_user_id=1&user_name=Test%20User&board_id=1"
```

Примечание: можно настроить VS Code tasks или использовать отдельный терминал в VS Code для запросов — это предотвращает случайную остановку сервера.

Запуск тестов
-------------

В проекте есть несколько точек для тестирования:

1. Unit-тесты (если добавлены) — используйте pytest:

```powershell
venv\Scripts\pytest.exe tests
```

2. Быстрые ручные проверки для сервисов и методов (выполнять в отдельном терминале):

- Пример: тест методов в `services/questionnaire_service.py` (выполнять через python runner или Pylance MCP):

```powershell
# В корне src
venv\Scripts\python.exe -c "from services.questionnaire_service import QuestionnaireService; print(QuestionnaireService().get_last_update_timestamp('1'))"
```

Рекомендации по тестированию производительности
-----------------------------------------------

- Используйте отдельный терминал или VS Code Task для отправки HTTP-запросов, чтобы не прерывать процесс сервера.
- Измеряйте количество SQL-запросов (в логах SQLAlchemy) при открытии формы до и после оптимизации.
- Проверьте, что `get_complete_bundle()` использует кэш и что BackgroundDataLoader загружает данные справочников по расписанию.

Операционные заметки и предупреждения
-------------------------------------

- Важно: не выполнять тестовые curl-запросы в том же терминале, где запущен Uvicorn с reloader — это может остановить процесс.
- Если вы видите большое количество запросов при открытии формы — проверьте, не пропущен ли cache-first путь в цепочке вызовов.
- Колонки в таблицах могут иметь разные имена (например, `updated_at`). При SQL-ошибках — проверьте названия колонок и соответствующие view.

Дальше (рекомендации)
--------------------

- Добавить unit-тесты для `QuestionnaireService.get_latest_answers_for_card()` и `get_last_update_timestamp()`.
- Добавить нагрузочные тесты (locust или similar) чтобы проверить производительность при одновременных открытиях форм.
- Рассмотреть сброс/инвалидацию кэша при обновлении данных (webhook / event-driven triggers).

Dependency Injection (DI) and recent refactor
--------------------------------------------

- The codebase was refactored to use constructor-based Dependency Injection for services that access the database.
- Services now accept a SQLAlchemy Session via their constructor (for example: `QuestionnaireService(db)`) and API routes obtain the session via FastAPI's `Depends(get_db)`.
- Background/standalone components (background loader, SQL cache manager, singletons) create and manage their own sessions using the `get_session()` factory and must explicitly close them. This keeps request-scoped sessions isolated from background work.

Files changed (high level):

- `services/answer_service.py` — constructor now accepts `db: Session`; replaced direct `self.session` usages
- `services/questionnaire_service.py` — same DI pattern applied
- `services/question_values_service.py` — DI refactor and cache-first improvements
- `services/background_data_loader.py` — background loader now creates/closes sessions with `get_session()` to avoid request-scoped leaks
- `api/*.py` routers (notably `form_routes.py`, `cache_routes.py`, `test_routes.py`, `kaiten_routes.py`) — endpoints now accept `db: Session = Depends(get_db)` and pass the db into services

Verification checklist
----------------------

1. Start the dev server with the project's venv and ensure application startup completes (background cache loader runs without errors).
2. Trigger a manual cache reload and check logs for successful cache population.
3. Open a form endpoint (for example the fast bundle endpoint) and verify it returns data promptly, and responses are cached for subsequent calls.

Quick checks (recommended commands)

1) Start server (in src):

  Use the VS Code task or run in a terminal with the project venv active; e.g.:

  venv\Scripts\python.exe -m uvicorn app:app --reload --port 1111

2) Check cache reload endpoint (PowerShell example):

  Invoke-RestMethod -Uri 'http://localhost:1111/api/cache/reload' -Method Post -ContentType 'application/json' -Body '{}' | ConvertTo-Json -Depth 5

3) Call the bundle endpoint (PowerShell example):

  Invoke-RestMethod -Uri 'http://localhost:1111/api/questionnaires/bundle/complete?board_id=100002' -Method Get | ConvertTo-Json -Depth 10

Notes and follow-ups
--------------------

- Background tasks must not instantiate request-scoped sessions. If you add more background workers, follow the `get_session()` pattern.
- Consider adding unit tests that instantiate services with a test DB session (transactional tests) to validate DI behavior.
- The `api/test_routes.py` contains development endpoints; consider removing them before production.

Docker развертывание
--------------------

Для быстрого развертывания приложения в Docker контейнере:

### Простой запуск только приложения

```powershell
# Сборка образа
docker build -t kaiten-hr-addon .

# Запуск контейнера с пробросом порта 1111
docker run -d -p 1111:1111 --env-file .env --name kaiten-hr-addon kaiten-hr-addon
```

### Полное развертывание с PostgreSQL (рекомендуется)

```powershell
# Запуск всего стека (приложение + PostgreSQL)
docker-compose up -d

# Просмотр логов
docker-compose logs -f kaiten-hr-addon

# Остановка
docker-compose down

# Остановка с удалением данных
docker-compose down -v
```

### Конфигурация Docker

Файлы конфигурации:
- `Dockerfile` — образ Python 3.11 с FastAPI приложением
- `docker-compose.yml` — полный стек с PostgreSQL и network
- `.dockerignore` — исключения при сборке образа
- `requirements.txt` — Python зависимости для контейнера

**Важно:** Убедитесь что файл `.env` существует и содержит корректные настройки БД перед запуском.

### Порты и доступ

- Приложение: http://localhost:1111
- PostgreSQL: localhost:5432 (если запущен через docker-compose)
- Все API endpoints доступны по стандартным путям: `/api/...`

### Полезные команды

```powershell
# Просмотр запущенных контейнеров
docker ps

# Подключение к контейнеру приложения
docker exec -it kaiten-hr-addon bash

# Просмотр логов PostgreSQL
docker-compose logs postgres

# Перезапуск только приложения
docker-compose restart kaiten-hr-addon

# Обновление после изменений кода
docker-compose down
docker-compose build --no-cache
docker-compose up -d
```

Автор и контакты
----------------

Проект: Kaiten HR Addon

---

(README обновлен с инструкциями по Docker развертыванию.)
