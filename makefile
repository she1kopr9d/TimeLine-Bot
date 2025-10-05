# Имя контейнера
CONTAINER=aiogram_bot

# Базовые команды
build:
	docker compose build

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f

restart:
	docker compose down && docker compose up -d

bash:
	docker exec -it $(CONTAINER) bash

clean:
	docker compose down -v --remove-orphans
	docker system prune -af

# Запуск локально (без Docker)
run:
	python3 main.py