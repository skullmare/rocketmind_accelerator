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
from app.db.models.billing import Subscription, UsageRecord
from app.db.models.conversation import (
    ConversationSummary,
    Message,
    MessageRole,
    MessageStatus,
)
from app.db.models.enums import (
    AgentCategory,
    CompanyRole,
    DocumentStatus,
    FileScanStatus,
    OtpPurpose,
    PlanTier,
    ProjectStatus,
    RunStatus,
    StepStatus,
    SubscriptionStatus,
    UsageKind,
)
from app.db.models.identity import AuthCode, User, UserSession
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
    "Company",
    "CompanyMember",
    "CompanyRole",
    "ConversationSummary",
    "Document",
    "DocumentChunk",
    "DocumentStatus",
    "FileScanStatus",
    "IntegrationSecret",
    "KnowledgeBase",
    "Message",
    "MessageRole",
    "MessageStatus",
    "OtpPurpose",
    "PlanTier",
    "Project",
    "ProjectStatus",
    "Run",
    "RunEvent",
    "RunStatus",
    "RunStep",
    "StepStatus",
    "StoredFile",
    "Subscription",
    "SubscriptionStatus",
    "Tool",
    "UsageKind",
    "UsageRecord",
    "User",
    "UserSession",
]
