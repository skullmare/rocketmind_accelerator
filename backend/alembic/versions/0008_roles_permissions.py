"""Роли администрирования и права.

Доступ к админ-панели перестаёт быть одним флагом «администратор платформы»:
администратор собирает роли из списка прав и выдаёт их пользователям, а те
видят только разрешённые разделы.

Миграция создаёт системную роль со всеми правами и выдаёт её тем, кто уже
был администратором платформы: иначе после обновления доступ к админке
пропал бы у всех.

Revision ID: 0008_roles_permissions
Revises: 0007_file_purpose
Create Date: 2026-08-09
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.permissions import (
    ALL_PERMISSIONS,
    SYSTEM_ROLE_DESCRIPTION,
    SYSTEM_ROLE_KEY,
    SYSTEM_ROLE_NAME,
)

revision: str = "0008_roles_permissions"
down_revision: str | None = "0007_file_purpose"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "roles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column(
            "permissions",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_roles")),
    )
    op.create_index(op.f("ix_roles_key"), "roles", ["key"], unique=True)

    op.create_table(
        "user_roles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("role_id", sa.UUID(), nullable=False),
        sa.Column("granted_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_roles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name=op.f("fk_user_roles_role_id_roles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["granted_by"],
            ["users.id"],
            name=op.f("fk_user_roles_granted_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_roles")),
        sa.UniqueConstraint("user_id", "role_id", name="uq_user_roles_user_role"),
    )
    op.create_index(op.f("ix_user_roles_user_id"), "user_roles", ["user_id"], unique=False)
    op.create_index(op.f("ix_user_roles_role_id"), "user_roles", ["role_id"], unique=False)

    permissions = json.dumps(sorted(permission.value for permission in ALL_PERMISSIONS))
    op.execute(
        sa.text(
            """
            INSERT INTO roles (id, key, name, description, permissions, is_system)
            VALUES (gen_random_uuid(), :key, :name, :description, CAST(:permissions AS JSONB), TRUE)
            ON CONFLICT (key) DO NOTHING
            """
        ).bindparams(
            key=SYSTEM_ROLE_KEY,
            name=SYSTEM_ROLE_NAME,
            description=SYSTEM_ROLE_DESCRIPTION,
            permissions=permissions,
        )
    )

    # Доступ, который был до миграции, сохраняется: администраторы платформы
    # получают системную роль. Новым установкам её выдаёт первый вход
    # (`AuthService`) или сид.
    op.execute(
        sa.text(
            """
            INSERT INTO user_roles (id, user_id, role_id)
            SELECT gen_random_uuid(), u.id, r.id
              FROM users u
              CROSS JOIN roles r
             WHERE r.key = :key AND u.is_platform_admin IS TRUE
            ON CONFLICT ON CONSTRAINT uq_user_roles_user_role DO NOTHING
            """
        ).bindparams(key=SYSTEM_ROLE_KEY)
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_user_roles_role_id"), table_name="user_roles")
    op.drop_index(op.f("ix_user_roles_user_id"), table_name="user_roles")
    op.drop_table("user_roles")
    op.drop_index(op.f("ix_roles_key"), table_name="roles")
    op.drop_table("roles")
