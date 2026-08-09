"use client";

/**
 * Роли администрирования.
 *
 * Роль — именованный набор прав: администратор собирает её из списка,
 * который присылает сервер, и выдаёт пользователям в разделе «Пользователи».
 * Системная роль показана наравне с остальными, но только для чтения: она
 * единственная гарантированно содержит полный набор прав, и без неё систему
 * можно было бы оставить без администратора.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Loader2, Lock, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { AdminRole, Permission, PermissionInfo } from "@/lib/types";
import { cn } from "@/lib/utils";

interface RoleDraft {
  id: string | null;
  name: string;
  description: string;
  permissions: Permission[];
}

const EMPTY_DRAFT: RoleDraft = { id: null, name: "", description: "", permissions: [] };

export default function AdminRolesPage() {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<RoleDraft | null>(null);
  const [roleToDelete, setRoleToDelete] = useState<AdminRole | null>(null);

  const roles = useQuery({ queryKey: ["admin-roles"], queryFn: api.admin.roles });
  const permissions = useQuery({
    queryKey: ["admin-permissions"],
    // Список прав меняется только вместе с релизом — перезапрашивать его
    // на каждом открытии страницы незачем.
    staleTime: Infinity,
    queryFn: api.admin.permissions,
  });

  const closeForm = () => setDraft(null);

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["admin-roles"] });
    // Роли видны в списке пользователей — он тоже устарел.
    void queryClient.invalidateQueries({ queryKey: ["admin-users"] });
  };

  const save = useMutation({
    mutationFn: (value: RoleDraft) =>
      value.id
        ? api.admin.updateRole(value.id, {
            name: value.name.trim(),
            description: value.description.trim(),
            permissions: value.permissions,
          })
        : api.admin.createRole({
            name: value.name.trim(),
            description: value.description.trim() || undefined,
            permissions: value.permissions,
          }),
    onSuccess: (role) => {
      toast.success(`Роль «${role.name}» сохранена`);
      closeForm();
      refresh();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const remove = useMutation({
    mutationFn: (roleId: string) => api.admin.deleteRole(roleId),
    onSuccess: () => {
      toast.success("Роль удалена");
      refresh();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const catalog = permissions.data ?? [];

  const togglePermission = (key: Permission) =>
    setDraft((value) =>
      value === null
        ? value
        : {
            ...value,
            permissions: value.permissions.includes(key)
              ? value.permissions.filter((item) => item !== key)
              : [...value.permissions, key],
          },
    );

  return (
    <div className="max-w-3xl space-y-4">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <CardTitle>Роли</CardTitle>
          <Button size="sm" onClick={() => setDraft({ ...EMPTY_DRAFT })}>
            <Plus className="h-3.5 w-3.5" />
            Новая роль
          </Button>
        </CardHeader>
        <CardContent>
          {roles.isLoading ? (
            <Skeleton className="h-32" />
          ) : (
            <ul className="divide-y divide-border">
              {(roles.data ?? []).map((role) => (
                <li
                  key={role.id}
                  className="flex flex-col gap-2 py-3 sm:flex-row sm:items-start sm:justify-between"
                >
                  <div className="min-w-0 sm:pr-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{role.name}</span>
                      {role.is_system ? (
                        <Badge variant="yellow-subtle" size="sm">
                          <Lock className="h-3 w-3" />
                          системная
                        </Badge>
                      ) : null}
                      <Badge variant="neutral" size="sm">
                        {role.permissions.length} прав
                      </Badge>
                      <Badge variant="neutral" size="sm">
                        {role.user_count} польз.
                      </Badge>
                    </div>
                    {role.description ? (
                      <p className="mt-0.5 text-14 text-muted-foreground">{role.description}</p>
                    ) : null}
                    <p className="mt-1 font-caption text-12 text-muted-foreground">
                      {permissionSummary(role, catalog)}
                    </p>
                  </div>

                  {role.is_system ? (
                    <span className="shrink-0 self-start text-12 text-muted-foreground">
                      только чтение
                    </span>
                  ) : (
                    <div className="flex shrink-0 items-center gap-2 self-start">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() =>
                          setDraft({
                            id: role.id,
                            name: role.name,
                            description: role.description ?? "",
                            permissions: [...role.permissions],
                          })
                        }
                      >
                        <Pencil className="h-3.5 w-3.5" />
                        Изменить
                      </Button>
                      <Button
                        size="icon-sm"
                        variant="ghost"
                        aria-label={`Удалить роль ${role.name}`}
                        title="Удалить роль"
                        onClick={() => setRoleToDelete(role)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Dialog open={draft !== null} onOpenChange={(open) => !open && closeForm()}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle>{draft?.id ? "Изменить роль" : "Новая роль"}</DialogTitle>
            <DialogDescription>
              Пользователь с этой ролью увидит в админ-панели только отмеченные разделы.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4">
            <div>
              <Label htmlFor="role-name">Название</Label>
              <Input
                id="role-name"
                value={draft?.name ?? ""}
                placeholder="Контент-менеджер"
                onChange={(event) =>
                  setDraft((value) =>
                    value === null ? value : { ...value, name: event.target.value },
                  )
                }
              />
            </div>

            <div>
              <Label htmlFor="role-description">Описание</Label>
              <Textarea
                id="role-description"
                rows={2}
                value={draft?.description ?? ""}
                placeholder="Зачем нужна роль и кому её выдают"
                onChange={(event) =>
                  setDraft((value) =>
                    value === null ? value : { ...value, description: event.target.value },
                  )
                }
              />
            </div>

            <div>
              <Label>Права</Label>
              {permissions.isLoading ? (
                <Skeleton className="h-40" />
              ) : (
                <ul className="space-y-1">
                  {catalog.map((permission) => {
                    const checked = draft?.permissions.includes(permission.key) ?? false;
                    return (
                      <li key={permission.key}>
                        <button
                          type="button"
                          onClick={() => togglePermission(permission.key)}
                          className={cn(
                            "flex w-full items-start gap-3 rounded-sm border px-3 py-2 text-left transition-colors duration-fast ease-standard",
                            checked
                              ? "border-ring bg-yellow-900"
                              : "border-border hover:border-rm-gray-4 hover:bg-rm-gray-1",
                          )}
                          aria-pressed={checked}
                        >
                          <span
                            className={cn(
                              "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-sm border",
                              checked
                                ? "border-ring bg-primary text-primary-foreground"
                                : "border-border",
                            )}
                          >
                            {checked ? <Check className="h-3 w-3" /> : null}
                          </span>
                          <span className="min-w-0">
                            <span className="block text-14 text-foreground">
                              {permission.label}
                            </span>
                            <span className="block text-12 text-muted-foreground">
                              {permission.description}
                            </span>
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>

          <DialogFooter>
            <Button variant="ghost" onClick={closeForm} disabled={save.isPending}>
              Отмена
            </Button>
            <Button
              disabled={!draft?.name.trim() || save.isPending}
              onClick={() => draft && save.mutate(draft)}
            >
              {save.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              Сохранить
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={roleToDelete !== null}
        onOpenChange={(open) => !open && setRoleToDelete(null)}
        title={`Удалить роль «${roleToDelete?.name ?? ""}»?`}
        description={`Роль потеряют ${roleToDelete?.user_count ?? 0} пользователей: выданные ею разделы админ-панели закроются. Сами учётные записи останутся.`}
        confirmLabel="Удалить роль"
        destructive
        pending={remove.isPending}
        onConfirm={() => {
          if (roleToDelete) remove.mutate(roleToDelete.id);
          setRoleToDelete(null);
        }}
      />
    </div>
  );
}

/** Перечисление прав роли человеческими подписями. */
function permissionSummary(role: AdminRole, catalog: PermissionInfo[]): string {
  if (role.permissions.length === 0) return "Прав пока нет";

  const labels = new Map(catalog.map((item) => [item.key, item.label]));
  return role.permissions.map((key) => labels.get(key) ?? key).join(" · ");
}
