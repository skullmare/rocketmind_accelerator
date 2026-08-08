.DEFAULT_GOAL := help
COMPOSE := docker compose
PROD := docker compose -f docker-compose.yml -f docker-compose.prod.yml

.PHONY: help setup up down restart logs ps migrate migration seed shell psql redis \
        test lint format typecheck check frontend-install frontend-lint frontend-build \
        prod-up prod-down backup clean

help: ## Показать список команд
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[33m%-20s\033[0m %s\n", $$1, $$2}'

setup: ## Первичная настройка: создать .env из примера
	@test -f .env || (cp .env.example .env && echo "Создан .env — заполните ключи API")

up: setup ## Поднять окружение разработки
	$(COMPOSE) up -d --build
	@echo "Frontend: http://localhost:3000   API: http://localhost:8000/docs"

down: ## Остановить окружение
	$(COMPOSE) down

restart: ## Перезапустить сервисы приложения
	$(COMPOSE) restart api worker frontend

logs: ## Логи всех сервисов
	$(COMPOSE) logs -f --tail=100

ps: ## Состояние сервисов
	$(COMPOSE) ps

migrate: ## Применить миграции
	$(COMPOSE) exec api alembic upgrade head

migration: ## Создать миграцию: make migration m="описание"
	$(COMPOSE) exec api alembic revision --autogenerate -m "$(m)"

seed: ## Наполнить систему агентами, инструментами и моделями
	$(COMPOSE) exec api python -m app.db.seed

shell: ## Оболочка внутри контейнера API
	$(COMPOSE) exec api bash

psql: ## Консоль PostgreSQL
	$(COMPOSE) exec postgres psql -U raccel -d raccel

redis: ## Консоль Redis
	$(COMPOSE) exec redis redis-cli

test: ## Тесты backend
	cd backend && .venv/bin/python -m pytest tests -q

lint: ## Линт backend
	cd backend && .venv/bin/ruff check app tests alembic

format: ## Форматирование backend
	cd backend && .venv/bin/ruff format app tests alembic && .venv/bin/ruff check app tests --fix

typecheck: ## Проверка типов backend
	cd backend && .venv/bin/mypy app

check: lint test ## Линт + тесты

frontend-install: ## Установить зависимости frontend
	cd frontend && npm install

frontend-lint: ## Линт и проверка типов frontend
	cd frontend && npm run lint && npm run typecheck

frontend-build: ## Сборка frontend
	cd frontend && npm run build

prod-up: ## Запустить production-конфигурацию
	$(PROD) up -d --build

prod-down: ## Остановить production-конфигурацию
	$(PROD) down

backup: ## Дамп базы данных в ./backups
	@mkdir -p backups
	$(COMPOSE) exec -T postgres pg_dump -U raccel raccel | gzip > backups/raccel-$$(date +%Y%m%d-%H%M%S).sql.gz
	@echo "Дамп сохранён в ./backups"

clean: ## Удалить контейнеры и тома (данные будут потеряны)
	$(COMPOSE) down -v
