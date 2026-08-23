"""Выполнение хода Alex целиком.

Этот модуль — «сборщик»: он собирает из компонентов рабочую конфигурацию хода
и отвечает за его жизненный цикл (статусы, стоимость, финальные события).
Вся предметная логика живёт в компонентах, здесь только координация.

Запускается из фонового воркера. HTTP-слой его не вызывает.

Главный инвариант модуля: **ход всегда заканчивается терминальным статусом и
финальным событием**. Пока их нет, интерфейс показывает «Alex думает» и не
принимает новые сообщения проекта, поэтому завершение обеспечивается тремя
рубежами:

  1. `TurnControl` — отмена пользователем и предельное время хода;
  2. `supervise()` — принудительная остановка зависшего хода;
  3. `_finalize_safely()` — запись финала через отдельную сессию, если
     основная стала непригодна (обрыв соединения, отмена посреди запроса).
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.alex import generate_conversation_title
from app.ai.agents.context import BusinessContext
from app.ai.agents.conversation_memory import ConversationMemory
from app.ai.agents.guardrails import wrap_untrusted
from app.ai.agents.repository import AgentRepository
from app.ai.events.bus import EventBus
from app.ai.events.publisher import RunEventPublisher
from app.ai.events.timeline import build_timeline
from app.ai.events.types import EventType
from app.ai.llm.circuit_breaker import CircuitBreaker
from app.ai.llm.cost import ModelPricing
from app.ai.llm.gateway import BudgetExhausted, LLMGateway, ModelBinding
from app.ai.orchestration.budget import BudgetExceeded, RunBudget
from app.ai.orchestration.cancellation import (
    CancellationSignal,
    TurnCancelled,
    TurnControl,
    supervise,
)
from app.ai.orchestration.engine import ConversationEngine, TurnResult
from app.ai.orchestration.liveness import RunHeartbeat
from app.ai.providers.factory import create_embedding_provider, create_llm_provider
from app.ai.tools.registry import ToolFactory
from app.billing.recorder import BillingUsageRecorder
from app.billing.usage import UsageService
from app.core.config import Settings
from app.core.errors import ExternalServiceError
from app.core.logging import bind_log_context, get_logger
from app.db.models import (
    AIModel,
    Company,
    CompanyMember,
    Message,
    MessageStatus,
    Project,
    Run,
    RunStatus,
    StoredFile,
    User,
)
from app.db.models.enums import TERMINAL_RUN_STATUSES
from app.db.session import SessionGuard, execute_update, session_scope
from app.knowledge.vector_store import VectorStore
from app.services.conversation_service import ConversationService
from app.services.document_service import DocumentService
from app.storage.s3 import S3Storage

log = get_logger(__name__)

MAX_ATTACHMENT_CHARS = 30_000
#: Потолок числа событий, сворачиваемых в пайплайн одного хода.
MAX_TIMELINE_EVENTS = 20_000


@dataclass(frozen=True, slots=True)
class _Fallback:
    """Чем закончить ход, если основная запись финала не удалась.

    Аварийный путь обязан объяснить пользователю то же самое, что объяснил бы
    обычный: остановленный ход остаётся остановленным, а не становится
    «внутренней ошибкой».
    """

    status: str
    reason: str
    stage: str

    @property
    def cancelled(self) -> bool:
        return self.status == RunStatus.cancelled

    @property
    def message_status(self) -> str:
        return MessageStatus.cancelled if self.cancelled else MessageStatus.failed

    @property
    def event(self) -> EventType:
        return EventType.run_cancelled if self.cancelled else EventType.run_failed

    @property
    def error_message(self) -> str | None:
        """Остановка по кнопке — не ошибка, и в карточке хода её быть не должно."""
        return None if self.cancelled else self.reason

    @classmethod
    def of(cls, stop: TurnCancelled) -> _Fallback:
        if stop.kind == "timeout":
            return cls(RunStatus.timed_out, stop.reason, "timeout")
        return cls(RunStatus.cancelled, stop.reason, "cancelled")

    @classmethod
    def internal(cls) -> _Fallback:
        return cls(RunStatus.failed, "Ход прерван внутренней ошибкой", "internal")


@dataclass(slots=True)
class TurnEntities:
    """Сущности, участвующие в ходе."""

    run: Run
    project: Project
    company: Company
    author: User
    position: str | None


class TurnRunner:
    """Оркестрирует один ход Alex от статуса `queued` до финального события."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        redis: Redis,
        storage: S3Storage,
    ) -> None:
        self._session = session
        self._guard = SessionGuard(session)
        self._settings = settings
        self._redis = redis
        self._storage = storage

    async def execute(self, run_id: UUID) -> None:
        """Выполняет ход. Все ошибки переводятся в понятный пользователю статус."""
        # Признак жизни ставится первым же действием, до любых обращений к БД.
        # С этого мгновения ход перестаёт выглядеть брошенным: уборка потерянных
        # ходов и кнопка «Остановить» смотрят именно на эту отметку, а до неё у
        # хода, только что взятого из очереди, не было ни одного доказательства,
        # что им кто-то занимается.
        heartbeat = RunHeartbeat(self._redis, run_id)
        await heartbeat.touch()

        entities = await self._load_entities(run_id)
        if entities is None:
            log.warning("turn_run_missing", run_id=str(run_id))
            await heartbeat.clear()
            return

        run = entities.run
        if run.status != RunStatus.queued:
            # За работу не берёмся — и отметку за собой убираем, иначе ход
            # ещё полторы минуты выглядел бы занятым.
            log.info("turn_already_processed", run_id=str(run_id), status=run.status)
            await heartbeat.clear()
            return

        bind_log_context(
            run_id=str(run.id),
            project_id=str(run.project_id),
            company_id=str(run.company_id),
        )

        bus = EventBus(self._redis)
        publisher = RunEventPublisher(bus, self._guard, run.id)
        conversation = ConversationService(
            self._session, UsageService(self._session, self._settings)
        )

        budget = RunBudget.from_settings(
            self._settings, max_cost_rub=float(run.budget.get("max_cost_rub") or 0) or None
        )
        control = TurnControl(
            signal=CancellationSignal(self._redis, run.id),
            heartbeat=heartbeat,
            timeout_seconds=budget.timeout_seconds,
        )

        async with control:
            if not await self._start_run(run, budget):
                log.info("turn_claimed_elsewhere", run_id=str(run_id))
                return

            assistant_message = await conversation.create_assistant_placeholder(run)
            await self._session.commit()

            await publisher.emit(
                EventType.run_started,
                {"run_id": str(run.id), "title": run.title, "project_id": str(run.project_id)},
            )

            provider = create_llm_provider(self._settings)
            started = time.monotonic()
            gateway = LLMGateway(
                provider,
                breaker=CircuitBreaker(self._redis, "routerai"),
                max_cost_rub=budget.max_cost_rub,
                # Каждый вызов модели списывается с баланса компании сразу —
                # см. `BillingUsageRecorder`.
                usage_sink=BillingUsageRecorder(
                    self._settings,
                    company_id=run.company_id,
                    run_id=run.id,
                    project_id=run.project_id,
                ),
            )

            try:
                try:
                    result = await supervise(
                        self._run_engine(
                            entities, gateway, publisher, budget, assistant_message, control
                        ),
                        control,
                    )
                except TurnCancelled as stop:
                    fallback = _Fallback.of(stop)
                    finalizer = self._finalize_cancelled(run, assistant_message, publisher, stop)
                except (BudgetExceeded, BudgetExhausted) as exc:
                    fallback = _Fallback(RunStatus.failed, str(exc), "budget")
                    finalizer = self._finalize_failure(
                        run, assistant_message, publisher, str(exc), stage="budget"
                    )
                except ExternalServiceError as exc:
                    fallback = _Fallback(RunStatus.failed, exc.message, "provider")
                    finalizer = self._finalize_failure(
                        run, assistant_message, publisher, exc.message, stage="provider"
                    )
                except Exception as exc:  # ход не должен ронять воркер
                    log.exception("turn_failed", run_id=str(run.id), error=str(exc))
                    fallback = _Fallback.internal()
                    finalizer = self._finalize_failure(
                        run,
                        assistant_message,
                        publisher,
                        "Внутренняя ошибка при обработке запроса",
                        stage="internal",
                    )
                else:
                    # Успешный ход тоже может не записаться: сессия могла
                    # пострадать раньше. Тогда пользователь увидит хотя бы
                    # честную ошибку, а не бесконечную работу.
                    fallback = _Fallback.internal()
                    finalizer = self._finalize_success(
                        entities, assistant_message, result, gateway, publisher, started
                    )

                await self._finalize_safely(run, assistant_message, finalizer, fallback)
            finally:
                # Пайплайн сохраняется в любом исходе — в том числе после
                # отмены и ошибки: пользователь должен видеть, до какого места
                # дошла работа.
                await self._persist_timeline(bus, run, assistant_message)
                self._store_run_usage(run, gateway)
                await provider.aclose()
                await self._commit_quietly()

    async def _start_run(self, run: Run, budget: RunBudget) -> bool:
        """Забирает ход в работу, если он всё ещё ждёт исполнителя.

        Условие на статус в самой записи разводит воркер и уборку потерянных
        ходов: они решают об одном и том же ходе противоположное, и выиграть
        должен ровно один. Проигравший воркер просто не берётся за работу,
        вместо того чтобы делать её для хода, уже закрытого в интерфейсе.
        """
        started_at = datetime.now(UTC)
        changed = await execute_update(
            self._session,
            update(Run)
            .where(Run.id == run.id, Run.status == RunStatus.queued)
            .values(status=RunStatus.running, started_at=started_at, budget=budget.snapshot()),
        )
        if changed != 1:
            await self._session.rollback()
            return False

        run.status = RunStatus.running
        run.started_at = started_at
        run.budget = budget.snapshot()
        return True

    async def _finalize_safely(
        self,
        run: Run,
        message: Message,
        finalizer: Coroutine[Any, Any, None],
        fallback: _Fallback,
    ) -> None:
        """Записывает финал хода, чего бы это ни стоило.

        Обычный путь — сессия хода. Если она уже непригодна (соединение
        оборвалось, запрос был прерван жёсткой отменой), финал пишется через
        отдельную сессию: ход, оставшийся без терминального статуса, навсегда
        подвешивает проект в интерфейсе.
        """
        try:
            await finalizer
            return
        except Exception as exc:  # noqa: BLE001 - у финала есть запасной путь
            log.warning("turn_finalize_failed", run_id=str(run.id), error=str(exc))
            await self._rollback_quietly()

        await self._force_terminal_state(run.id, message.id, fallback)

    async def _rollback_quietly(self) -> None:
        """Пытается откатить сессию, не мешая аварийному пути.

        Сессия могла стать непригодной как раз потому, что её кто-то не
        отпустил, — тогда и откат в неё не пройдёт. Настаивать нельзя:
        следом идёт запись финала через отдельную сессию, и ошибка отката
        не должна её отменить.
        """
        try:
            await self._session.rollback()
        except Exception as exc:  # noqa: BLE001 - откат не обязателен для финала
            log.warning("turn_rollback_failed", error=str(exc))

    async def _force_terminal_state(
        self, run_id: UUID, message_id: UUID, fallback: _Fallback
    ) -> None:
        """Аварийная запись терминального статуса через новую сессию.

        Исход берётся тот же, что и на обычном пути: остановленный ход обязан
        остаться остановленным, а не превратиться в «внутреннюю ошибку» —
        пользователь нажал кнопку и должен увидеть результат своего действия.
        """
        try:
            async with session_scope() as session:
                run = await session.get(Run, run_id)
                if run is not None and run.status not in TERMINAL_RUN_STATUSES:
                    run.status = fallback.status
                    run.error_message = fallback.error_message
                    run.finished_at = datetime.now(UTC)
                message = await session.get(Message, message_id)
                if message is not None and message.status == MessageStatus.streaming:
                    message.status = fallback.message_status
                    if not message.content:
                        message.content = fallback.reason
                await session.flush()

                guard = SessionGuard(session)
                await RunEventPublisher(EventBus(self._redis), guard, run_id).emit(
                    fallback.event,
                    {"run_id": str(run_id), "reason": fallback.reason, "stage": fallback.stage},
                )
        except Exception as exc:  # noqa: BLE001 - дальше отвечает уборщик потерянных ходов
            log.error("turn_force_finalize_failed", run_id=str(run_id), error=str(exc))

    async def _commit_quietly(self) -> None:
        """Фиксирует остаток изменений, не срывая завершение задачи."""
        try:
            await self._guard.commit()
        except Exception as exc:  # noqa: BLE001 - терминальный статус уже записан
            log.warning("turn_commit_failed", error=str(exc))
            await self._rollback_quietly()

    async def _persist_timeline(self, bus: EventBus, run: Run, message: Message) -> None:
        """Сворачивает события хода в пайплайн и сохраняет его в сообщении.

        Свёртка выполняется один раз по завершении хода, а не при каждом
        открытии чата: события одного хода — это сотни строк, и разворачивать
        их на каждый показ истории было бы расточительно.
        """

        async def persist(session: AsyncSession) -> None:
            events = await bus.replay(session, run.id, limit=MAX_TIMELINE_EVENTS)
            message.timeline = build_timeline(events)
            await session.flush()

        try:
            # Через guard: прерванная операция могла ещё не отпустить сессию.
            await self._guard.run(persist)
        except Exception as exc:  # noqa: BLE001 - без пайплайна ход всё равно завершён
            log.warning("timeline_persist_failed", run_id=str(run.id), error=str(exc))

    # --- Основной прогон ----------------------------------------------------

    async def _run_engine(
        self,
        entities: TurnEntities,
        gateway: LLMGateway,
        publisher: RunEventPublisher,
        budget: RunBudget,
        assistant_message: Message,
        control: TurnControl,
    ) -> TurnResult:
        """Готовит окружение и запускает диалоговый движок."""
        run = entities.run
        embeddings = create_embedding_provider(self._settings)
        vector_store = VectorStore(self._guard, embeddings)
        tool_factory = ToolFactory(self._settings, vector_store)
        repository = AgentRepository(self._session, self._settings, tool_factory)
        memory = ConversationMemory(self._session)

        engine = ConversationEngine(
            guard=self._guard,
            gateway=gateway,
            publisher=publisher,
            repository=repository,
            memory=memory,
            budget=budget,
            control=control,
            document_builder=self._make_document_builder(entities),
        )

        trigger = await self._load_trigger_message(run)
        await self._inject_attachments(trigger)

        try:
            return await engine.run_turn(
                run=run,
                business=self._build_business_context(entities),
                user_message=trigger,
                assistant_message=assistant_message,
            )
        finally:
            run.plan = {"items": engine.current_plan}
            await embeddings.aclose()

    def _make_document_builder(
        self, entities: TurnEntities
    ) -> Callable[..., Awaitable[dict[str, object]]]:
        """Замыкание, которым движок создаёт документы.

        Документ собирается в собственной сессии, а не в сессии хода. Причин
        две: сборка идёт параллельно с работой агентов (одна сессия этого не
        выдерживает), а сам документ — законченная единица работы, которая
        должна сохраниться независимо от того, чем закончится ход.
        """

        async def build(*, title: str, content: str, kind: str) -> dict[str, object]:
            async with session_scope() as session:
                documents = DocumentService(session, self._storage, self._settings)
                artifact, url = await documents.create(
                    company_id=entities.company.id,
                    project_id=entities.project.id,
                    run_id=entities.run.id,
                    title=title,
                    markdown=content,
                    kind=kind,
                )
                return artifact.to_event_payload(url)

        return build

    async def _load_trigger_message(self, run: Run) -> Message:
        """Сообщение пользователя, запустившее ход."""
        if run.trigger_message_id is not None:
            message = await self._session.get(Message, run.trigger_message_id)
            if message is not None:
                return message
        raise ExternalServiceError("Исходное сообщение хода не найдено")

    async def _inject_attachments(self, message: Message) -> None:
        """Извлекает текст вложений и кладёт его рядом с сообщением.

        Текст попадает в отдельное поле `attachments_text`, а не в `content`:
        содержимое файлов нужно модели, но не пользователю — он приложил эти
        файлы сам и в своей реплике должен видеть карточки вложений, а не их
        распечатку. Модели текст добавляет память диалога.

        Содержимое файлов — недоверенные данные, поэтому оборачивается
        соответствующим блоком. Извлечение выполняется один раз: результат
        сохраняется в сообщении и переиспользуется в следующих ходах.
        """
        if not message.attachments or message.attachments_text is not None:
            return

        from app.knowledge.extraction import extract_text

        blocks: list[str] = []
        for attachment in message.attachments:
            file_id = attachment.get("file_id")
            if not file_id:
                continue
            stored = await self._session.get(StoredFile, UUID(str(file_id)))
            if stored is None:
                continue
            try:
                data = await self._storage.download(stored.object_key)
                text = extract_text(data, stored.content_type)
            except Exception as exc:  # noqa: BLE001 - нечитаемый файл не рушит ход
                log.warning("attachment_extract_failed", file_id=str(file_id), error=str(exc))
                blocks.append(f"[Файл «{stored.filename}» прочитать не удалось]")
                continue
            blocks.append(
                wrap_untrusted(
                    text[:MAX_ATTACHMENT_CHARS], source="user_file", label=stored.filename
                )
            )

        if blocks:
            message.attachments_text = "\n\n".join(blocks)
            await self._session.flush()

    def _build_business_context(self, entities: TurnEntities) -> BusinessContext:
        company, project, author = entities.company, entities.project, entities.author
        return BusinessContext(
            company_id=company.id,
            company_name=company.name,
            company_industry=company.industry,
            company_description=company.description,
            company_stage=company.stage,
            user_name=author.full_name,
            user_role=entities.position,
            user_about=author.about,
            project_id=project.id,
            project_name=project.name,
            project_description=project.description,
            project_goal=project.goal,
        )

    # --- Завершение хода ----------------------------------------------------

    async def _finalize_success(
        self,
        entities: TurnEntities,
        assistant_message: Message,
        result: TurnResult,
        gateway: LLMGateway,
        publisher: RunEventPublisher,
        started: float,
    ) -> None:
        run = entities.run

        assistant_message.content = result.content
        assistant_message.status = MessageStatus.completed
        assistant_message.artifacts = result.artifacts
        assistant_message.meta = {
            "agents_used": result.agents_used,
            "cost_rub": round(gateway.usage.cost_rub, 6),
            "iterations": result.iterations,
        }

        run.status = RunStatus.completed
        run.finished_at = datetime.now(UTC)
        run.cost_rub = round(gateway.usage.cost_rub, 6)
        run.input_tokens = gateway.usage.input_tokens
        run.output_tokens = gateway.usage.output_tokens
        run.result = {"content": result.content, "artifacts": result.artifacts}
        await self._guard.flush()

        duration = round(time.monotonic() - started, 2)
        await publisher.emit(
            EventType.message_completed,
            {
                "message_id": str(assistant_message.id),
                "artifacts": result.artifacts,
                "cost_rub": round(gateway.usage.cost_rub, 4),
                "agents_used": result.agents_used,
                "duration_seconds": duration,
            },
        )
        await publisher.emit(
            EventType.run_finished,
            {
                "run_id": str(run.id),
                "status": RunStatus.completed.value,
                "duration_seconds": duration,
                "cost_rub": round(gateway.usage.cost_rub, 4),
            },
        )
        await self._post_turn_maintenance(entities, gateway)

    async def _finalize_cancelled(
        self,
        run: Run,
        assistant_message: Message,
        publisher: RunEventPublisher,
        stop: TurnCancelled,
    ) -> None:
        """Закрывает остановленный ход, сохраняя всё, что успело наработаться."""
        timed_out = stop.kind == "timeout"
        assistant_message.status = MessageStatus.failed if timed_out else MessageStatus.cancelled
        if not assistant_message.content:
            assistant_message.content = (
                "Работа прервана: превышено время выполнения."
                if timed_out
                else "Выполнение остановлено."
            )
        run.status = RunStatus.timed_out if timed_out else RunStatus.cancelled
        run.error_message = stop.reason[:1000] if timed_out else None
        run.finished_at = datetime.now(UTC)
        await self._guard.flush()

        # Оба исхода — терминальные события: интерфейс гасит плашку работы
        # именно по ним, поэтому событие обязано уйти в любом случае.
        if timed_out:
            await publisher.emit(
                EventType.run_failed,
                {"run_id": str(run.id), "reason": stop.reason, "stage": "timeout"},
            )
        else:
            await publisher.emit(
                EventType.run_cancelled,
                {"run_id": str(run.id), "reason": stop.reason},
            )

    async def _finalize_failure(
        self,
        run: Run,
        assistant_message: Message,
        publisher: RunEventPublisher,
        message: str,
        *,
        stage: str,
    ) -> None:
        assistant_message.status = MessageStatus.failed
        if not assistant_message.content:
            assistant_message.content = f"Не удалось завершить работу: {message}"
        run.status = RunStatus.failed
        run.error_message = message[:1000]
        run.finished_at = datetime.now(UTC)
        await self._guard.flush()

        await publisher.error(message, code=f"turn_{stage}")
        await publisher.emit(
            EventType.run_failed, {"run_id": str(run.id), "reason": message, "stage": stage}
        )

    async def _post_turn_maintenance(self, entities: TurnEntities, gateway: LLMGateway) -> None:
        """Заголовок проекта и свёртка истории — после ответа пользователю."""
        utility = await self._utility_binding()
        project = entities.project

        if project.name.strip().lower() in {"", "новый проект", "new project"}:
            project.name = await generate_conversation_title(
                gateway, utility, entities.run.user_input
            )
            await self._session.flush()

        try:
            await ConversationMemory(self._session).compact_if_needed(project.id, gateway, utility)
        except Exception as exc:  # noqa: BLE001 - свёртка не критична для ответа
            log.warning("compaction_failed", project_id=str(project.id), error=str(exc))

    async def _utility_binding(self) -> ModelBinding:
        """Модель служебных задач вместе с её реальными ценами.

        Цены берутся из каталога моделей, а не задаются константой: служебные
        вызовы тоже списываются с баланса компании, и платить она должна по
        тому же прайсу, что и за основную работу.
        """
        result = await self._session.execute(
            select(AIModel).where(AIModel.model_key == self._settings.utility_model).limit(1)
        )
        model = result.scalar_one_or_none()
        return ModelBinding(
            model_key=self._settings.utility_model,
            pricing=ModelPricing(
                input_per_1m=model.input_price_per_1m if model else 0.0,
                output_per_1m=model.output_price_per_1m if model else 0.0,
            ),
            temperature=0.3,
            max_output_tokens=1_200,
        )

    # --- Загрузка данных ----------------------------------------------------

    async def _load_entities(self, run_id: UUID) -> TurnEntities | None:
        run = await self._session.get(Run, run_id)
        if run is None:
            return None

        project = await self._session.get(Project, run.project_id)
        company = await self._session.get(Company, run.company_id)
        author = await self._session.get(User, run.created_by)
        if project is None or company is None or author is None:
            return None

        position = await self._session.scalar(
            select(CompanyMember.position).where(
                CompanyMember.company_id == company.id,
                CompanyMember.user_id == author.id,
            )
        )
        return TurnEntities(
            run=run, project=project, company=company, author=author, position=position
        )

    @staticmethod
    def _store_run_usage(run: Run, gateway: LLMGateway) -> None:
        """Переносит итоги потребления хода в сам ход.

        Списание с баланса уже произошло при каждом вызове модели; здесь
        сохраняется только сводка для карточки хода — в том числе при отмене
        и ошибке, когда `_finalize_success` не отрабатывал.
        """
        run.cost_rub = round(gateway.usage.cost_rub, 6)
        run.input_tokens = gateway.usage.input_tokens
        run.output_tokens = gateway.usage.output_tokens
