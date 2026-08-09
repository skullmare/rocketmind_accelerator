"""Реэкспорт ORM-моделей.

Импорт всех моделей в одном месте нужен, чтобы Alembic видел полную метадату
и чтобы строковые ссылки в relationship разрешались корректно.
"""

from app.db.models.ai import (
    ALEX_AGENT_KEY,
    Agent,
    AgentKnowledgeBase,
    AgentTool,
    AIModel,
    Tool,
)
from app.db.models.audit import AuditLog, IntegrationSecret
from app.db.models.billing import (
    BalanceEntry,
    CompanyBalance,
    Payment,
    UsageRecord,
    UserBalance,
    UserBalanceEntry,
)
from app.db.models.conversation import (
    ConversationSummary,
    Message,
    MessageRole,
    MessageStatus,
)
from app.db.models.enums import (
    AgentCategory,
    BalanceEntryKind,
    CompanyRole,
    DocumentStatus,
    FilePurpose,
    FileScanStatus,
    OtpPurpose,
    PaymentStatus,
    ProjectStatus,
    RunStatus,
    StepStatus,
    UsageKind,
)
from app.db.models.identity import AuthCode, Role, User, UserRole, UserSession
from app.db.models.knowledge import (
    EMBEDDING_DIM,
    Document,
    DocumentChunk,
    KnowledgeBase,
)
from app.db.models.run import Run, RunEvent, RunStep
from app.db.models.storage import StoredFile
from app.db.models.workspace import Company, CompanyMember, Project

__all__ = [
    "ALEX_AGENT_KEY",
    "EMBEDDING_DIM",
    "AIModel",
    "Agent",
    "AgentCategory",
    "AgentKnowledgeBase",
    "AgentTool",
    "AuditLog",
    "AuthCode",
    "BalanceEntry",
    "BalanceEntryKind",
    "Company",
    "CompanyBalance",
    "CompanyMember",
    "CompanyRole",
    "ConversationSummary",
    "Document",
    "DocumentChunk",
    "DocumentStatus",
    "FilePurpose",
    "FileScanStatus",
    "IntegrationSecret",
    "KnowledgeBase",
    "Message",
    "MessageRole",
    "MessageStatus",
    "OtpPurpose",
    "Payment",
    "PaymentStatus",
    "Project",
    "ProjectStatus",
    "Role",
    "Run",
    "RunEvent",
    "RunStatus",
    "RunStep",
    "StepStatus",
    "StoredFile",
    "Tool",
    "UsageKind",
    "UsageRecord",
    "User",
    "UserBalance",
    "UserBalanceEntry",
    "UserRole",
    "UserSession",
]
