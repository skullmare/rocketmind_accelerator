"use client";

/**
 * Пользователи платформы: роли и доступ.
 *
 * Роль здесь — единственный способ открыть человеку админ-панель: выданные
 * роли складываются, и пользователь видит ровно те разделы, которые покрыты
 * их правами. Баланс показан справочно — пополняют его в разделе «Балансы».
 */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Loader2, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { AdminUser } from "@/lib/types";
import { cn, formatRelative, formatRub } from "@/lib/utils";

const PAGE_SIZE = 25;

export default function AdminUsersPage() {
  const queryClient = useQueryClient();
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [selectedRoles, setSelectedRoles] = useState<string[]>([]);

  const users = useQuery({
    queryKey: ["admin-users", query, page],
    queryFn: () =>
      api.admin.users({ query: query || undefined, limit: PAGE_SIZE, offset: page * PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });

  const roles = useQuery({ queryKey: ["admin-roles"], queryFn: api.admin.roles });

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["admin-users"] });

  const saveRoles = useMutation({
    mutationFn: ({ userId, roleIds }: { userId: string; roleIds: string[] }) =>
      api.admin.setUserRoles(userId, roleIds),
    onSuccess: (user) => {
      toast.success(`Роли пользователя ${user.email} обновлены`);
      setEditing(null);
      refresh();
      void queryClient.invalidateQueries({ queryKey: ["admin-roles"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const toggleActive = useMutation({
    mutationFn: ({ userId, isActive }: { userId: string; isActive: boolean }) =>
      api.admin.setUserActive(userId, isActive),
    onSuccess: (user) => {
      toast.success(user.is_active ? "Учётная запись включена" : "Учётная запись отключена");
      refresh();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const openRoles = (user: AdminUser) => {
    setEditing(user);
    setSelectedRoles(user.roles.map((role) => role.id));
  };

  const toggleRole = (roleId: string) =>
    setSelectedRoles((value) =>
      value.includes(roleId) ? value.filter((item) => item !== roleId) : [...value, roleId],
    );

  const total = users.data?.total ?? 0;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle>Пользователи</CardTitle>
          <Input
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(0);
            }}
            placeholder="Поиск по email или имени"
            className="sm:max-w-xs"
          />
        </CardHeader>

        <CardContent>
          {users.isLoading ? (
            <Skeleton className="h-40" />
          ) : (users.data?.items.length ?? 0) === 0 ? (
            <p className="py-10 text-center text-14 text-muted-foreground">
              {query ? "По этому запросу никого нет." : "Пользователей пока нет."}
            </p>
          ) : (
            <ul className="divide-y divide-border">
              {users.data?.items.map((user) => (
                <li
                  key={user.id}
                  className="flex flex-col gap-2 py-3 sm:flex-row sm:items-start sm:justify-between"
                >
                  <div className="min-w-0 sm:pr-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{user.full_name ?? user.email}</span>
                      {user.is_active ? null : (
                        <Badge variant="red-subtle" size="sm">
                          отключён
                        </Badge>
                      )}
                      {user.roles.map((role) => (
                        <Badge
                          key={role.id}
                          variant={role.is_system ? "yellow-subtle" : "neutral"}
                          size="sm"
                        >
                          {role.is_system ? <ShieldCheck className="h-3 w-3" /> : null}
                          {role.name}
                        </Badge>
                      ))}
                    </div>
                    <p className="mt-0.5 text-14 text-muted-foreground">{user.email}</p>
                    <p className="mt-1 font-caption text-12 text-muted-foreground">
                      баланс {formatRub(user.balance_rub)} ·{" "}
                      {user.last_login_at
                        ? `вход ${formatRelative(user.last_login_at)}`
                        : "ещё не входил"}
                    </p>
                  </div>

                  <div className="flex shrink-0 items-center gap-2 self-start">
                    <Button size="sm" variant="outline" onClick={() => openRoles(user)}>
                      Роли
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={toggleActive.isPending}
                      onClick={() =>
                        toggleActive.mutate({ userId: user.id, isActive: !user.is_active })
                      }
                    >
                      {user.is_active ? "Отключить" : "Включить"}
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}

          {total > PAGE_SIZE ? (
            <div className="mt-4 flex items-center justify-between border-t border-border pt-4">
              <span className="text-12 text-muted-foreground">
                {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)} из {total}
              </span>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page === 0 || users.isFetching}
                  onClick={() => setPage((value) => Math.max(value - 1, 0))}
                >
                  Назад
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!users.data?.has_more || users.isFetching}
                  onClick={() => setPage((value) => value + 1)}
                >
                  Вперёд
                </Button>
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>

      <Dialog open={editing !== null} onOpenChange={(open) => !open && setEditing(null)}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Роли пользователя</DialogTitle>
            <DialogDescription>
              {editing?.email}. Права выданных ролей складываются: пользователь увидит все
              разделы, которые они покрывают.
            </DialogDescription>
          </DialogHeader>

          {roles.isLoading ? (
            <Skeleton className="h-32" />
          ) : (
            <ul className="space-y-1">
              {(roles.data ?? []).map((role) => {
                const checked = selectedRoles.includes(role.id);
                return (
                  <li key={role.id}>
                    <button
                      type="button"
                      aria-pressed={checked}
                      onClick={() => toggleRole(role.id)}
                      className={cn(
                        "flex w-full items-start gap-3 rounded-sm border px-3 py-2 text-left transition-colors duration-fast ease-standard",
                        checked
                          ? "border-ring bg-yellow-900"
                          : "border-border hover:border-rm-gray-4 hover:bg-rm-gray-1",
                      )}
                    >
                      <span
                        className={cn(
                          "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-sm border",
                          checked ? "border-ring bg-primary text-primary-foreground" : "border-border",
                        )}
                      >
                        {checked ? <Check className="h-3 w-3" /> : null}
                      </span>
                      <span className="min-w-0">
                        <span className="block text-14 text-foreground">{role.name}</span>
                        <span className="block text-12 text-muted-foreground">
                          {role.is_system
                            ? "Полный доступ ко всем разделам администрирования"
                            : (role.description ?? `${role.permissions.length} прав`)}
                        </span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}

          <DialogFooter>
            <Button variant="ghost" onClick={() => setEditing(null)} disabled={saveRoles.isPending}>
              Отмена
            </Button>
            <Button
              disabled={saveRoles.isPending}
              onClick={() =>
                editing && saveRoles.mutate({ userId: editing.id, roleIds: selectedRoles })
              }
            >
              {saveRoles.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              Сохранить
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
