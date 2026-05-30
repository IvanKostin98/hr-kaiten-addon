FROM python:3.11-slim

WORKDIR /app

# Установка системных зависимостей
# - gcc, libpq-dev: для компиляции psycopg2 и других пакетов
# - curl: для healthcheck в addon_plugin
# - LibreOffice: для обработки документов в основном сервисе
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    curl \
    libreoffice \
    libreoffice-writer \
    libreoffice-impress \
    libreoffice-calc \
    && rm -rf /var/lib/apt/lists/*

# Копируем и устанавливаем зависимости
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем весь проект
COPY . .

# Создаем пользователя без root прав (для безопасности)
RUN adduser --disabled-password --gecos '' --shell /bin/bash appuser && \
    mkdir -p /app/logs && \
    chown -R appuser:appuser /app

USER appuser

# Expose порты (для addon_plugin)
EXPOSE 1111

# Команда по умолчанию (будет переопределена в docker-compose для каждого сервиса)
CMD ["python", "main.py"]
