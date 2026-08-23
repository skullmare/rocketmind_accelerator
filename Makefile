.DEFAULT_GOAL := help
# Разработка: Compose сам подхватывает docker-compose.override.yml (локальный S3)
# и читает переменные из .env.
COMPOSE := docker compose

# Production: файлы перечислены явно, поэтому override не подхватывается,
# а переменные берутся из отдельного .env.production.
PROD := docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml

.PHONY: help setup setup-prod up down restart logs ps migrate migration seed shell psql \
        redis s3 test lint format typecheck check frontend-install frontend-lint \
        frontend-build prod-check prod-cert prod-up prod-down prod-logs backup clean

help: ## Показать список команд
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[33m%-20s\033[0m %s\n", $$1, $$2}'

setup: ## Настроить окружение разработки (.env)
	@test -f .env || (cp .env.development.example .env && \
		echo "Создан .env — заполните ROUTERAI_API_KEY")

setup-prod: ## Настроить окружение production (.env.production)
	@test -f .env.production || (cp .env.production.example .env.production && \
		echo "Создан .env.production — замените все значения CHANGE_ME")

up: setup ## Поднять окружение разработки (с локальным S3)
	$(COMPOSE) up -d --build
	@echo "Frontend:     http://localhost:3000"
	@echo "API:          http://localhost:8000/docs"
	@echo "S3 (MinIO):   http://localhost:9001  — консоль хранилища"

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

s3: ## Содержимое локального бакета S3
	$(COMPOSE) run --rm minio-init sh -c "mc alias set local http://minio:9000 $$S3_ACCESS_KEY_ID $$S3_SECRET_ACCESS_KEY >/dev/null && mc ls --recursive local/$$S3_BUCKET"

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

prod-check: ## Проверить конфигурацию production перед запуском
	@test -f .env.production || \
		(echo "Нет .env.production — выполните make setup-prod"; exit 1)
	@# Ищем заглушки только в значениях переменных, не в комментариях.
	@# Цифра в имени обязательна: без неё из проверки выпадают S3_*.
	@! grep -nE '^[A-Z0-9_]+=.*CHANGE_ME' .env.production || \
		(echo ""; echo "Замените значения выше перед запуском."; exit 1)
	@! grep -qE '^CORS_ORIGINS=.*\*' .env.production || \
		(echo "CORS_ORIGINS не должен содержать * в production"; exit 1)
	@! grep -qE '^DEBUG=true' .env.production || \
		(echo "DEBUG=true в production раскрывает traceback ошибок"; exit 1)
	@grep -qE '^COOKIE_SECURE=true' .env.production || \
		(echo "COOKIE_SECURE должен быть true в production"; exit 1)
	@echo "Конфигурация production заполнена"

prod-cert: ## Выпустить TLS-сертификат: make prod-cert EMAIL=admin@example.com
	@EMAIL="$(EMAIL)" DOMAIN="$(DOMAIN)" infra/scripts/init-letsencrypt.sh $(ARGS)

prod-up: prod-check ## Запустить production-конфигурацию
	$(PROD) up -d --build
	@# Адреса api и frontend nginx запоминает при чтении конфигурации. Свою
	@# конфигурацию он не менял, поэтому не пересоздаётся — и после пересборки
	@# продолжал бы стучаться по адресам исчезнувших контейнеров, отвечая 502
	@# на весь сайт. Перечитывание graceful и соединения не рвёт.
	@$(PROD) exec nginx nginx -s reload 2>/dev/null \
		&& echo "nginx перечитал конфигурацию" \
		|| echo "nginx не запущен — перечитывать нечего"

prod-logs: ## Логи production-конфигурации
	$(PROD) logs -f --tail=100

prod-down: ## Остановить production-конфигурацию
	$(PROD) down

backup: ## Дамп базы данных в ./backups
	@mkdir -p backups
	$(COMPOSE) exec -T postgres pg_dump -U raccel raccel | gzip > backups/raccel-$$(date +%Y%m%d-%H%M%S).sql.gz
	@echo "Дамп сохранён в ./backups"

clean: ## Удалить контейнеры и тома (данные будут потеряны)
	$(COMPOSE) down -v
