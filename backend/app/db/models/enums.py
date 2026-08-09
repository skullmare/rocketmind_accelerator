"""Перечисления доменной модели.

Хранятся в БД как строки (`VARCHAR`), а не как нативные PostgreSQL enum:
добавление значения не требует миграции типа и блокировки таблицы.
"""

from __future__ import annotations

from enum import StrEnum


class CompanyRole(StrEnum):
    """Роль пользователя внутри компании (RBAC уровня компании)."""

    owner = "owner"
    admin = "admin"
    member = "member"
    viewer = "viewer"


ROLE_ORDER: dict[CompanyRole, int] = {
    CompanyRole.viewer: 0,
    CompanyRole.member: 1,
    CompanyRole.admin: 2,
    CompanyRole.owner: 3,
}


class OtpPurpose(StrEnum):
    login = "login"
    signup = "signup"


class ProjectStatus(StrEnum):
    active = "active"
    archived = "archived"


class RunStatus(StrEnum):
    queued = "queued"
    planning = "planning"
    running = "running"
    synthesizing = "synthesizing"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"
    timed_out = "timed_out"


TERMINAL_RUN_STATUSES = {
    RunStatus.completed,
    RunStatus.failed,
    RunStatus.cancelled,
    RunStatus.timed_out,
}


class StepStatus(StrEnum):
    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"
    skipped = "skipped"


class DocumentStatus(StrEnum):
    pending = "pending"
    processing = "processing"
    indexed = "indexed"
    failed = "failed"


class FileScanStatus(StrEnum):
    pending = "pending"
    clean = "clean"
    rejected = "rejected"


class FilePurpose(StrEnum):
    """Зачем файл загружен.

    Назначение задаётся в момент загрузки и потом не меняется: одно и то же
    хранилище держит и документы баз знаний, и вложения переписки, и аватарки
    агентов, а это принципиально разные вещи. Без такой пометки аватарка агента
    оказывалась в списке файлов, предлагаемых базе знаний.
    """

    #: Документ базы знаний. Только такие файлы подключаются к базам повторно.
    knowledge_document = "knowledge_document"
    #: Файл, приложенный к сообщению в проекте.
    chat_attachment = "chat_attachment"
    #: Аватарка агента (анфас или «думающая»).
    agent_avatar = "agent_avatar"
    #: Результат работы агентов: PDF или Markdown, созданный системой.
    generated = "generated"


class UsageKind(StrEnum):
    llm = "llm"
    embedding = "embedding"
    tool = "tool"


class BalanceEntryKind(StrEnum):
    """Тип движения по балансу — компании или личному балансу пользователя."""

    topup = "topup"
    charge = "charge"
    refund = "refund"
    adjustment = "adjustment"
    #: Приветственное начисление новой компании. Больше не выдаётся; значение
    #: остаётся ради уже записанных движений — журнал баланса неизменяем.
    welcome = "welcome"
    #: Перевод между личным балансом и балансом компании.
    transfer_in = "transfer_in"
    transfer_out = "transfer_out"


class PaymentStatus(StrEnum):
    """Состояние платежа в ЮKassa.

    Названия повторяют статусы провайдера: любое переименование пришлось бы
    отображать туда-обратно, а это лишний источник расхождений.
    """

    pending = "pending"
    waiting_for_capture = "waiting_for_capture"
    succeeded = "succeeded"
    canceled = "canceled"


class AgentCategory(StrEnum):
    orchestration = "orchestration"
    strategy = "strategy"
    research = "research"
    marketing = "marketing"
    product = "product"
    finance = "finance"
    operations = "operations"
    reporting = "reporting"
