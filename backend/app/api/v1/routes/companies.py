"""Маршруты компаний, участников и потребления."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, status

from app.api.deps import (
    AuditDep,
    CompanyAccessDep,
    CompanyServiceDep,
    CurrentUser,
    QuotaDep,
    client_ip,
)
from app.core.errors import PermissionDenied
from app.db.models import CompanyRole
from app.schemas.auth import UserOut
from app.schemas.common import OkResponse
from app.schemas.files import PlanLimitsOut, UsageByAgentOut, UsageOut
from app.schemas.workspace import (
    CompanyCreateIn,
    CompanyOut,
    CompanyUpdateIn,
    CompanyWithRoleOut,
    MemberInviteIn,
    MemberOut,
    MemberRoleUpdateIn,
)
from app.services.audit_service import AuditAction

router = APIRouter(prefix="/companies", tags=["companies"])


@router.post("", response_model=CompanyOut, status_code=status.HTTP_201_CREATED)
async def create_company(
    payload: CompanyCreateIn,
    request: Request,
    user: CurrentUser,
    companies: CompanyServiceDep,
    audit: AuditDep,
) -> CompanyOut:
    """Создаёт компанию; создатель становится владельцем."""
    company = await companies.create(
        user,
        name=payload.name,
        industry=payload.industry,
        website=payload.website,
        size=payload.size,
        stage=payload.stage,
        description=payload.description,
        owner_position=payload.my_position,
    )
    await audit.record(
        AuditAction.company_created,
        actor_user_id=user.id,
        company_id=company.id,
        target_type="company",
        target_id=company.id,
        ip_address=client_ip(request),
    )
    return CompanyOut.model_validate(company)


@router.get("", response_model=list[CompanyWithRoleOut])
async def list_companies(
    user: CurrentUser, companies: CompanyServiceDep
) -> list[CompanyWithRoleOut]:
    """Компании текущего пользователя."""
    return [
        CompanyWithRoleOut(company=CompanyOut.model_validate(company), role=role)
        for company, role in await companies.list_for_user(user)
    ]


@router.get("/{company_id}", response_model=CompanyOut)
async def get_company(access: CompanyAccessDep) -> CompanyOut:
    return CompanyOut.model_validate(access.company)


@router.patch("/{company_id}", response_model=CompanyOut)
async def update_company(
    payload: CompanyUpdateIn,
    request: Request,
    access: CompanyAccessDep,
    companies: CompanyServiceDep,
    audit: AuditDep,
) -> CompanyOut:
    """Обновляет данные компании. Требуется роль admin или owner."""
    access.require(CompanyRole.admin)
    company = await companies.update(access.company, **payload.model_dump(exclude_none=True))
    await audit.record(
        AuditAction.company_updated,
        actor_user_id=access.user.id,
        company_id=company.id,
        target_type="company",
        target_id=company.id,
        ip_address=client_ip(request),
    )
    return CompanyOut.model_validate(company)


@router.get("/{company_id}/members", response_model=list[MemberOut])
async def list_members(
    company_id: UUID, access: CompanyAccessDep, companies: CompanyServiceDep
) -> list[MemberOut]:
    return [
        MemberOut(
            id=member.id,
            role=CompanyRole(member.role),
            position=member.position,
            user=UserOut.model_validate(user),
        )
        for member, user in await companies.members(company_id)
    ]


@router.post("/{company_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def invite_member(
    company_id: UUID,
    payload: MemberInviteIn,
    request: Request,
    access: CompanyAccessDep,
    companies: CompanyServiceDep,
    audit: AuditDep,
    quota: QuotaDep,
) -> MemberOut:
    """Приглашает участника в компанию."""
    access.require(CompanyRole.admin)
    if payload.role == CompanyRole.owner:
        access.require(CompanyRole.owner)

    snapshot = await quota.snapshot(company_id)
    current = len(await companies.members(company_id))
    if current >= snapshot.limits.max_members:
        raise PermissionDenied(
            "Достигнут лимит участников для вашего тарифа",
            details={"limit": snapshot.limits.max_members},
        )

    member, invited_user, _created = await companies.add_member(
        company_id, email=payload.email, role=payload.role, position=payload.position
    )
    await audit.record(
        AuditAction.member_invited,
        actor_user_id=access.user.id,
        company_id=company_id,
        target_type="user",
        target_id=invited_user.id,
        ip_address=client_ip(request),
        payload={"role": payload.role.value},
    )
    return MemberOut(
        id=member.id,
        role=CompanyRole(member.role),
        position=member.position,
        user=UserOut.model_validate(invited_user),
    )


@router.patch("/{company_id}/members/{member_id}", response_model=OkResponse)
async def change_member_role(
    company_id: UUID,
    member_id: UUID,
    payload: MemberRoleUpdateIn,
    request: Request,
    access: CompanyAccessDep,
    companies: CompanyServiceDep,
    audit: AuditDep,
) -> OkResponse:
    """Меняет роль участника."""
    access.require(CompanyRole.admin)
    await companies.change_role(company_id, member_id, payload.role, actor_role=access.role)
    await audit.record(
        AuditAction.member_role_changed,
        actor_user_id=access.user.id,
        company_id=company_id,
        target_type="member",
        target_id=member_id,
        ip_address=client_ip(request),
        payload={"role": payload.role.value},
    )
    return OkResponse(message="Роль обновлена")


@router.delete("/{company_id}/members/{member_id}", response_model=OkResponse)
async def remove_member(
    company_id: UUID,
    member_id: UUID,
    request: Request,
    access: CompanyAccessDep,
    companies: CompanyServiceDep,
    audit: AuditDep,
) -> OkResponse:
    """Удаляет участника из компании."""
    access.require(CompanyRole.admin)
    await companies.remove_member(company_id, member_id)
    await audit.record(
        AuditAction.member_removed,
        actor_user_id=access.user.id,
        company_id=company_id,
        target_type="member",
        target_id=member_id,
        ip_address=client_ip(request),
    )
    return OkResponse(message="Участник удалён")


@router.get("/{company_id}/usage", response_model=UsageOut)
async def get_usage(company_id: UUID, access: CompanyAccessDep, quota: QuotaDep) -> UsageOut:
    """Текущее потребление и лимиты тарифа."""
    snapshot = await quota.snapshot(company_id)
    limits = snapshot.limits
    return UsageOut(
        plan=snapshot.plan,
        limits=PlanLimitsOut(
            max_projects=limits.max_projects,
            max_members=limits.max_members,
            max_runs_per_month=limits.max_runs_per_month,
            max_cost_usd_per_month=limits.max_cost_usd_per_month,
            max_cost_usd_per_run=limits.max_cost_usd_per_run,
            max_storage_mb=limits.max_storage_mb,
            max_parallel_runs=limits.max_parallel_runs,
        ),
        runs_this_month=snapshot.runs_this_month,
        runs_left=snapshot.runs_left,
        cost_this_month_usd=round(snapshot.cost_this_month_usd, 4),
        budget_left_usd=round(snapshot.budget_left_usd, 4),
        projects=snapshot.projects,
        storage_mb=snapshot.storage_mb,
    )


@router.get("/{company_id}/usage/by-agent", response_model=list[UsageByAgentOut])
async def usage_by_agent(
    company_id: UUID, access: CompanyAccessDep, quota: QuotaDep
) -> list[UsageByAgentOut]:
    """Разбивка расходов по агентам за 30 дней."""
    return [UsageByAgentOut(**row) for row in await quota.usage_breakdown(company_id)]
