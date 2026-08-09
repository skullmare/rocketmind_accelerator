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
    <div className="flex h-full w-64 shrink-0 flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground">
      {/* Логотип и переключатель компаний */}
      <div className="border-b border-sidebar-border p-3">
        <Link href="/dashboard" className="mb-3 flex items-center gap-2.5 px-1">
          <div className="flex h-8 w-8 items-center justify-center rounded-sm bg-primary font-heading text-16 font-extrabold text-primary-foreground">
            R
          </div>
          <span className="h5 text-sidebar-foreground">R-Accelerator</span>
        </Link>

        <div className="relative">
          <button
            type="button"
            onClick={() => setSwitcherOpen((value) => !value)}
            className="flex w-full items-center gap-2 rounded-sm px-2 py-2 text-left text-14 transition-colors duration-fast ease-standard hover:bg-sidebar-accent"
          >
            <Building2 className="h-4 w-4 shrink-0 text-muted-foreground" />
            <span className="min-w-0 flex-1 truncate">
              {current?.company.name ?? "Выберите компанию"}
            </span>
            <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
          </button>

          {switcherOpen ? (
            <div className="absolute z-20 mt-1 w-full overflow-hidden rounded-lg border border-border bg-popover text-popover-foreground">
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
                    "block w-full px-3 py-2 text-left text-14 transition-colors duration-fast ease-standard hover:bg-rm-gray-2",
                    item.company.id === current?.company.id && "bg-rm-gray-1 font-medium",
                  )}
                >
                  <span className="block truncate">{item.company.name}</span>
                  <span className="text-12 text-muted-foreground">{item.role}</span>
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
                "flex items-center gap-2.5 rounded-sm px-2.5 py-2 font-mono text-14 uppercase tracking-[0.04em] transition-colors duration-fast ease-standard",
                active
                  ? "bg-sidebar-accent text-sidebar-accent-foreground"
                  : "text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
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
              "flex items-center gap-2.5 rounded-sm px-2.5 py-2 font-mono text-14 uppercase tracking-[0.04em] transition-colors duration-fast ease-standard",
              pathname.startsWith("/admin")
                ? "bg-sidebar-accent text-sidebar-accent-foreground"
                : "text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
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
          <span className="font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
            Проекты
          </span>
          <button
            type="button"
            onClick={() => createProject.mutate()}
            disabled={!current || createProject.isPending}
            className="rounded-sm p-1 text-muted-foreground transition-colors duration-fast ease-standard hover:bg-sidebar-accent hover:text-foreground disabled:opacity-40"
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
                  "block rounded-sm px-2.5 py-2 text-14 transition-colors duration-fast ease-standard",
                  active
                    ? "bg-sidebar-accent text-sidebar-accent-foreground"
                    : "text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
                )}
              >
                <span className="block truncate">{project.name}</span>
                <span className="text-12 text-muted-foreground">{formatRelative(last_activity)}</span>
              </Link>
            );
          })}

          {projects.isSuccess && projects.data.length === 0 ? (
            <p className="px-2.5 py-3 text-12 text-muted-foreground">
              Проектов пока нет. Создайте первый — это чат с Alex.
            </p>
          ) : null}
        </div>
      </div>

      {/* Пользователь */}
      <div className="border-t border-sidebar-border p-3">
        <div className="flex items-center gap-2 px-1">
          <div className="min-w-0 flex-1">
            <p className="truncate text-14 text-foreground">{user?.full_name ?? user?.email}</p>
            {user?.full_name ? (
              <p className="truncate text-12 text-muted-foreground">{user.email}</p>
            ) : null}
          </div>
          <Button variant="ghost" size="icon-sm" onClick={logout} aria-label="Выйти">
            <LogOut className="h-4 w-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}
