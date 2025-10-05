# Используем официальный образ Python
FROM python:3.11-slim

# Устанавливаем зависимости для SQLite и других системных пакетов
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    sqlite3 \
    && rm -rf /var/lib/apt/lists/*

# Создаём рабочую директорию
WORKDIR /app

# Копируем зависимости
COPY requirements.txt .

# Устанавливаем Python-зависимости
RUN pip install --no-cache-dir -r requirements.txt

# Копируем всё приложение
COPY . .

# Переменные окружения
ENV PYTHONUNBUFFERED=1

# Команда запуска бота
CMD ["python", "main.py"]