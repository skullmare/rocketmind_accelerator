"use client";

/**
 * Страница компании: профиль, участники и расходы по агентам.
 *
 * Количество участников не ограничено: тарифов в системе нет, а стоимость
 * работы ограничивает баланс компании, а не число людей в ней.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, UserPlus, Wallet } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Select, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useCurrentCompany } from "@/lib/store";
import type { Company, CompanyRole } from "@/lib/types";
import { formatRub, formatTokens } from "@/lib/utils";

const ROLE_LABELS: Record<CompanyRole, string> = {
  owner: "Владелец",
  admin: "Администратор",
  member: "Участник",
  viewer: "Наблюдатель",
};

export default function CompanyPage() {
  const queryClient = useQueryClient();
  const current = useCurrentCompany();
  const companyId = current?.company.id;
  const canManage = current?.role === "owner" || current?.role === "admin";

  const [invite, setInvite] = useState({ email: "", role: "member" as CompanyRole });

  const members = useQuery({
    queryKey: ["members", companyId],
    queryFn: () => api.companies.members(companyId!),
    enabled: Boolean(companyId),
  });

  const usageByAgent = useQuery({
    queryKey: ["billing-breakdown", companyId, "agent"],
    queryFn: () => api.billing.breakdown(companyId!, "agent"),
    enabled: Boolean(companyId),
  });

  const balance = useQuery({
    queryKey: ["balance", companyId],
    queryFn: () => api.billing.balance(companyId!),
    enabled: Boolean(companyId),
  });

  const inviteMember = useMutation({
    mutationFn: () => api.companies.invite(companyId!, invite),
    onSuccess: () => {
      toast.success("Приглашение отправлено");
      setInvite({ email: "", role: "member" });
      void queryClient.invalidateQueries({ queryKey: ["members"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <div className="mx-auto max-w-4xl space-y-6 px-6 py-8">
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
                <li key={member.id} className="flex items-center justify-between py-3">
                  <div className="min-w-0">
                    <p className="truncate text-14 font-medium text-foreground">
                      {member.user.full_name ?? member.user.email}
                    </p>
                    <p className="truncate text-12 text-muted-foreground">
                      {member.position ?? member.user.email}
                    </p>
                  </div>
                  <Badge variant={member.role === "owner" ? "yellow-subtle" : "neutral"}>
                    {ROLE_LABELS[member.role]}
                  </Badge>
                </li>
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
                onChange={(event) =>
                  setInvite({ ...invite, role: event.target.value as CompanyRole })
                }
                className="w-auto"
              >
                <option value="member">Участник</option>
                <option value="admin">Администратор</option>
                <option value="viewer">Наблюдатель</option>
              </Select>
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

      <Card>
        <CardHeader>
          <CardTitle>Расходы по агентам за 30 дней</CardTitle>
        </CardHeader>
        <CardContent>
          {usageByAgent.isLoading ? (
            <Skeleton className="h-20" />
          ) : usageByAgent.data && usageByAgent.data.length > 0 ? (
            <ul className="space-y-2">
              {usageByAgent.data.map((row) => (
                <li key={row.key} className="flex items-center justify-between gap-3 text-14">
                  <span className="min-w-0 truncate text-foreground">{row.key}</span>
                  <span className="shrink-0 text-muted-foreground">
                    {row.calls} вызовов ·{" "}
                    {formatTokens(row.input_tokens + row.output_tokens)} токенов ·{" "}
                    {formatRub(row.cost_rub)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-14 text-muted-foreground">Расходов пока нет.</p>
          )}
        </CardContent>
      </Card>
    </div>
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
