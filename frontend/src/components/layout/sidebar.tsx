"use client";

/**
 * Боковая навигация.
 *
 * Информационная архитектура сознательно плоская: проекты (основная работа),
 * команда агентов, компания, использование. Админ-панель — отдельный раздел,
 * видимый только администратору платформы.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Building2,
  ChevronDown,
  LayoutGrid,
  LogOut,
  MessageSquarePlus,
  Settings2,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { useCurrentCompany, useSession } from "@/lib/store";
import { cn, formatRelative } from "@/lib/utils";

const NAV_ITEMS = [
  { href: "/dashboard", label: "Проекты", icon: LayoutGrid },
  { href: "/agents", label: "Команда агентов", icon: Sparkles },
  { href: "/company", label: "Компания", icon: Building2 },
] as const;

export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();

  const user = useSession((state) => state.user);
  const companies = useSession((state) => state.companies);
  const setCurrentCompany = useSession((state) => state.setCurrentCompany);
  const reset = useSession((state) => state.reset);
  const current = useCurrentCompany();

  const [switcherOpen, setSwitcherOpen] = useState(false);

  const projects = useQuery({
    queryKey: ["projects", current?.company.id],
    queryFn: () => api.projects.list(current!.company.id),
    enabled: Boolean(current),
  });

  const createProject = useMutation({
    mutationFn: () =>
      api.projects.create(current!.company.id, { name: "Новый проект" }),
    onSuccess: (project) => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      onNavigate?.();
      router.push(`/projects/${project.id}`);
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const logout = async () => {
    await api.auth.logout().catch(() => undefined);
    reset();
    router.replace("/login");
  };

  return (
    <div className="flex h-full w-64 shrink-0 flex-col border-r border-ink-800 bg-ink-950 text-ink-200">
      {/* Логотип и переключатель компаний */}
      <div className="border-b border-ink-800 p-3">
        <Link href="/dashboard" className="mb-3 flex items-center gap-2.5 px-1">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand text-sm font-bold text-ink-900">
            R
          </div>
          <span className="font-semibold text-white">R-Accelerator</span>
        </Link>

        <div className="relative">
          <button
            type="button"
            onClick={() => setSwitcherOpen((value) => !value)}
            className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-sm hover:bg-ink-900"
          >
            <Building2 className="h-4 w-4 shrink-0 text-ink-400" />
            <span className="min-w-0 flex-1 truncate">
              {current?.company.name ?? "Выберите компанию"}
            </span>
            <ChevronDown className="h-3.5 w-3.5 text-ink-500" />
          </button>

          {switcherOpen ? (
            <div className="absolute z-20 mt-1 w-full overflow-hidden rounded-lg border border-ink-800 bg-ink-900 shadow-xl">
              {companies.map((item) => (
                <button
                  key={item.company.id}
                  type="button"
                  onClick={() => {
                    setCurrentCompany(item.company.id);
                    setSwitcherOpen(false);
                    router.push("/dashboard");
                  }}
                  className={cn(
                    "block w-full px-3 py-2 text-left text-sm hover:bg-ink-800",
                    item.company.id === current?.company.id && "text-brand",
                  )}
                >
                  <span className="block truncate">{item.company.name}</span>
                  <span className="text-xs text-ink-500">{item.role}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
      </div>

      {/* Навигация */}
      <nav className="space-y-0.5 p-3">
        {NAV_ITEMS.map((item) => {
          const active = pathname === item.href;
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={onNavigate}
              className={cn(
                "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm transition-colors",
                active ? "bg-ink-900 font-medium text-white" : "hover:bg-ink-900 hover:text-white",
              )}
            >
              <item.icon className="h-4 w-4" />
              {item.label}
            </Link>
          );
        })}

        {user?.is_platform_admin ? (
          <Link
            href="/admin"
            onClick={onNavigate}
            className={cn(
              "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm transition-colors",
              pathname.startsWith("/admin")
                ? "bg-ink-900 font-medium text-white"
                : "hover:bg-ink-900 hover:text-white",
            )}
          >
            <Settings2 className="h-4 w-4" />
            Админ-панель
          </Link>
        ) : null}
      </nav>

      {/* Список проектов */}
      <div className="min-h-0 flex-1 overflow-y-auto px-3">
        <div className="mb-2 flex items-center justify-between px-2.5">
          <span className="text-xs font-medium uppercase tracking-wide text-ink-500">
            Проекты
          </span>
          <button
            type="button"
            onClick={() => createProject.mutate()}
            disabled={!current || createProject.isPending}
            className="rounded p-1 text-ink-400 hover:bg-ink-900 hover:text-brand disabled:opacity-40"
            aria-label="Создать проект"
          >
            <MessageSquarePlus className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-0.5 pb-4">
          {projects.data?.map(({ project, last_activity }) => {
            const active = pathname === `/projects/${project.id}`;
            return (
              <Link
                key={project.id}
                href={`/projects/${project.id}`}
                onClick={onNavigate}
                className={cn(
                  "block rounded-lg px-2.5 py-2 text-sm transition-colors",
                  active ? "bg-ink-900 text-white" : "hover:bg-ink-900 hover:text-white",
                )}
              >
                <span className="block truncate">{project.name}</span>
                <span className="text-xs text-ink-500">{formatRelative(last_activity)}</span>
              </Link>
            );
          })}

          {projects.isSuccess && projects.data.length === 0 ? (
            <p className="px-2.5 py-3 text-xs text-ink-500">
              Проектов пока нет. Создайте первый — это чат с Alex.
            </p>
          ) : null}
        </div>
      </div>

      {/* Пользователь */}
      <div className="border-t border-ink-800 p-3">
        <div className="flex items-center gap-2 px-1">
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm text-white">{user?.full_name ?? user?.email}</p>
            {user?.full_name ? (
              <p className="truncate text-xs text-ink-500">{user.email}</p>
            ) : null}
          </div>
          <Button variant="ghost" size="icon" onClick={logout} aria-label="Выйти">
            <LogOut className="h-4 w-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}
