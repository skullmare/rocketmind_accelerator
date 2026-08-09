# Развёртывание R-Accelerator

Linux · Docker Compose · PostgreSQL 16 + pgvector · Redis 7 · nginx

---

## 1. Состав системы

| Сервис | Образ / сборка | Назначение | Порт |
|---|---|---|---|
| `postgres` | `pgvector/pgvector:pg16` | Данные и векторный индекс | 5432 (внутр.) |
| `redis` | `redis:7-alpine` | Очередь, pub/sub для SSE, лимиты | 6379 (внутр.) |
| `api` | `./backend` | FastAPI | 8000 |
| `worker` | `./backend` | arq: ходы Alex, индексация документов | — |
| `frontend` | `./frontend` | Next.js | 3000 |
| `minio` | `minio/minio` | Локальное S3 (**только разработка**) | 9000 / 9001 |
| `nginx` | `nginx:1.27-alpine` | TLS, маршрутизация, SSE (только prod) | 80/443 |

`api` и `worker` собираются из одного образа с разными командами: общий код,
общие модели, разный профиль нагрузки.

---

## 2. Быстрый старт (разработка)

```bash
git clone <repo> && cd rocketmind_accelerator
make setup            # создаст .env из .env.development.example
# заполните OPENROUTER_API_KEY — это единственное обязательное поле
make up               # соберёт и поднимет всё окружение
```

Реквизиты S3 заполнять не нужно: `make up` поднимает локальное хранилище
MinIO и сам создаёт бакет.

Окружению разработки нужно около 4 ГБ памяти: PostgreSQL, Redis, api, воркер,
MinIO и dev-сервер Next, который один занимает до 1.5 ГБ. На macOS и Windows
это память, выделенная виртуальной машине Docker, а не память компьютера.

При старте `api` сам применяет миграции и выполняет сидирование
(32 специализированных агента + Alex, инструменты, модели, глобальная база
знаний).

* Приложение: <http://localhost:3000>
* Схема API: <http://localhost:8000/docs>
* Хранилище файлов (консоль MinIO): <http://localhost:9001>

Первый вход: введите email, указанный в `BOOTSTRAP_ADMIN_EMAIL`, — этот
пользователь получит права администратора платформы. Код входа в режиме
разработки печатается в лог: `docker compose logs -f api`.

### Полезные команды

```bash
make logs        # логи всех сервисов
make ps          # состояние
make migrate     # применить миграции
make seed        # повторное сидирование (идемпотентно)
make psql        # консоль PostgreSQL
make test        # тесты backend
make backup      # дамп БД в ./backups
make down        # остановить
```

---

## 3. Переменные окружения

Окружения разделены: у разработки и production свои файлы, и они не мешают
друг другу на одной машине.

| Окружение | Пример | Рабочий файл | Как создать |
|---|---|---|---|
| Разработка | `.env.development.example` | `.env` | `make setup` |
| Production | `.env.production.example` | `.env.production` | `make setup-prod` |

Compose читает `.env` при обычном запуске и `.env.production` — при
`make prod-up` (через `--env-file`). В примерах только те параметры, которые
нужно задавать; остальные (таймауты, лимиты шагов, TTL токенов, адреса API)
имеют значения по умолчанию в `backend/app/core/config.py` и переопределяются
добавлением переменной в файл.

Обязательные для работы:

| Переменная | Назначение |
|---|---|
| `JWT_SECRET` | Подпись токенов. `openssl rand -hex 32` |
| `SECRET_ENCRYPTION_KEY` | Шифрование секретов интеграций (Fernet) |
| `DATABASE_URL` | `postgresql+asyncpg://…` |
| `REDIS_URL` | `redis://redis:6379/0` |
| `OPENROUTER_API_KEY` | Языковые модели, эмбеддинги и веб-поиск — единственный ключ AI |
| `S3_*` | Хранилище: локальный MinIO в разработке, Timeweb в production |
| `WEB_SEARCH_MODEL` | Модель веб-поиска (`perplexity/sonar` через OpenRouter) |
| `NEXT_PUBLIC_API_URL` | Адрес API для браузера (вшивается при сборке) |
| `CORS_ORIGINS` | `["*"]` или список доменов через запятую |

Необязательные параметры окружения разработки:

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `WATCHPACK_POLLING` | `false` | Опрос файловой системы вместо inotify. Нужен на macOS и Windows, где события не проходят сквозь bind-mount; на Linux только тратит ресурсы |
| `FRONTEND_NODE_OPTIONS` | `--max-old-space-size=1536` | Потолок кучи dev-сервера Next |

### Подготовка production

```bash
make setup-prod       # создаст .env.production из примера
# замените все значения CHANGE_ME
make prod-check       # проверит конфигурацию, не запуская сервисы
```

`make prod-check` отказывает при незаполненных заглушках, `CORS_ORIGINS`
с `*`, `DEBUG=true` и `COOKIE_SECURE=false`. Он же выполняется автоматически
перед `make prod-up`.

В production схема API (`/docs`, `/openapi.json`) не публикуется — это
поведение включается автоматически при `APP_ENV=production`.

---

## 4. Production

```bash
make prod-up
# либо развёрнуто
docker compose --env-file .env.production \
  -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

Отличия production-конфигурации:

* миграции выполняет одноразовый сервис `migrate`, а не каждый инстанс API
  (иначе несколько реплик начнут мигрировать одновременно);
* `api` запускается с 4 воркерами uvicorn, `worker` — в 2 репликах;
* порты PostgreSQL и Redis наружу не публикуются;
* frontend работает из `standalone`-сборки без исходников;
* перед приложением стоит nginx с TLS.

### TLS

Положите сертификаты в `infra/nginx/certs/`:

```
infra/nginx/certs/fullchain.pem
infra/nginx/certs/privkey.pem
```

Например, через certbot:

```bash
certbot certonly --standalone -d app.rocketmin.ai
cp /etc/letsencrypt/live/app.rocketmin.ai/{fullchain,privkey}.pem infra/nginx/certs/
```

### Файловое хранилище

В разработке файлы лежат в MinIO, который поднимается из
`docker-compose.override.yml`. Compose читает этот файл автоматически при
`docker compose up`, но игнорирует при явном перечислении файлов (`make
prod-up`) — поэтому в production используется Timeweb S3 и никаких лишних
сервисов не запускается.

Backend и браузер обращаются к хранилищу по разным адресам, и это учтено:

| Переменная | Разработка | Production |
|---|---|---|
| `S3_ENDPOINT_URL` | `http://minio:9000` (сеть Docker) | `https://s3.timeweb.cloud` |
| `S3_PUBLIC_ENDPOINT_URL` | `http://localhost:9000` (браузер) | пусто |

Подпись presigned-ссылки включает хост, поэтому ссылка подписывается тем
адресом, по которому пользователь реально пойдёт. Без этого разделения
скачивание файлов из браузера не работало бы локально.

### Настройка nginx для SSE

Самая частая ошибка при развёртывании подобных систем — буферизация потока
событий: пользователь не видит работу агентов или видит её рывками в конце.
В `infra/nginx/nginx.conf` для маршрута `/api/v1/runs/*/stream` уже заданы:

```nginx
proxy_buffering off;
proxy_cache off;
gzip off;
proxy_read_timeout 3700s;   # ход может идти минутами
```

Если ставите свой прокси — перенесите эти настройки.

---

## 5. Масштабирование

| Симптом | Что делать |
|---|---|
| Ходы стоят в очереди | Увеличить реплики `worker` (задачи независимы) |
| Медленный API при активных SSE | Увеличить реплики `api`; Redis pub/sub уже рассчитан на несколько инстансов |
| Тяжёлые запросы к БД | Добавить реплику для чтения, увеличить `DB_POOL_SIZE` |
| Медленный поиск по знаниям | Проверить HNSW-индекс; при больших объёмах вынести `VectorStore` |
| Упирается в лимиты провайдера | Распределить агентов по разным моделям в админ-панели |

Инстансы API и воркеры не хранят состояние — горизонтальное масштабирование
не требует изменений в коде.

---

## 6. Резервное копирование

```bash
make backup      # ./backups/raccel-YYYYmmdd-HHMMSS.sql.gz
```

Рекомендуемая политика:

| Что | Как | Периодичность | Хранение |
|---|---|---|---|
| PostgreSQL | `pg_dump` в S3 | Ежедневно | 30 дней |
| S3-бакет | Версионирование объектов | Постоянно | 90 дней |
| Redis | Не бэкапится | — | Данные восстановимы |

Redis намеренно не резервируется: в нём только очередь, кэш и pub/sub.
Все события ходов лежат в PostgreSQL, поэтому потеря Redis не теряет историю.

Проверка восстановления:

```bash
gunzip -c backups/raccel-20260808-120000.sql.gz | \
  docker compose exec -T postgres psql -U raccel -d raccel
```

---

## 7. Мониторинг

| Проверка | Endpoint | Ожидание |
|---|---|---|
| Живость API | `GET /health` | `200 {"status":"ok"}` |
| Готовность | `GET /health/ready` | `200`; `503` если БД или Redis недоступны |
| Показатели платформы | `GET /api/v1/admin/stats` | Требует прав администратора |

Логи — JSON в stdout (собираются любым агрегатором). Ключевые события:

| Событие | Смысл |
|---|---|
| `llm_call` / `llm_stream` | Модель, токены, стоимость, длительность |
| `turn_failed` | Ход завершился ошибкой |
| `circuit_breaker_opened` | Провайдер недоступен, вызовы отклоняются |
| `rate_limit_unavailable` | Redis недоступен, лимиты временно не применяются |
| `agent_output_leak_blocked` | Сработала защита от утечки в ответе агента |

На что настроить оповещения: доля `turn_failed` за час, открытие circuit
breaker, приближение месячных расходов к бюджету, `503` на `/health/ready`.

---

## 8. Обновление версии

```bash
git pull
make prod-up
```

Сервис `migrate` применит миграции до старта API. Порядок безопасен, если
миграции обратно совместимы (добавление колонок и таблиц). Для несовместимых
изменений используйте двухшаговую схему: сначала добавить новое, выкатить код,
затем удалить старое отдельным релизом.

Откат:

```bash
docker compose exec api alembic downgrade -1
```

---

## 9. Диагностика

| Симптом | Причина | Решение |
|---|---|---|
| Ход висит в `queued` | Воркер не запущен | `docker compose ps worker`, `logs worker` |
| Нет событий в чате | Буферизация SSE на прокси | Проверить `proxy_buffering off` |
| `502` на запросах к модели | Нет `OPENROUTER_API_KEY` или открыт circuit breaker | Проверить ключ и логи `circuit_breaker_opened` |
| Не приходят коды входа | `EMAIL_BACKEND=console` | Переключить на `smtp` и задать `SMTP_*` |
| Документы не индексируются | Воркер не работает или неподдерживаемый формат | Статус документа в админ-панели, `logs worker` |
| Ошибка pgvector при миграции | Расширение недоступно | Использовать образ `pgvector/pgvector:pg16` |
| 401 сразу после входа | `COOKIE_SECURE=true` без HTTPS | Выключить в разработке |
| CORS-ошибки в браузере | Неверный `CORS_ORIGINS` | Указать точный origin фронтенда или `["*"]` |
| Расходы не сходятся с OpenRouter | Старые запуски считались по прайс-листу | Новые ходы берут фактическую стоимость из ответа провайдера |
| Файл не скачивается локально | Не задан `S3_PUBLIC_ENDPOINT_URL` | Должен быть `http://localhost:9000` |
| `NoSuchBucket` при загрузке | Бакет не создан | `docker compose up minio-init` |
| `ENOMEM: not enough memory, scandir` во frontend | Контейнеру не хватило памяти на обход дерева маршрутов | Дать Docker больше памяти (нужно ~4 ГБ на всё окружение); проверить, что `WATCHPACK_POLLING=false`, и при необходимости снизить `FRONTEND_NODE_OPTIONS` |
| Правки в `src` не подхватываются (macOS, Windows) | inotify не проходит сквозь bind-mount | `WATCHPACK_POLLING=true` в `.env` |

---

## 10. Чек-лист перед запуском в production

- [ ] Сгенерированы `JWT_SECRET` и `SECRET_ENCRYPTION_KEY`
- [ ] `APP_ENV=production`, `DEBUG=false`, `COOKIE_SECURE=true`
- [ ] `CORS_ORIGINS` — точный список доменов
- [ ] Настроен SMTP, письма доходят
- [ ] TLS-сертификаты на месте, HTTP редиректит на HTTPS
- [ ] Порты PostgreSQL и Redis не опубликованы наружу
- [ ] Настроены ежедневные бэкапы и проверено восстановление
- [ ] Включено версионирование S3-бакета, публичный доступ закрыт
- [ ] Проверены лимиты запусков и бюджеты в тарифах
- [ ] Настроены оповещения мониторинга
- [ ] `BOOTSTRAP_ADMIN_EMAIL` указывает на реальный адрес администратора
- [ ] Пройден сценарий: вход → онбординг → сообщение Alex → делегирование → документ
