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
| `certbot` | `certbot/certbot` | Продление сертификата Let's Encrypt (только prod) | — |

`api` и `worker` собираются из одного образа с разными командами: общий код,
общие модели, разный профиль нагрузки.

---

## 2. Быстрый старт (разработка)

```bash
git clone <repo> && cd rocketmind_accelerator
make setup            # создаст .env из .env.development.example
# заполните ROUTERAI_API_KEY — это единственное обязательное поле
make up               # соберёт и поднимет всё окружение
```

Реквизиты S3 заполнять не нужно: `make up` поднимает локальное хранилище
MinIO и сам создаёт бакет.

Окружению разработки нужно около 4 ГБ памяти: PostgreSQL, Redis, api, воркер,
MinIO и dev-сервер Next, который один занимает до 1.5 ГБ. На macOS и Windows
это память, выделенная виртуальной машине Docker, а не память компьютера.

При старте `api` сам применяет миграции и выполняет сидирование (роль
системного администратора, 32 специализированных агента + Alex, инструменты,
модели, глобальная база знаний).

* Приложение: <http://localhost:3000>
* Схема API: <http://localhost:8000/docs>
* Хранилище файлов (консоль MinIO): <http://localhost:9001>

Первый вход: введите email, указанный в `BOOTSTRAP_ADMIN_EMAIL`, — этот
пользователь получит роль системного администратора (все права
администрирования). Если адрес не настроен, роль достаётся самому первому
зарегистрировавшемуся пользователю. Остальным доступ выдаётся ролями в
разделе «Пользователи» админ-панели. Код входа в режиме разработки
печатается в лог: `docker compose logs -f api`.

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
| `ROUTERAI_API_KEY` | Языковые модели, эмбеддинги и веб-поиск — единственный ключ AI. Создаётся на <https://routerai.ru/settings/keys> |
| `S3_*` | Хранилище: локальный MinIO в разработке, Timeweb в production |
| `WEB_SEARCH_MODEL` | Модель веб-поиска (`perplexity/sonar` через RouterAI) |
| `NEXT_PUBLIC_API_URL` | Адрес API для браузера (вшивается при сборке) |
| `CORS_ORIGINS` | `["*"]` или список доменов через запятую |

Биллинг (тарифов нет — работу оплачивает баланс компании):

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `RUN_MAX_COST_RUB` | `500` | Потолок стоимости одного хода Alex в рублях. Курса валют в системе нет: RouterAI публикует прайс сразу в рублях |
| `YOOKASSA_SHOP_ID` | — | Идентификатор магазина ЮKassa |
| `YOOKASSA_SECRET_KEY` | — | Секретный ключ магазина |
| `YOOKASSA_RETURN_URL` | `<frontend>/billing` | Куда вернуть пользователя после оплаты |

Без реквизитов ЮKassa работает всё, кроме пополнения баланса. В личном
кабинете ЮKassa укажите адрес для уведомлений:

```
https://<ваш-домен>/api/v1/billing/yookassa/webhook
```

Маршрут открыт наружу, но безопасен: из уведомления берётся только
идентификатор платежа, а сумма и статус перечитываются из API ЮKassa по
секретному ключу магазина.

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
* наружу опубликованы только 80 и 443 у nginx: PostgreSQL, Redis, api и
  frontend доступны лишь внутри сети Docker. Compose объединяет списки
  `ports` и `volumes`, поэтому пустой список в оверлее ничего не отменяет —
  публикация портов и монтирование исходников снимаются тегом `!override`;
* frontend работает из `standalone`-сборки без исходников, а `NEXT_PUBLIC_API_URL`
  передаётся аргументом сборки: в браузере переменных окружения контейнера уже
  нет, адрес API вшивается в бандл;
* перед приложением стоит nginx с TLS и certbot, продлевающий сертификат.

Файл `.env` разработки на production-сервере не нужен: Compose объединяет
списки `env_file`, поэтому базовый файл помечает его как необязательный, а
значения приходят из `.env.production`.

### Развёртывание с нуля на облачном сервере Timeweb

Порядок для чистого сервера и домена, купленного у стороннего регистратора
(здесь — reg.ru). Занимает около получаса, из которых большая часть —
ожидание DNS и сборки образов.

**1. Сервер.** В панели Timeweb Cloud создайте облачный сервер: Ubuntu 24.04,
минимум 4 vCPU / 8 ГБ RAM / 80 ГБ диска. Меньше 8 ГБ брать не стоит: сборка
frontend и одновременная работа PostgreSQL, Redis, API и двух воркеров в 4 ГБ
не помещаются. Готовый образ «Docker» избавляет от шага 3.

**2. DNS.** У Timeweb возьмите публичный IPv4 сервера. В панели reg.ru для
домена `devivan.ru` укажите A-записи:

| Имя | Тип | Значение |
|---|---|---|
| `@` | A | IP сервера |
| `www` | A | IP сервера |

Дождитесь распространения — `dig +short devivan.ru` должен вернуть этот IP.
Пока DNS не разрешается, сертификат выпустить нельзя: Let's Encrypt проверяет
владение доменом обращением к нему по HTTP.

**3. Docker** (если образ сервера без него):

```bash
curl -fsSL https://get.docker.com | sh
```

**4. Доступ к приватному репозиторию.** Репозиторий закрыт, поэтому серверу
нужен собственный ключ на чтение. Deploy key подходит лучше личного токена:
он действует ровно на один репозиторий, не даёт прав на остальные и
отзывается отдельно от учётной записи.

На сервере:

```bash
ssh-keygen -t ed25519 -N "" -C "raccel-timeweb" -f ~/.ssh/id_raccel
cat ~/.ssh/id_raccel.pub
```

Содержимое `.pub` добавьте в GitHub: репозиторий → *Settings* → *Deploy keys*
→ *Add deploy key*. Галочку «Allow write access» **не ставьте**: серверу
нужно только читать.

Чтобы git брал именно этот ключ:

```bash
cat >> ~/.ssh/config <<'EOF'
Host github.com
    IdentityFile ~/.ssh/id_raccel
    IdentitiesOnly yes
EOF
chmod 600 ~/.ssh/config
ssh -T git@github.com          # ожидаемый ответ: "You've successfully authenticated"
```

**5. Код и окружение:**

```bash
git clone git@github.com:<владелец>/rocketmind_accelerator.git
cd rocketmind_accelerator
make setup-prod        # создаст .env.production
```

Заполните `.env.production`. Минимум, что нужно поменять под свой домен:

```ini
FRONTEND_URL=https://devivan.ru
CORS_ORIGINS=https://devivan.ru
NEXT_PUBLIC_API_URL=https://devivan.ru
YOOKASSA_RETURN_URL=https://devivan.ru/billing
BOOTSTRAP_ADMIN_EMAIL=<ваш адрес>
```

Секреты генерируются на месте:

```bash
openssl rand -hex 32                    # JWT_SECRET
docker run --rm python:3.11-slim sh -c \
  "pip install -q cryptography && python -c \
  'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"
                                        # SECRET_ENCRYPTION_KEY
```

`POSTGRES_PASSWORD` придумайте сами и продублируйте в `DATABASE_URL` —
это одно и то же значение в двух местах. `ROUTERAI_API_KEY` берётся на
<https://routerai.ru/settings/keys>, реквизиты `S3_*` — в разделе
S3-хранилища Timeweb (там же создайте бакет и закройте публичный доступ).

```bash
make prod-check        # откажет, пока остались заглушки CHANGE_ME
```

**6. Сертификат и запуск:**

```bash
make prod-cert EMAIL=<ваш адрес> ARGS="www.devivan.ru"
make prod-up
```

Первая сборка занимает 5–15 минут. Готовность:

```bash
curl -sS https://devivan.ru/health     # {"status":"ok"}
make prod-logs
```

Откройте <https://devivan.ru>, войдите под адресом из
`BOOTSTRAP_ADMIN_EMAIL` — этот пользователь получит роль системного
администратора.

### TLS

Сертификат выпускается одной командой; домен берётся из `FRONTEND_URL`
в `.env.production`, дополнительные имена передаются через `ARGS`:

```bash
make prod-cert EMAIL=admin@devivan.ru ARGS="www.devivan.ru"
```

Скрипт `infra/scripts/init-letsencrypt.sh` сам выбирает способ проверки
домена: если стек ещё не поднят — поднимает временный сервер на порту 80
(`--standalone`), если nginx уже работает — проверяется через его каталог
`/.well-known/acme-challenge/` без простоя. Готовые файлы кладутся в
`infra/nginx/certs/{fullchain,privkey}.pem` — по этим путям их читает nginx.

Продление автоматическое: сервис `certbot` дважды в сутки проверяет срок и
за 30 дней до конца обновляет сертификат, копируя новые файлы туда же, а
nginx раз в сутки перечитывает конфигурацию и подхватывает их. Ручных
действий раз в 90 дней не требуется.

Если сертификат уже выпущен другим способом — просто положите
`fullchain.pem` и `privkey.pem` в `infra/nginx/certs/`.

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
| Живость воркера | `python -m app.workers.health` в контейнере (это же и HEALTHCHECK) | Код 0, пока arq обновляет отметку в Redis раз в 30 с |
| Показатели платформы | `GET /api/v1/admin/stats` | Требует права «Просмотр обзора и журнала аудита» |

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
| `502` на запросах к модели | Нет `ROUTERAI_API_KEY` или открыт circuit breaker | Проверить ключ и логи `circuit_breaker_opened` |
| Не приходят коды входа | `EMAIL_BACKEND=console` | Переключить на `smtp` и задать `SMTP_*` |
| Документы не индексируются | Воркер не работает или неподдерживаемый формат | Статус документа в админ-панели, `logs worker` |
| Ошибка pgvector при миграции | Расширение недоступно | Использовать образ `pgvector/pgvector:pg16` |
| 401 сразу после входа | `COOKIE_SECURE=true` без HTTPS | Выключить в разработке |
| CORS-ошибки в браузере | Неверный `CORS_ORIGINS` | Указать точный origin фронтенда или `["*"]` |
| Расходы не сходятся со счётом RouterAI | Стоимость считается по прайс-листу каталога, провайдер её в ответе не возвращает | Обновить цены в `/admin/models`; сверить расход в кабинете RouterAI |
| В production браузер стучится на `localhost:8000` | Образ frontend собран без `NEXT_PUBLIC_API_URL` | Задать переменную в `.env.production` и пересобрать: `make prod-up` |
| nginx не стартует: `cannot load certificate` | Сертификата ещё нет | `make prod-cert EMAIL=…` до `make prod-up` |
| Весь сайт отвечает `502` сразу после пересборки | nginx запомнил адреса api и frontend при чтении конфигурации, а контейнеры пересоздались с новыми | `make prod-up` перечитывает её сам; вручную — `exec nginx nginx -s reload` |
| `Permission denied (publickey)` при `git clone`/`git pull` | Репозиторий приватный, deploy key не заведён или git берёт другой ключ | Проверить `ssh -T git@github.com` и `IdentityFile` в `~/.ssh/config` |
| Certbot: `Timeout during connect` | DNS не указывает на сервер или порт 80 закрыт | `dig +short <домен>`, проверить фаервол Timeweb |
| Файл не скачивается локально | Не задан `S3_PUBLIC_ENDPOINT_URL` | Должен быть `http://localhost:9000` |
| `NoSuchBucket` при загрузке | Бакет не создан | `docker compose up minio-init` |
| `502` при загрузке файла с русским именем, а `put_object` из контейнера проходит | Кириллица и пробелы в ключе объекта: хранилище кодирует путь в подписи иначе, чем клиент | Обновиться — ключ приводится к ASCII (`object_key_slug`); имя файла остаётся в БД |
| `worker` вечно `unhealthy`, задачи при этом выполняются | Проверка из общего с API образа опрашивала HTTP-порт, которого у arq нет | Обновиться: живость воркера проверяется по его отметке в Redis |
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
- [ ] Проверен `RUN_MAX_COST_RUB`
- [ ] Заданы реквизиты ЮKassa, в её кабинете указан адрес уведомлений, и тестовый платёж дошёл до баланса
- [ ] Настроены оповещения мониторинга
- [ ] `BOOTSTRAP_ADMIN_EMAIL` указывает на реальный адрес администратора
- [ ] Пройден сценарий: вход → онбординг → сообщение Alex → делегирование → документ
