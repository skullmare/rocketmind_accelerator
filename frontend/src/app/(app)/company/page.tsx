"use client";

/** Страница компании: профиль, участники и расходы по агентам. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, UserPlus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useCurrentCompany } from "@/lib/store";
import type { CompanyRole } from "@/lib/types";
import { formatCost } from "@/lib/utils";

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

  const [profile, setProfile] = useState({
    name: current?.company.name ?? "",
    industry: current?.company.industry ?? "",
    description: current?.company.description ?? "",
  });
  const [invite, setInvite] = useState({ email: "", role: "member" as CompanyRole });

  const members = useQuery({
    queryKey: ["members", companyId],
    queryFn: () => api.companies.members(companyId!),
    enabled: Boolean(companyId),
  });

  const usageByAgent = useQuery({
    queryKey: ["usage-by-agent", companyId],
    queryFn: () => api.companies.usageByAgent(companyId!),
    enabled: Boolean(companyId),
  });

  const saveProfile = useMutation({
    mutationFn: () => api.companies.update(companyId!, profile),
    onSuccess: () => toast.success("Данные компании обновлены"),
    onError: (error: Error) => toast.error(error.message),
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
      <h1 className="text-2xl font-semibold text-ink-900 dark:text-white">Компания</h1>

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
            <p className="mt-1.5 text-xs text-ink-400">
              Этот текст входит в контекст, с которым работают агенты.
            </p>
          </div>
          {canManage ? (
            <Button onClick={() => saveProfile.mutate()} disabled={saveProfile.isPending}>
              {saveProfile.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              Сохранить
            </Button>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Участники</CardTitle>
        </CardHeader>
        <CardContent>
          {members.isLoading ? (
            <Skeleton className="h-20" />
          ) : (
            <ul className="divide-y divide-ink-100 dark:divide-ink-800">
              {members.data?.map((member) => (
                <li key={member.id} className="flex items-center justify-between py-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-ink-900 dark:text-white">
                      {member.user.full_name ?? member.user.email}
                    </p>
                    <p className="truncate text-xs text-ink-500">
                      {member.position ?? member.user.email}
                    </p>
                  </div>
                  <Badge variant={member.role === "owner" ? "brand" : "neutral"}>
                    {ROLE_LABELS[member.role]}
                  </Badge>
                </li>
              ))}
            </ul>
          )}

          {canManage ? (
            <div className="mt-4 flex flex-wrap items-end gap-2 border-t border-ink-100 pt-4 dark:border-ink-800">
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
              <select
                value={invite.role}
                onChange={(event) =>
                  setInvite({ ...invite, role: event.target.value as CompanyRole })
                }
                className="h-10 rounded-lg border border-ink-200 bg-white px-3 text-sm dark:border-ink-700 dark:bg-ink-900"
              >
                <option value="member">Участник</option>
                <option value="admin">Администратор</option>
                <option value="viewer">Наблюдатель</option>
              </select>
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
                <li key={row.agent_key} className="flex items-center justify-between text-sm">
                  <span className="text-ink-700 dark:text-ink-200">{row.agent_key}</span>
                  <span className="text-ink-500">
                    {row.calls} вызовов · {formatCost(row.cost_usd)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-ink-500">Расходов пока нет.</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
