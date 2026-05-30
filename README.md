# HR Kaiten Addon

Платформа автоматизации HR-процессов вокруг [Kaiten](https://kaiten.ru): письма онбординга, приглашения в календарь, заявки в ITSM, анкеты, мониторинг карточек и другое.

Это **обезличенная open-source демо-версия** внутреннего HR-проекта. Домены, email, ID и брендинг компании заменены на заглушки. Перед запуском настройте окружение через `.env`.

## Архитектура

Семь микросервисов, оркестрируемых через Docker Compose:

| Сервис | Назначение |
|--------|------------|
| `kaiten-webhook` | Главный движок: письма, календарь, ITSM при перемещении карточек |
| `kaiten-addon` | FastAPI-плагин: HR-анкеты внутри Kaiten |
| `yandex-form` | Обработка ответов Яндекс.Форм из Kafka |
| `employee-email-filler` | Подстановка email нового сотрудника из справочника |
| `card-monitor` | Алерты по «зависшим» карточкам |
| `card-automove` | Автоперемещение карточек онбординга по расписанию |
| `log-to-bd` | Сбор логов сервисов в PostgreSQL |

Поток событий: **Kaiten / Яндекс.Формы → Go proxy → Kafka → Python-сервисы**.

## Быстрый старт

```bash
cd webhook_src
cp .env.example .env
# Заполните .env: API-ключ Kaiten, ID досок и колонок и т.д.

docker compose up --build
```

UI аддона будет доступен по адресу `http://localhost:1111`.

## Конфигурация

Секреты и параметры окружения задаются в `.env`. Полный список — в [`.env.example`](webhook_src/.env.example), в том числе:

- URL Kaiten API и ID досок/колонок
- UUID сервисов ITSM и URL портала
- Списки получателей писем для сценариев онбординга
- Топики Kafka и учётные данные PostgreSQL

Локации площадок для карточек Kaiten должны совпадать с ключами в [`city.json`](webhook_src/services/itsm_client/city.json) (например, «Примерск Завод A»).

## Структура проекта

```
webhook_src/
├── core/                  # Общая конфигурация и логирование
├── handlers/              # Обработчики webhook-событий Kaiten
├── emails/                # Клиенты почты и HTML-шаблоны
├── services/
│   ├── addon_plugin/      # HR-аддон Kaiten (FastAPI + frontend)
│   ├── itsm_client/       # Интеграция с ITSM
│   ├── card_monitor_service/
│   ├── card_automove_service/
│   ├── yandex_form/
│   └── ...
├── docker-compose.yml
└── .env.example
```

## Безопасность

- Не коммитьте `.env` и реальные API-ключи
- В production задайте надёжные `SECRET_KEY` и `ADDON_INTERNAL_SERVICE_TOKEN`
- Замените все заглушки `example.com` на вашу инфраструктуру

## Лицензия

См. файл лицензии в репозитории. HTML-шаблоны писем и схемы анкет приведены только как примеры.
