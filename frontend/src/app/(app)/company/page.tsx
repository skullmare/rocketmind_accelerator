"use client";

/**
 * Страница компании: профиль, участники и удаление компании.
 *
 * Количество участников не ограничено: тарифов в системе нет, а стоимость
 * работы ограничивает баланс компании, а не число людей в ней.
 *
 * Расходы живут в разделе «Биллинг» целиком: разносить деньги по двум
 * разделам значит заставлять пользователя искать, где именно смотреть счёт.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Trash2, UserPlus, Wallet } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useCurrentCompany, useSession } from "@/lib/store";
import type { Company, CompanyRole, Member } from "@/lib/types";
import { formatRub } from "@/lib/utils";

const ROLE_LABELS: Record<CompanyRole, string> = {
  owner: "Владелец",
  admin: "Администратор",
  member: "Участник",
  viewer: "Наблюдатель",
};

/** Роли, которые можно назначить участнику. Владельца назначает только владелец. */
const ASSIGNABLE_ROLES: CompanyRole[] = ["viewer", "member", "admin", "owner"];

/** Роли, которые можно выдать приглашённому: владелец приглашением не назначается. */
const INVITE_ROLE_OPTIONS = (["member", "admin", "viewer"] as const).map((role) => ({
  value: role,
  label: ROLE_LABELS[role],
}));

export default function CompanyPage() {
  const queryClient = useQueryClient();
  const current = useCurrentCompany();
  const userId = useSession((state) => state.user?.id);
  const companyId = current?.company.id;
  const canManage = current?.role === "owner" || current?.role === "admin";

  const [invite, setInvite] = useState({ email: "", role: "member" as CompanyRole });

  const members = useQuery({
    queryKey: ["members", companyId],
    queryFn: () => api.companies.members(companyId!),
    enabled: Boolean(companyId),
  });

  const balance = useQuery({
    queryKey: ["balance", companyId],
    queryFn: () => api.billing.balance(companyId!),
    enabled: Boolean(companyId),
  });

  const refreshMembers = () =>
    void queryClient.invalidateQueries({ queryKey: ["members", companyId] });

  const inviteMember = useMutation({
    mutationFn: () => api.companies.invite(companyId!, invite),
    onSuccess: () => {
      toast.success("Приглашение отправлено");
      setInvite({ email: "", role: "member" });
      refreshMembers();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const changeRole = useMutation({
    mutationFn: ({ memberId, role }: { memberId: string; role: CompanyRole }) =>
      api.companies.changeRole(companyId!, memberId, role),
    onSuccess: () => {
      toast.success("Роль участника обновлена");
      refreshMembers();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const removeMember = useMutation({
    mutationFn: (memberId: string) => api.companies.removeMember(companyId!, memberId),
    onSuccess: () => {
      toast.success("Участник удалён из компании");
      refreshMembers();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <div className="mx-auto max-w-4xl space-y-6 px-4 py-6 sm:px-6 sm:py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="h3 text-foreground">Компания</h1>
        <Link href="/billing">
          <Button variant="outline" size="sm">
            <Wallet className="h-3.5 w-3.5" />
            Баланс: {formatRub(balance.data?.amount_rub ?? 0)}
          </Button>
        </Link>
      </div>

      {/* Ключ по id компании: переключение в боковой панели пересобирает
          форму, и пользователь не редактирует данные предыдущей компании. */}
      {current ? (
        <CompanyProfileForm
          key={current.company.id}
          company={current.company}
          canManage={canManage}
        />
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Участники</CardTitle>
        </CardHeader>
        <CardContent>
          {members.isLoading ? (
            <Skeleton className="h-20" />
          ) : (
            <ul className="divide-y divide-border">
              {members.data?.map((member) => (
                <MemberRow
                  key={member.id}
                  member={member}
                  actorRole={current?.role ?? "viewer"}
                  isSelf={member.user.id === userId}
                  pending={changeRole.isPending || removeMember.isPending}
                  onChangeRole={(role) => changeRole.mutate({ memberId: member.id, role })}
                  onRemove={() => removeMember.mutate(member.id)}
                />
              ))}
            </ul>
          )}

          {canManage ? (
            <div className="mt-4 flex flex-wrap items-end gap-2 border-t border-border pt-4">
              <div className="min-w-[220px] flex-1">
                <Label htmlFor="invite-email">Пригласить по email</Label>
                <Input
                  id="invite-email"
                  type="email"
                  placeholder="colleague@company.com"
                  value={invite.email}
                  onChange={(event) => setInvite({ ...invite, email: event.target.value })}
                />
              </div>
              <Select
                aria-label="Роль приглашаемого участника"
                value={invite.role}
                onValueChange={(role) => setInvite({ ...invite, role: role as CompanyRole })}
                options={INVITE_ROLE_OPTIONS}
                className="w-40"
              />
              <Button
                onClick={() => inviteMember.mutate()}
                disabled={!invite.email || inviteMember.isPending}
              >
                <UserPlus className="h-4 w-4" />
                Пригласить
              </Button>
            </div>
          ) : null}
        </CardContent>
      </Card>

      {current?.is_owner ? (
        <DeleteCompanyCard
          company={current.company}
          balanceRub={balance.data?.amount_rub ?? 0}
        />
      ) : null}
    </div>
  );
}

/**
 * Строка участника с управлением ролью и удалением.
 *
 * Интерфейс повторяет правила сервера, а не подменяет их: нельзя тронуть
 * участника старше себя и нельзя выдать роль выше собственной. Себя из
 * компании тоже не удаляем — это отдельное действие «выйти», и путать его
 * с управлением командой не стоит.
 */
function MemberRow({
  member,
  actorRole,
  isSelf,
  pending,
  onChangeRole,
  onRemove,
}: {
  member: Member;
  actorRole: CompanyRole;
  isSelf: boolean;
  pending: boolean;
  onChangeRole: (role: CompanyRole) => void;
  onRemove: () => void;
}) {
  const rank: Record<CompanyRole, number> = { viewer: 0, member: 1, admin: 2, owner: 3 };
  const canManage = rank[actorRole] >= rank.admin && rank[member.role] <= rank[actorRole];
  const editable = canManage && !isSelf;
  const name = member.user.full_name ?? member.user.email;

  const [confirmOpen, setConfirmOpen] = useState(false);

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-3">
      <div className="min-w-0 flex-1">
        <p className="truncate text-14 font-medium text-foreground">{name}</p>
        <p className="truncate text-12 text-muted-foreground">
          {member.position ?? member.user.email}
        </p>
      </div>

      {editable ? (
        <div className="flex shrink-0 items-center gap-2">
          <Select
            aria-label={`Роль участника ${member.user.email}`}
            className="w-44"
            value={member.role}
            disabled={pending}
            onValueChange={(role) => onChangeRole(role as CompanyRole)}
            options={ASSIGNABLE_ROLES.filter((role) => rank[role] <= rank[actorRole]).map(
              (role) => ({ value: role, label: ROLE_LABELS[role] }),
            )}
          />
          <Button
            variant="ghost"
            size="icon-sm"
            disabled={pending}
            onClick={() => setConfirmOpen(true)}
            aria-label={`Удалить ${member.user.email} из компании`}
          >
            <Trash2 className="h-3.5 w-3.5" />
          </Button>

          <ConfirmDialog
            open={confirmOpen}
            onOpenChange={setConfirmOpen}
            title="Удалить участника?"
            description={`${name} потеряет доступ к проектам и переписке компании. Вернуть доступ можно повторным приглашением.`}
            confirmLabel="Удалить"
            destructive
            pending={pending}
            onConfirm={() => {
              setConfirmOpen(false);
              onRemove();
            }}
          />
        </div>
      ) : (
        <Badge variant={member.role === "owner" ? "yellow-subtle" : "neutral"}>
          {ROLE_LABELS[member.role]}
        </Badge>
      )}
    </li>
  );
}

/**
 * Удаление компании — действие владельца и только его.
 *
 * Подтверждение вводом названия здесь не формальность: вместе с компанией
 * исчезают проекты и переписка всех её участников. Деньги при этом не
 * сгорают, и об этом сказано до нажатия, а не после.
 */
function DeleteCompanyCard({ company, balanceRub }: { company: Company; balanceRub: number }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const setCompanies = useSession((state) => state.setCompanies);
  const [confirmation, setConfirmation] = useState("");

  const remove = useMutation({
    mutationFn: () => api.companies.remove(company.id),
    onSuccess: async (result) => {
      toast.success(result.message);
      // Список компаний перечитывается с сервера: он же выберет следующую
      // текущую компанию вместо удалённой.
      setCompanies(await api.companies.list());
      void queryClient.invalidateQueries();
      router.push("/dashboard");
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <Card className="border-destructive/40">
      <CardHeader>
        <CardTitle>Удаление компании</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-14 text-muted-foreground">
          Вместе с компанией «{company.name}» будут удалены её проекты, переписка
          с агентами и загруженные файлы — у всех участников. Действие необратимо.
          {balanceRub > 0 ? (
            <>
              {" "}
              Остаток баланса {formatRub(balanceRub)} перейдёт на ваш личный баланс —
              оттуда его можно перевести в другую компанию.
            </>
          ) : null}
        </p>

        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-[220px] flex-1">
            <Label htmlFor="delete-confirmation">
              Введите название компании, чтобы подтвердить
            </Label>
            <Input
              id="delete-confirmation"
              placeholder={company.name}
              value={confirmation}
              onChange={(event) => setConfirmation(event.target.value)}
            />
          </div>
          <Button
            variant="destructive"
            disabled={confirmation.trim() !== company.name || remove.isPending}
            onClick={() => remove.mutate()}
          >
            {remove.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Trash2 className="h-4 w-4" />
            )}
            Удалить компанию
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

/** Профиль компании — контекст, с которым работают агенты. */
function CompanyProfileForm({
  company,
  canManage,
}: {
  company: Company;
  canManage: boolean;
}) {
  const [profile, setProfile] = useState({
    name: company.name,
    industry: company.industry ?? "",
    description: company.description ?? "",
  });

  const save = useMutation({
    mutationFn: () => api.companies.update(company.id, profile),
    onSuccess: () => toast.success("Данные компании обновлены"),
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Профиль компании</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div>
          <Label htmlFor="name">Название</Label>
          <Input
            id="name"
            value={profile.name}
            disabled={!canManage}
            onChange={(event) => setProfile({ ...profile, name: event.target.value })}
          />
        </div>
        <div>
          <Label htmlFor="industry">Отрасль</Label>
          <Input
            id="industry"
            value={profile.industry}
            disabled={!canManage}
            onChange={(event) => setProfile({ ...profile, industry: event.target.value })}
          />
        </div>
        <div>
          <Label htmlFor="description">Чем занимается компания</Label>
          <Textarea
            id="description"
            rows={3}
            value={profile.description}
            disabled={!canManage}
            onChange={(event) => setProfile({ ...profile, description: event.target.value })}
          />
          <p className="mt-1.5 text-12 text-muted-foreground">
            Этот текст входит в контекст, с которым работают агенты. У каждой компании
            он свой.
          </p>
        </div>
        {canManage ? (
          <Button onClick={() => save.mutate()} disabled={save.isPending}>
            {save.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
            Сохранить
          </Button>
        ) : null}
      </CardContent>
    </Card>
  );
}
