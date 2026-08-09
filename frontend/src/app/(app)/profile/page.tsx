"use client";

/**
 * Личный кабинет.
 *
 * Профиль здесь — не анкета ради анкеты: имя, роль и рассказ о себе входят
 * в бизнес-контекст, с которым работают Alex и его команда. Поэтому у каждого
 * поля написано, на что оно влияет.
 *
 * Должность хранится в членстве в компании, а не в пользователе: в разных
 * компаниях у человека разные роли, и одно поле на всех было бы неправдой.
 *
 * Здесь же личный баланс: остатки удалённых компаний принадлежат человеку,
 * а не какой-либо из его компаний, поэтому в разделе «Биллинг» им не место.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut, Save, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { PersonalBalanceCard } from "@/components/billing/personal-balance-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useSession } from "@/lib/store";
import type { CompanyRole, User } from "@/lib/types";
import { formatRelative } from "@/lib/utils";

const ROLE_LABELS: Record<CompanyRole, string> = {
  owner: "Владелец",
  admin: "Администратор",
  member: "Участник",
  viewer: "Наблюдатель",
};

export default function ProfilePage() {
  const router = useRouter();

  const companies = useSession((state) => state.companies);
  const reset = useSession((state) => state.reset);

  const profile = useQuery({ queryKey: ["profile"], queryFn: api.auth.me });
  const user = profile.data;

  const logout = async () => {
    await api.auth.logout().catch(() => undefined);
    reset();
    router.replace("/login");
  };

  if (!user) {
    return (
      <div className="mx-auto max-w-3xl space-y-4 px-4 py-6 sm:px-6 sm:py-8">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64" />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 py-6 sm:px-6 sm:py-8">
      <div>
        <h1 className="h3 text-foreground">Личный кабинет</h1>
        <p className="mt-2 text-14 text-muted-foreground">
          Всё, что здесь указано, входит в контекст, с которым работают агенты.
        </p>
      </div>

      {/* Ключ по id: форма пересобирается вместе со сменой пользователя,
          и начальные значения не приходится досинхронизировать эффектом. */}
      <ProfileForm key={user.id} user={user} />

      {/* Личный баланс принадлежит человеку, а не компании: он переживает
          любую из них и поэтому живёт здесь, а не в разделе «Биллинг». */}
      <PersonalBalanceCard />

      <Card>
        <CardHeader>
          <CardTitle>Компании</CardTitle>
        </CardHeader>
        <CardContent>
          {companies.length === 0 ? (
            <p className="text-14 text-muted-foreground">Вы пока не состоите ни в одной компании.</p>
          ) : (
            <ul className="divide-y divide-border">
              {companies.map((item) => (
                <li key={item.company.id} className="flex items-center justify-between py-3">
                  <div className="min-w-0">
                    <p className="truncate text-14 font-medium text-foreground">
                      {item.company.name}
                    </p>
                    <p className="text-12 text-muted-foreground">
                      создана {formatRelative(item.company.created_at)}
                    </p>
                  </div>
                  <Badge variant={item.role === "owner" ? "yellow-subtle" : "neutral"}>
                    {ROLE_LABELS[item.role]}
                  </Badge>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-12 text-muted-foreground">
            У каждой компании свой баланс, свои проекты и свой контекст. Переключиться
            между ними можно в шапке боковой панели.
          </p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Сессия</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-14 text-muted-foreground">
            Выход завершает текущую сессию на этом устройстве.
          </p>
          <Button variant="ghost" onClick={logout}>
            <LogOut className="h-4 w-4" />
            Выйти
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}

/**
 * Форма профиля.
 *
 * Начальные значения берутся из props при монтировании — родитель
 * перемонтирует её ключом, когда профиль меняется. Так форма не «прыгает»
 * под пользователем во время редактирования.
 */
function ProfileForm({ user }: { user: User }) {
  const queryClient = useQueryClient();
  const setUser = useSession((state) => state.setUser);

  const [form, setForm] = useState({
    full_name: user.full_name ?? "",
    about: user.about ?? "",
  });

  const save = useMutation({
    mutationFn: () =>
      api.auth.updateProfile({
        full_name: form.full_name.trim(),
        about: form.about.trim(),
      }),
    onSuccess: (updated) => {
      setUser(updated);
      toast.success("Профиль сохранён");
      void queryClient.invalidateQueries({ queryKey: ["profile"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Профиль</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div>
          <Label htmlFor="profile-email">Email</Label>
          <Input id="profile-email" value={user.email} disabled />
          <p className="mt-1.5 text-12 text-muted-foreground">
            Вход в систему идёт по одноразовому коду на этот адрес. Смена адреса —
            через поддержку: она означает смену аккаунта.
          </p>
        </div>

        <div>
          <Label htmlFor="profile-name">Как к вам обращаться</Label>
          <Input
            id="profile-name"
            placeholder="Алексей Иванов"
            value={form.full_name}
            onChange={(event) => setForm({ ...form, full_name: event.target.value })}
          />
        </div>

        <div>
          <Label htmlFor="profile-about">О вас и вашем опыте</Label>
          <Textarea
            id="profile-about"
            rows={5}
            placeholder="Чем занимались раньше, в чём сильны, что уже пробовали в этом бизнесе"
            value={form.about}
            onChange={(event) => setForm({ ...form, about: event.target.value })}
          />
          <p className="mt-1.5 text-12 text-muted-foreground">
            Alex учитывает ваш опыт и роль, когда предлагает решения.
          </p>
        </div>

        <div className="flex items-center gap-3 border-t border-border pt-4">
          <Button onClick={() => save.mutate()} disabled={save.isPending}>
            <Save className="h-4 w-4" />
            Сохранить
          </Button>
          {user.is_platform_admin ? (
            <Badge variant="yellow-subtle" size="sm">
              <ShieldCheck className="mr-1 h-3 w-3" />
              администратор платформы
            </Badge>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}
