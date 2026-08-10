# Backend R-Accelerator

Python 3.11 · FastAPI · SQLAlchemy 2.0 (async) · PostgreSQL 16 + pgvector · Redis · arq

---

## 1. Структура

```
backend/app/
├── main.py                 сборка ASGI-приложения, middleware, health
├── core/                   сквозные механизмы (не знают о домене)
│   ├── config.py           настройки из окружения (pydantic-settings)
│   ├── logging.py          structlog + редактирование секретов
│   ├── security.py         JWT, argon2, Fernet
│   ├── errors.py           доменные исключения → HTTP-ответы
│   ├── net.py              SSRF-guard для исходящих запросов
│   ├── permissions.py      права администрирования (закрытый список)
│   ├── rate_limit.py       лимиты на Redis
│   └── redis.py            клиент Redis
├── db/
│   ├── base.py             Base, миксины, соглашения об именах ограничений
│   ├── session.py          движок, фабрика сессий, SessionGuard
│   ├── seed.py             первичное наполнение (роль, агенты, инструменты, модели)
│   └── models/             ORM-модели по доменам
├── schemas/                Pydantic DTO — граница API
├── api/
│   ├── deps.py             зависимости: сессия, пользователь, сервисы, доступ
│   └── v1/routes/          HTTP-слой
├── services/               бизнес-логика (юз-кейсы)
├── ai/
│   ├── providers/          абстракция LLM + RouterAI
│   ├── llm/                шлюз: retry, circuit breaker, стоимость
│   ├── agents/             рантайм агентов, память, guardrails, каталог
│   ├── tools/              инструменты агентов
│   ├── orchestration/      движок, план, исполнитель, бюджет, остановка хода
│   └── events/             типы событий, шина, публикатор, пайплайн хода
├── knowledge/              chunking, извлечение текста, vector store, ingestion
├── storage/                S3, валидация файлов
├── billing/                баланс, цены, учёт потребления, ЮKassa
└── workers/                arq: очередь, воркер и его проверка живости
```

### Границы слоёв

```
routes → services → {models, ai, storage, knowledge, billing}
```

* **Route** не содержит бизнес-логики и не ходит в БД напрямую. Его работа —
  распарсить запрос, вызвать сервис, собрать DTO.
* **Service** не знает про HTTP: ни `Request`, ни статус-кодов. Он бросает
  доменные исключения, а `core/errors.py` переводит их в ответы.
* **AI-слой** не импортирует `app.api` и ничего не знает про HTTP.
* **ORM-модель** не знает про Pydantic.

Нарушение этих границ — повод не принимать изменение.

---

## 2. Модель данных

| Таблица | Назначение | Ключевые поля |
|---|---|---|
| `users` | Пользователи | `email`, `about`, `is_platform_admin` (производный от системной роли) |
| `roles` | Роли администрирования | `key`, `name`, `permissions` (JSONB), `is_system` |
| `user_roles` | Выданные пользователю роли | `user_id`, `role_id`, `granted_by` |
| `auth_codes` | Одноразовые коды входа | `code_hash`, `expires_at`, `attempts` |
| `user_sessions` | Сессии = refresh-токены | `refresh_token_hash`, `revoked_at` |
| `companies` | Компании (арендаторы) | `slug`, `industry`, `stage`, `context` |
| `company_members` | Членство и роль | `role`, `position` |
| `projects` | Проекты = чаты | `name`, `goal`, `status` |
| `messages` | Реплики диалога | `role`, `content`, `position`, `attachments`, `attachments_text`, `artifacts`, `timeline` |
| `conversation_summaries` | Свёртка старой истории | `covers_up_to_position`, `facts` |
| `runs` | Ход Alex | `status`, `plan`, `cost_rub`, `last_event_seq` |
| `run_steps` | Делегирования агентам | `agent_key`, `objective`, `status`, `wave` |
| `run_events` | Журнал событий (SSE) | `seq`, `event_type`, `payload` |
| `agents` | Агенты | `key`, `system_prompt`, `model_id`, `is_system`, `avatar_file_id`, `avatar_thinking_file_id` |
| `tools` | Инструменты | `key`, `implementation`, `config` |
| `ai_models` | Модели и цены | `model_key`, `input_price_per_1m`, `is_default` |
| `agent_tools`, `agent_knowledge_bases` | Связи агента | |
| `knowledge_bases` | Базы знаний | `company_id` (NULL = глобальная) |
| `documents`, `document_chunks` | Документы и вектора | `embedding vector(1536)` |
| `files` | Метаданные объектов S3 | `company_id` (NULL = файл платформы), `object_key`, `checksum`, `scan_status`, `purpose` |
| `company_balances` | Рублёвый баланс компании | `amount_rub`, `total_spent_rub` |
| `balance_entries` | Журнал движений по балансу | `kind`, `amount_rub`, `balance_after_rub` |
| `payments` | Пополнения через ЮKassa | `external_id`, `status`, `credited_at` |
| `usage_records` | Один вызов модели или инструмента | `resource_key`, `input_tokens`, `input_price_per_1m`, `cost_rub` |
| `user_balances` | Личный баланс пользователя | `amount_rub` |
| `user_balance_entries` | Журнал движений по личному балансу | `kind`, `amount_rub`, `balance_after_rub` |
| `audit_logs` | Аудит | `action`, `actor_user_id` |
| `integration_secrets` | Секреты интеграций | `encrypted_value` |

Перечисления хранятся строками, а не нативным PostgreSQL enum: добавление
значения не требует миграции типа и блокировки таблицы.

Все таблицы наследуют `eager_defaults = True` (`app/db/base.py`): значения,
которые вычисляет БД (`created_at`, `updated_at`), забираются сразу через
`RETURNING`. Иначе после `UPDATE` атрибут остаётся «просроченным», и первое
обращение к нему при сборке DTO ответа уходит в БД вне greenlet-контекста —
запрос падает с `MissingGreenlet`, хотя изменение уже сохранено.

---

## 3. API

Базовый префикс `/api/v1`. Полная схема — `/docs` (только вне production).

### Аутентификация

| Метод | Путь | Описание |
|---|---|---|
| POST | `/auth/request-code` | Отправить код на email |
| POST | `/auth/verify-code` | Проверить код, открыть сессию |
| POST | `/auth/refresh` | Обновить токены (с ротацией) |
| POST | `/auth/logout` | Завершить сессию |
| GET/PATCH | `/auth/me` | Профиль |
| POST | `/auth/sessions/revoke-all` | Отозвать все сессии |

### Компании и проекты

| Метод | Путь | Описание |
|---|---|---|
| GET/POST | `/companies` | Список / создание |
| GET/PATCH | `/companies/{id}` | Просмотр / изменение |
| DELETE | `/companies/{id}` | Удаление; остаток уходит владельцу (только владелец) |
| GET/POST | `/companies/{id}/members` | Участники |
| PATCH/DELETE | `/companies/{id}/members/{member_id}` | Роль / удаление (admin и owner) |
| GET/POST | `/companies/{id}/projects` | Проекты (`status=active` по умолчанию, `status=archived` — архив). При создании можно сразу отправить `first_message` |
| GET/PATCH | `/projects/{id}` | Проект |
| DELETE | `/projects/{id}` | Удаление (автор проекта или admin компании) |
| POST | `/projects/{id}/archive` · `/restore` | Архивация |
| GET | `/projects/{id}/stats` | Сводка |

Создание проекта переживает пустой баланс. Первое сообщение отправляется
тем же запросом, но нехватка денег его не отменяет: проект создаётся, ход не
стартует, а причина возвращается в `ProjectCreatedOut.first_message_error`.
Иначе онбординг нового пользователя заканчивался бы ошибкой — у новой
компании баланс нулевой, приветственных начислений в системе нет.

Роль участника меняют и участников удаляют владелец и администратор, но не
выше себя: администратор не может тронуть владельца, иначе роль admin давала
бы возможность выдавить владельца из его же компании. Компанию удаляет только
её владелец (`companies.owner_id`) — вместе с ней исчезают проекты и переписка
всех участников.

### Биллинг

Тарифов нет: объём работы ограничивает баланс компании.

| Метод | Путь | Описание |
|---|---|---|
| GET | `/companies/{id}/billing/balance` | Баланс компании |
| GET | `/companies/{id}/billing/usage` | Журнал вызовов: агент, токены, стоимость |
| GET | `/companies/{id}/billing/summary` | Свод за период |
| GET | `/companies/{id}/billing/breakdown` | Разбивка по агентам (`by=agent`) или моделям (`by=model`) |
| GET | `/companies/{id}/billing/entries` | Движения по балансу |
| POST | `/companies/{id}/billing/topup` | Создать платёж ЮKassa → ссылка на оплату |
| GET | `/companies/{id}/billing/payments` | История пополнений |
| POST | `/companies/{id}/billing/payments/{id}/refresh` | Перечитать платёж у провайдера |
| GET | `/billing/personal` | Личный баланс пользователя и его журнал |
| POST | `/companies/{id}/billing/transfer` | Перевод с личного баланса на баланс компании |
| POST | `/billing/yookassa/webhook` | Уведомление ЮKassa (без аутентификации) |

Уведомление провайдера — единственный открытый маршрут, и он никому не верит
на слово: из тела берётся только идентификатор платежа, а статус и сумма
перечитываются из API ЮKassa.

### Диалог и ходы

| Метод | Путь | Описание |
|---|---|---|
| GET | `/projects/{id}/messages` | История (пагинация по `position`) |
| POST | `/projects/{id}/messages` | Отправить сообщение → **202** + `run_id` |
| GET | `/projects/{id}/active-run` | Незавершённый ход (после перезагрузки); потерянный ход здесь же закрывается |
| GET | `/runs/{id}` | Состояние хода и делегирования |
| GET | `/runs/{id}/events` | История событий (без SSE) |
| **GET** | **`/runs/{id}/stream`** | **SSE-поток событий** |
| POST | `/runs/{id}/cancel` | Остановить ход; ход без исполнителя закрывается немедленно |

### Файлы, агенты, админ-панель

| Метод | Путь | Описание |
|---|---|---|
| POST | `/companies/{id}/files` | Загрузка (multipart) |
| GET | `/files/{id}/download` | Временная ссылка |
| DELETE | `/files/{id}` | Удаление |
| GET | `/companies/{id}/files` | Файлы компании — для переиспользования в чате |
| GET | `/agents` | Витрина агентов (без промптов) |
| GET | `/agents/{id}/avatar/{variant}` | Аватарка агента: `default` / `thinking` (открытый маршрут) |
| POST/DELETE | `/admin/agents/{id}/avatar/{variant}` | Загрузить / снять аватарку |
| CRUD | `/admin/agents`, `/admin/tools` | Управление |
| GET | `/admin/models/catalog` | Каталог RouterAI, отфильтрованный до моделей для агентов |
| POST | `/admin/models` | Подключить модель каталога (в теле только `model_key`) |
| POST | `/admin/models/sync` | Обновить цены подключённых моделей |
| CRUD | `/admin/knowledge-bases`, `/admin/documents` | Знания |
| GET | `/admin/permissions` | Список прав с подписями — для формы роли |
| CRUD | `/admin/roles` | Роли: набор прав. Системная роль только для чтения |
| GET | `/admin/users` | Пользователи: роли и остаток личного баланса |
| PUT | `/admin/users/{id}/roles` | Заменить набор ролей пользователя |
| PATCH | `/admin/users/{id}/active` | Включить или отключить учётную запись |
| GET | `/admin/users/{id}/balance` | Личный баланс и журнал движений |
| POST | `/admin/users/{id}/balance/topup` | Пополнить личный баланс |
| GET | `/admin/knowledge-bases/{id}/available-files` | Ранее загруженные документы для переиспользования (`purpose = knowledge_document`) |
| POST | `/admin/knowledge-bases/{id}/documents/from-file` | Подключить загруженный файл ссылкой |
| GET | `/admin/stats`, `/admin/audit` | Мониторинг |

#### Права администрирования

Каждый маршрут `/admin/*` закрыт своим правом; право приходит из ролей
пользователя (`app/services/access.py`, зависимости в `app/api/deps.py`).

| Право | Что открывает |
|---|---|
| `agents.manage` | `/admin/agents/*` |
| `tools.manage` | `/admin/tools/*` |
| `models.manage` | `/admin/models/*` |
| `knowledge.manage` | `/admin/knowledge-bases/*`, `/admin/documents/*` |
| `roles.manage` | Создание и изменение ролей |
| `users.manage` | Список пользователей, выдача ролей, отключение учётных записей |
| `billing.manage` | Просмотр и пополнение личных балансов |
| `audit.view` | `/admin/stats`, `/admin/audit` |

`GET /admin/users` доступен по любому из прав `users.manage` или
`billing.manage`: один и тот же список обслуживает два раздела интерфейса.
`GET /admin/permissions` доступен любому администратору — иначе нельзя
показать, какие права выданы, а собрать роль всё равно может только
держатель `roles.manage`.

Системная роль (`system_administrator`) содержит все права и защищена от
изменения и удаления. `RoleService.ensure_system_role()` при каждом запуске
сида дополняет её правами, появившимися в новой версии.

#### Назначение файла (`files.purpose`)

Хранилище общее, а файлы в нём разного рода, и по содержимому их не
различить. Назначение задаётся при загрузке и дальше решает, что с файлом
можно делать:

| Значение | Кто ставит | Где используется |
|---|---|---|
| `knowledge_document` | `POST /admin/knowledge-bases/{id}/documents` | Только такие файлы предлагает `available-files` и принимает `documents/from-file` |
| `chat_attachment` | `POST /companies/{id}/files` | Вложения сообщений проекта |
| `agent_avatar` | `POST /admin/agents/{id}/avatar/{variant}` | Картинки агентов |
| `generated` | `DocumentService` | Результаты работы агентов (PDF, Markdown) |

Правило одно: подключить к базе знаний можно только файл, который уже
загружали с этой целью. Проверка стоит в сервисе (`attach_existing_file`),
а не только в фильтре списка — иначе прямой вызов API обошёл бы её.
Дедупликация по контрольной сумме тоже учитывает назначение: одна и та же
картинка как аватарка и как вложение — два разных файла.

#### Имя файла и ключ объекта

Это две разные строки, и их намеренно не смешивают:

| | Где живёт | Что можно |
|---|---|---|
| Имя файла | `files.filename`, `sanitize_filename()` | Кириллица, пробелы — его видит пользователь |
| Ключ объекта | `files.object_key`, `UploadTarget.build_key()` | Только ASCII без пробелов (`object_key_slug()`) |

Ключ участвует в подписи SigV4: клиент считает её по процентно-кодированному
пути, и S3-совместимые хранилища кодируют его не одинаково. Ключ с кириллицей
подписывается и проверяется по-разному, запись отбивается
`SignatureDoesNotMatch` — у AWS такого расхождения нет, поэтому сбой
проявляется только в production. Уникальность даёт uuid в начале имени,
так что читаемость ключа ничего не решает.

Метаданные объекта (`x-amz-meta-*`) подчиняются тому же правилу и приводятся
к дефисной форме в `_header_safe_metadata()`: подчёркивание в имени заголовка
шлюзы нормализуют, подпись перестаёт сходиться, и запись падает с
`SignatureDoesNotMatch`. Имена приводит транспортный слой, а не вызывающие, —
доменный код продолжает пользоваться своими названиями.

Обратно к пользователю имя возвращается в заголовке скачивания
(`_content_disposition`): ASCII-вариант в `filename=` и полное имя в
`filename*=UTF-8''…` по RFC 6266. Ключ объекта нигде не разбирается обратно
на части — он непрозрачный идентификатор, поэтому уже загруженные файлы
со старыми ключами продолжают открываться.

### Формат ошибок

```json
{ "error": { "code": "quota_exceeded", "message": "…", "details": { "balance_rub": 0 } } }
```

| Код | HTTP | Когда |
|---|---|---|
| `validation_error` | 422 | Некорректные данные |
| `authentication_error` | 401 | Нет/истёк токен |
| `permission_denied` | 403 | Недостаточно прав |
| `not_found` | 404 | Ресурс не найден или чужой |
| `conflict` | 409 | Например, ход уже идёт |
| `quota_exceeded` | 402 | Недостаточно средств на балансе компании |
| `rate_limited` | 429 | Слишком часто |
| `guardrail_violation` | 400 | Сработала защита |
| `external_service_error` | 502 | Сбой провайдера |

---

## 4. Жизненный цикл хода

```
POST /projects/{id}/messages
   │  проверка прав → баланс положителен → нет активного хода
   │  сохранение Message(user) + Run(queued)
   │  enqueue_turn(run_id)  ──────────────────┐
   └─▶ 202 { message, run_id }                │
                                              ▼
                                     arq worker: process_turn
                                              │
   GET /runs/{id}/stream ◀────────────────────┤ TurnRunner
        (replay + Redis pub/sub)              │  ├─ создаёт placeholder-сообщение Alex
                                              │  ├─ собирает бизнес-контекст
                                              │  ├─ подмешивает текст вложений
                                              │  ├─ ConversationEngine.run_turn()
                                              │  │    стриминг + инструменты + агенты
                                              │  ├─ сохраняет ответ и артефакты
                                              │  ├─ сохраняет пайплайн хода
                                              │  └─ свёртка истории, заголовок проекта
                                              ▼
                                     run_finished / run_failed / run_cancelled
```

Потребление учитывается не по итогам хода, а **на каждом ответе модели**:
шлюз отдаёт выполненный вызов в `BillingUsageRecorder`, который пишет запись
потребления и списывает стоимость с баланса в отдельной короткой сессии БД.
Ход живёт минутами и коммитит результат в конце — копить списания в его
сессии значило бы терять оплаченную провайдеру работу при падении воркера.
В `finally` в ход записывается только сводка (`cost_rub`, токены), чтобы она
была видна и после отмены, и после ошибки. Платные инструменты учитываются
там же через `LLMGateway.record_tool_cost()`: веб-поиск ходит к провайдеру
сам, но оплачивает его та же компания.

### Пайплайн хода

По завершении хода события из `run_events` сворачиваются в дерево
(`app/ai/events/timeline.py`) и сохраняются в `messages.timeline`: текст Alex,
вызовы инструментов и работа вызванных агентов в порядке их выполнения.
Правила свёртки и их зеркало в браузере описаны в
[architecture.md §7](architecture.md#7-событийная-архитектура-и-sse).

Свёртка выполняется в том же `finally`, что и учёт потребления: пайплайн
нужен и при отмене, и при ошибке — пользователь должен видеть, до какого места
дошла работа. Сбой сохранения не роняет ход: ответ уже сформирован, а клиент
покажет пайплайн, собранный из потока событий.

### Гарантия завершения

Ход обязан закончиться терминальным статусом и финальным событием — иначе
интерфейс навсегда остаётся в состоянии «идёт работа», а проект не принимает
новые сообщения. За это отвечают:

| Модуль | Ответственность |
|---|---|
| `db/session.py` → `SessionGuard` | Сериализует доступ к сессии хода: параллельные агенты не ломают одно соединение, отмена не рвёт запись, ожидание очереди к сессии ограничено (`SessionBusy`) |
| `ai/orchestration/cancellation.py` | Флаг остановки в Redis, дедлайн хода, `TurnControl`, `supervise()` — кооперативная остановка с принудительной как последним средством |
| `ai/orchestration/liveness.py` | `RunHeartbeat`: ключ `run:alive:{id}` с TTL 90 с, который воркер продлевает, пока работает |
| `services/run_recovery.py` | Закрывает ходы без признаков жизни (нет отметки воркера и нет задачи в очереди): статус, сообщение ассистента, событие в поток |
| `services/turn_runner.py` | Пишет финал в любом исходе, при непригодной сессии — через отдельную |

Уборка потерянных ходов вызывается из четырёх мест: cron воркера
(`recover_lost_runs`, раз в минуту), `GET /projects/{id}/active-run`,
отправка сообщения (иначе проект заблокирован навсегда) и
`POST /runs/{id}/cancel`, если останавливать уже нечего.

Воркер и уборка спорят об одном и том же ходе, поэтому оба меняют его статус
условным UPDATE (`execute_update`): `TurnRunner._start_run` берёт ход только
из `queued`, `RunRecoveryService._claim` — только из наблюдённого статуса.
Ноль изменённых строк означает «перехватили», и проигравший отступает.

Остановка хода проверяется в трёх точках: на каждом фрагменте потокового
ответа Alex, между итерациями агента (`AgentRuntime`) и перед каждой волной
плана (`PlanExecutor`). `AgentRuntime` принимает не `TurnControl`, а узкий
протокол `StopCheck` — рантайм агента остаётся тестируемым без Redis.

---

## 5. Как добавить

### Нового агента

Кода писать не нужно. Через админ-панель `/admin/agents` или добавив запись
в `app/ai/agents/catalog.py` (тогда он появится в новых установках).

Обязательные поля: `key`, `name`, `description`, `system_prompt`, `category`.
Описание агента важно: именно его читает Alex, выбирая исполнителя.

### Новый инструмент

```python
# app/ai/tools/my_tool.py
class MyTool(BaseTool):
    implementation_key = "my_tool"

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {...}, "required": [...]}

    async def execute(self, arguments: dict, context: ToolContext) -> ToolResult:
        # Внешние вызовы — только через app.core.net (SSRF-guard) и с таймаутом.
        # Ответ внешнего мира — недоверенные данные: wrap_untrusted(...)
        return ToolResult(content=..., summary=...)
```

Зарегистрировать в `TOOL_IMPLEMENTATIONS` (`app/ai/tools/registry.py`), затем
создать инструмент в админ-панели и подключить к агентам.

### Новую модель

`/admin/models`: идентификатор RouterAI, цены за 1M токенов, лимиты.
Модель сразу доступна для назначения агентам.

### Нового AI-провайдера

Провайдер один — RouterAI, и этого достаточно: через него идут и языковые
модели, и эмбеддинги. Если провайдера всё же нужно заменить, реализуйте
протокол `LLMProvider` (`complete`, `stream`, `aclose`) и подставьте новую
реализацию в `app/ai/providers/factory.py`. **Важно:** в адаптере отбросить
поля с внутренними рассуждениями модели, а `Usage.cost_rub` заполнять только
рублями — если провайдер считает в другой валюте, перевод делается в адаптере
и нигде больше.

### Модель эмбеддингов

Задаётся переменной `EMBEDDING_MODEL` (каталог RouterAI). Модель другой
размерности требует миграции колонки `document_chunks.embedding` и
переиндексации баз знаний — соответствие проверяется тестом.

### Новый эндпоинт

1. DTO в `app/schemas/`.
2. Метод сервиса в `app/services/` (проверки доступа — здесь).
3. Роут в `app/api/v1/routes/`, зарегистрировать в `router.py`.
4. Тест на права доступа.

Если ответ — поток (`StreamingResponse`), все обращения к БД делаются **до**
возврата ответа. Сессия — зависимость запроса, и она закрывается раньше, чем
начинает отдаваться тело потока: запрос из генератора берёт из пула новое
соединение, которое уже некому вернуть. Так работает `GET /runs/{id}/stream` —
replay читается в теле обработчика, а генератор оперирует готовым списком.
Там же, до replay, открывается подписка на Redis: подписаться позже значит
потерять всё, что опубликовано за время выборки и отдачи истории.

---

## 6. Миграции

```bash
make migration m="add xyz"   # автогенерация
make migrate                 # применить
```

Правила: только через Alembic; ручной SQL в проде не выполняем; циклические
внешние ключи создаются через `use_alter`; индексы pgvector (HNSW) создаются
`op.execute` — Alembic их не генерирует.

Миграция `0008_roles_permissions` создаёт роли и выдаёт системную роль тем,
у кого стоял флаг `is_platform_admin`: после обновления доступ к админке не
теряется.

---

## 7. Тесты, линт, типы

```bash
make test        # pytest
make lint        # ruff check
make format      # ruff format + автофиксы
make typecheck   # mypy
```

Что покрыто тестами и почему — см.
[architecture.md §12](architecture.md#12-стратегия-тестирования).

Правила: набор ruff включает `S` (безопасность) и `BLE` (широкие except).
Широкий `except Exception` допустим только там, где сбой не должен ронять ход,
и обязательно сопровождается комментарием с обоснованием.

---

## 8. Локальный запуск без Docker

```bash
cd backend
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
export DATABASE_URL=postgresql+asyncpg://raccel:raccel@localhost:5432/raccel
export REDIS_URL=redis://localhost:6379/0
.venv/bin/alembic upgrade head
.venv/bin/python -m app.db.seed
.venv/bin/uvicorn app.main:app --reload           # терминал 1
.venv/bin/arq app.workers.worker.WorkerSettings   # терминал 2
```

Для писем в разработке SMTP не нужен: `EMAIL_BACKEND=console` печатает код
входа в лог API.
