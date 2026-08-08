"""Компании, участники и онбординг пользователя."""

from __future__ import annotations

import re
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, PermissionDenied, ValidationError
from app.db.models import Company, CompanyMember, CompanyRole, User
from app.db.models.enums import ROLE_ORDER
from app.services.access import AccessService

_SLUG_CLEAN = re.compile(r"[^a-z0-9]+")
_TRANSLIT = str.maketrans(
    {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "g",
        "д": "d",
        "е": "e",
        "ё": "e",
        "ж": "zh",
        "з": "z",
        "и": "i",
        "й": "y",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "h",
        "ц": "c",
        "ч": "ch",
        "ш": "sh",
        "щ": "sch",
        "ъ": "",
        "ы": "y",
        "ь": "",
        "э": "e",
        "ю": "yu",
        "я": "ya",
    }
)


class CompanyService:
    """Создание компаний и управление участниками."""

    def __init__(self, session: AsyncSession, access: AccessService) -> None:
        self._session = session
        self._access = access

    async def create(
        self,
        owner: User,
        *,
        name: str,
        industry: str | None = None,
        website: str | None = None,
        size: str | None = None,
        stage: str | None = None,
        description: str | None = None,
        owner_position: str | None = None,
    ) -> Company:
        """Создаёт компанию и делает пользователя её владельцем."""
        clean_name = name.strip()
        if not clean_name:
            raise ValidationError("Название компании не может быть пустым")

        company = Company(
            name=clean_name,
            slug=await self._unique_slug(clean_name),
            industry=industry,
            website=website,
            size=size,
            stage=stage,
            description=description,
            owner_id=owner.id,
        )
        self._session.add(company)
        await self._session.flush()

        self._session.add(
            CompanyMember(
                company_id=company.id,
                user_id=owner.id,
                role=CompanyRole.owner,
                position=owner_position,
            )
        )
        await self._session.flush()
        return company

    async def list_for_user(self, user: User) -> list[tuple[Company, CompanyRole]]:
        """Компании пользователя вместе с его ролью в каждой."""
        rows = await self._session.execute(
            select(Company, CompanyMember.role)
            .join(CompanyMember, CompanyMember.company_id == Company.id)
            .where(CompanyMember.user_id == user.id)
            .order_by(Company.created_at)
        )
        return [(company, CompanyRole(role)) for company, role in rows.all()]

    async def update(self, company: Company, **fields: object) -> Company:
        """Обновляет разрешённые поля компании."""
        editable = {
            "name",
            "industry",
            "website",
            "size",
            "stage",
            "description",
            "context",
        }
        for key, value in fields.items():
            if key in editable and value is not None:
                setattr(company, key, value)
        await self._session.flush()
        return company

    async def members(self, company_id: UUID) -> list[tuple[CompanyMember, User]]:
        rows = await self._session.execute(
            select(CompanyMember, User)
            .join(User, User.id == CompanyMember.user_id)
            .where(CompanyMember.company_id == company_id)
            .order_by(CompanyMember.created_at)
        )
        return list(rows.all())

    async def add_member(
        self,
        company_id: UUID,
        *,
        email: str,
        role: CompanyRole,
        position: str | None = None,
    ) -> tuple[CompanyMember, User, bool]:
        """Добавляет участника; создаёт пользователя, если его ещё нет."""
        normalized = email.strip().lower()
        result = await self._session.execute(select(User).where(User.email == normalized))
        user = result.scalar_one_or_none()

        created = False
        if user is None:
            user = User(email=normalized)
            self._session.add(user)
            await self._session.flush()
            created = True

        existing = await self._session.execute(
            select(CompanyMember).where(
                CompanyMember.company_id == company_id, CompanyMember.user_id == user.id
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise Conflict("Пользователь уже состоит в компании")

        member = CompanyMember(company_id=company_id, user_id=user.id, role=role, position=position)
        self._session.add(member)
        await self._session.flush()
        return member, user, created

    async def change_role(
        self, company_id: UUID, member_id: UUID, role: CompanyRole, *, actor_role: CompanyRole
    ) -> CompanyMember:
        """Меняет роль участника.

        Нельзя назначить роль выше собственной и нельзя снять последнего владельца.
        """
        member = await self._session.get(CompanyMember, member_id)
        if member is None or member.company_id != company_id:
            raise NotFound("Участник не найден")

        if ROLE_ORDER[role] > ROLE_ORDER[actor_role]:
            raise PermissionDenied("Нельзя назначить роль выше собственной")

        if member.role == CompanyRole.owner and role != CompanyRole.owner:
            await self._assert_not_last_owner(company_id)

        member.role = role
        await self._session.flush()
        return member

    async def remove_member(self, company_id: UUID, member_id: UUID) -> None:
        member = await self._session.get(CompanyMember, member_id)
        if member is None or member.company_id != company_id:
            raise NotFound("Участник не найден")
        if member.role == CompanyRole.owner:
            await self._assert_not_last_owner(company_id)

        await self._session.delete(member)
        await self._session.flush()

    async def _assert_not_last_owner(self, company_id: UUID) -> None:
        """Компания не может остаться без владельца."""
        owners = await self._session.scalar(
            select(func.count(CompanyMember.id)).where(
                CompanyMember.company_id == company_id,
                CompanyMember.role == CompanyRole.owner,
            )
        )
        if int(owners or 0) <= 1:
            raise Conflict("В компании должен остаться хотя бы один владелец")

    async def _unique_slug(self, name: str) -> str:
        """Формирует уникальный человекочитаемый идентификатор компании."""
        base = _SLUG_CLEAN.sub("-", name.lower().translate(_TRANSLIT)).strip("-")
        base = base[:80] or "company"

        exists = await self._session.scalar(
            select(func.count(Company.id)).where(Company.slug == base)
        )
        if not exists:
            return base
        return f"{base}-{uuid4().hex[:6]}"


class UserProfileService:
    """Профиль пользователя: рассказ о себе и завершение онбординга."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def update_profile(
        self,
        user: User,
        *,
        full_name: str | None = None,
        about: str | None = None,
        locale: str | None = None,
    ) -> User:
        if full_name is not None:
            user.full_name = full_name.strip()[:200]
        if about is not None:
            user.about = about.strip()[:5000]
        if locale is not None:
            user.locale = locale[:8]
        await self._session.flush()
        return user

    async def complete_onboarding(self, user: User) -> User:
        user.onboarding_completed = True
        await self._session.flush()
        return user

    async def position_in_company(self, user_id: UUID, company_id: UUID) -> str | None:
        """Должность пользователя — часть бизнес-контекста для агентов."""
        result = await self._session.execute(
            select(CompanyMember.position).where(
                CompanyMember.user_id == user_id, CompanyMember.company_id == company_id
            )
        )
        return result.scalar_one_or_none()
