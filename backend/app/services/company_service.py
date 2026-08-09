"""Компании, участники и онбординг пользователя."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.balance import BalanceService
from app.billing.transfers import TransferService
from app.core.config import Settings
from app.core.errors import Conflict, NotFound, PermissionDenied, ValidationError
from app.core.logging import get_logger
from app.core.text import slugify
from app.db.models import (
    BalanceEntryKind,
    Company,
    CompanyMember,
    CompanyRole,
    StoredFile,
    User,
)
from app.db.models.enums import ROLE_ORDER
from app.services.access import AccessService
from app.storage.s3 import S3Storage

log = get_logger(__name__)


class CompanyService:
    """Создание и удаление компаний, управление участниками."""

    def __init__(
        self,
        session: AsyncSession,
        access: AccessService,
        settings: Settings,
        storage: S3Storage,
    ) -> None:
        self._session = session
        self._access = access
        self._settings = settings
        self._storage = storage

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
        """Создаёт компанию и делает пользователя её владельцем.

        Количество компаний у пользователя не ограничено: у каждой свой
        баланс, свои проекты и свой контекст.
        """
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
        # Баланс заводится сразу, а не при первом списании: иначе параллельные
        # вызовы моделей в первом же ходе гонялись бы за право создать строку.
        # Вместе с ним начисляется приветственная сумма — без неё пользователь
        # не может пройти онбординг, потому что первый же ход упирается
        # в проверку баланса.
        await self._grant_welcome_balance(company)
        await self._session.flush()
        return company

    async def _grant_welcome_balance(self, company: Company) -> None:
        """Начисляет новой компании приветственный баланс из настроек."""
        balance = BalanceService(self._session)
        welcome = self._settings.welcome_balance_rub
        if welcome <= Decimal("0"):
            await balance.snapshot(company.id)
            return

        await balance.credit(
            company.id,
            welcome,
            kind=BalanceEntryKind.welcome,
            description="Приветственный баланс новой компании",
        )

    async def delete(self, company: Company, actor: User) -> Decimal:
        """Удаляет компанию и переносит её остаток владельцу.

        Удалять может только владелец: вместе с компанией исчезают проекты,
        переписка, файлы и базы знаний всех её участников. Деньги при этом
        не сгорают — остаток уходит на личный баланс владельца, откуда его
        можно перевести в другую компанию.
        """
        if company.owner_id != actor.id:
            raise PermissionDenied("Удалить компанию может только её владелец")

        transferred = await TransferService(self._session).company_to_owner(company)
        await self._purge_files(company.id)

        # Остальное удаляют каскады внешних ключей: проекты, участники,
        # запуски, сообщения, базы знаний и журнал баланса привязаны
        # к компании с ON DELETE CASCADE.
        await self._session.delete(company)
        await self._session.flush()
        log.info(
            "company_deleted",
            company_id=str(company.id),
            actor_id=str(actor.id),
            transferred_rub=str(transferred),
        )
        return transferred

    async def _purge_files(self, company_id: UUID) -> None:
        """Удаляет объекты компании из хранилища перед удалением записей.

        Записи в БД уберёт каскад, но S3 о нём не знает: без этого шага
        файлы удалённой компании остались бы в бакете навсегда. Ошибку
        хранилища не поднимаем — удаление компании важнее, а осиротевший
        объект виден в логах.
        """
        rows = await self._session.execute(
            select(StoredFile.object_key).where(StoredFile.company_id == company_id)
        )
        for object_key in rows.scalars():
            try:
                await self._storage.delete(object_key)
            except Exception as exc:  # noqa: BLE001 - хранилище не должно блокировать удаление
                log.warning("company_file_purge_failed", key=object_key, error=str(exc))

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

        Нельзя назначить роль выше собственной, тронуть участника старше себя
        и снять последнего владельца.
        """
        member = await self._get_member(company_id, member_id, actor_role=actor_role)

        if ROLE_ORDER[role] > ROLE_ORDER[actor_role]:
            raise PermissionDenied("Нельзя назначить роль выше собственной")

        if member.role == CompanyRole.owner and role != CompanyRole.owner:
            await self._assert_not_last_owner(company_id)

        member.role = role
        await self._session.flush()
        return member

    async def remove_member(
        self, company_id: UUID, member_id: UUID, *, actor_role: CompanyRole
    ) -> CompanyMember:
        """Удаляет участника из компании и возвращает удалённую запись."""
        member = await self._get_member(company_id, member_id, actor_role=actor_role)
        if member.role == CompanyRole.owner:
            await self._assert_not_last_owner(company_id)

        await self._session.delete(member)
        await self._session.flush()
        return member

    async def _get_member(
        self, company_id: UUID, member_id: UUID, *, actor_role: CompanyRole
    ) -> CompanyMember:
        """Участник компании, которого текущей роли позволено менять.

        Администратор управляет участниками, но не владельцами: иначе роль
        admin давала бы возможность выдавить владельца из его же компании.
        """
        member = await self._session.get(CompanyMember, member_id)
        if member is None or member.company_id != company_id:
            raise NotFound("Участник не найден")

        if ROLE_ORDER[CompanyRole(member.role)] > ROLE_ORDER[actor_role]:
            raise PermissionDenied("Нельзя менять участника с ролью выше собственной")
        return member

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
        base = slugify(name) or "company"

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
