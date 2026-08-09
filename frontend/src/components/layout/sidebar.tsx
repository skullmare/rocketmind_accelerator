"use client";

/**
 * Боковая навигация.
 *
 * Информационная архитектура сознательно плоская: проекты (основная работа),
 * команда агентов, компания, биллинг. Админ-панель — отдельный раздел,
 * видимый тому, кому выдана роль с правами администрирования; ссылка ведёт
 * в первый доступный ему раздел, а не в общий обзор, который может быть
 * закрыт.
 *
 * Переключатель компаний в шапке — не украшение: у каждой компании свой
 * баланс, свои проекты и свой контекст, поэтому смена компании меняет всё
 * рабочее пространство, и создание новой компании живёт здесь же.
 *
 * Пока пользователь не состоит ни в одной компании, разделов нет вовсе:
 * проекты, компания и биллинг — это разделы *компании*, и показывать их
 * пустыми значит предлагать работу, которой не существует. Остаётся одно
 * действие — создать компанию.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Building2,
  ChevronDown,
  LayoutGrid,
  MessageSquarePlus,
  Plus,
  Settings2,
  Sparkles,
  UserRound,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { CreateCompanyDialog } from "@/components/company/create-company-dialog";
import { Button } from "@/components/ui/button";
import { Logo } from "@/components/ui/logo";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { allowedSections } from "@/lib/admin-sections";
import { api } from "@/lib/api";
import { useCurrentCompany, useSession } from "@/lib/store";
import { cn, formatRelative } from "@/lib/utils";

/** Разделы, которые существуют только внутри компании. */
const COMPANY_NAV_ITEMS = [
  { href: "/dashboard", label: "Проекты", icon: LayoutGrid },
  { href: "/agents", label: "Команда агентов", icon: Sparkles },
  { href: "/company", label: "Компания", icon: Building2 },
  { href: "/billing", label: "Биллинг", icon: Wallet },
] as const;

export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();

  const user = useSession((state) => state.user);
  const companies = useSession((state) => state.companies);
  const setCurrentCompany = useSession((state) => state.setCurrentCompany);
  const current = useCurrentCompany();

  // Ссылка на админку ведёт в первый доступный раздел: «Обзор» открыт не
  // всем, и вести туда роль без права на журнал аудита значило бы отправлять
  // человека на заведомо закрытую страницу.
  const adminEntry = allowedSections(user)[0]?.href ?? null;

  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);

  // В боковой панели только активные проекты: архив открывается в разделе
  // «Проекты», а не висит постоянно перед глазами.
  const projects = useQuery({
    queryKey: ["projects", current?.company.id, "active"],
    queryFn: () => api.projects.list(current!.company.id),
    enabled: Boolean(current),
  });

  const createProject = useMutation({
    mutationFn: () => api.projects.create(current!.company.id, { name: "Новый проект" }),
    onSuccess: (project) => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      onNavigate?.();
      router.push(`/projects/${project.id}`);
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const switchCompany = (companyId: string) => {
    setCurrentCompany(companyId);
    setSwitcherOpen(false);
    // Данные предыдущей компании больше не относятся к делу.
    void queryClient.invalidateQueries();
    router.push("/dashboard");
  };

  const openCreateCompany = () => {
    setSwitcherOpen(false);
    setCreateOpen(true);
  };

  return (
    <div className="flex h-full w-full shrink-0 flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground">
      {/* Логотип и переключатель компаний */}
      <div className="border-b border-sidebar-border p-3">
        <div className="mb-3 flex items-center gap-2 px-1">
          <Link
            href={current ? "/dashboard" : "/profile"}
            className="flex min-w-0 flex-1 items-center gap-2.5"
          >
            <Logo className="h-4 w-auto shrink-0 text-sidebar-foreground" />
            <span className="h5 truncate text-sidebar-foreground">R-Accelerator</span>
          </Link>
          {/* На узком экране переключатель живёт в шапке: там он виден без
              открытия меню, и два одинаковых рычага рядом ни к чему. */}
          <ThemeToggle className="hidden lg:flex" />
        </div>

        {current ? (
          <div className="relative">
            <button
              type="button"
              onClick={() => setSwitcherOpen((value) => !value)}
              className="flex w-full items-center gap-2 rounded-sm px-2 py-2 text-left text-14 transition-colors duration-fast ease-standard hover:bg-sidebar-accent"
            >
              <Building2 className="h-4 w-4 shrink-0 text-muted-foreground" />
              <span className="min-w-0 flex-1 truncate">{current.company.name}</span>
              <ChevronDown
                className={cn(
                  "h-3.5 w-3.5 text-muted-foreground transition-transform duration-fast ease-standard",
                  switcherOpen && "rotate-180",
                )}
              />
            </button>

            {switcherOpen ? (
              <div className="absolute z-20 mt-1 w-full overflow-hidden rounded-lg border border-border bg-popover text-popover-foreground">
                {companies.map((item) => (
                  <button
                    key={item.company.id}
                    type="button"
                    onClick={() => switchCompany(item.company.id)}
                    className={cn(
                      "block w-full px-3 py-2 text-left text-14 transition-colors duration-fast ease-standard hover:bg-rm-gray-2",
                      item.company.id === current.company.id && "bg-rm-gray-1 font-medium",
                    )}
                  >
                    <span className="block truncate">{item.company.name}</span>
                    <span className="text-12 text-muted-foreground">{item.role}</span>
                  </button>
                ))}

                <div className="border-t border-border p-2">
                  <button
                    type="button"
                    onClick={openCreateCompany}
                    className="flex w-full items-center gap-2 rounded-sm px-1 py-1.5 text-left text-14 text-muted-foreground transition-colors duration-fast ease-standard hover:bg-rm-gray-2 hover:text-foreground"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Новая компания
                  </button>
                </div>
              </div>
            ) : null}
          </div>
        ) : (
          <Button className="w-full" size="sm" onClick={openCreateCompany}>
            <Plus className="h-3.5 w-3.5" />
            Создать компанию
          </Button>
        )}
      </div>

      {/* Навигация. Разделы компании появляются вместе с компанией. */}
      <nav className="space-y-0.5 p-3">
        {current
          ? COMPANY_NAV_ITEMS.map((item) => (
              <NavLink
                key={item.href}
                href={item.href}
                label={item.label}
                icon={item.icon}
                active={pathname === item.href}
                onNavigate={onNavigate}
              />
            ))
          : null}

        {adminEntry ? (
          <NavLink
            href={adminEntry}
            label="Админ-панель"
            icon={Settings2}
            active={pathname.startsWith("/admin")}
            onNavigate={onNavigate}
          />
        ) : null}
      </nav>

      {/* Список проектов */}
      <div className="min-h-0 flex-1 overflow-y-auto px-3">
        {current ? (
          <>
            <div className="mb-2 flex items-center justify-between px-2.5">
              <span className="font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
                Проекты
              </span>
              <button
                type="button"
                onClick={() => createProject.mutate()}
                disabled={createProject.isPending}
                className="rounded-sm p-1 text-muted-foreground transition-colors duration-fast ease-standard hover:bg-sidebar-accent hover:text-foreground disabled:opacity-40"
                aria-label="Создать проект"
              >
                <MessageSquarePlus className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-0.5 pb-4">
              {projects.data?.map(({ project, last_activity }) => (
                <Link
                  key={project.id}
                  href={`/projects/${project.id}`}
                  onClick={onNavigate}
                  className={cn(
                    "block rounded-sm px-2.5 py-2 text-14 transition-colors duration-fast ease-standard",
                    pathname === `/projects/${project.id}`
                      ? "bg-sidebar-accent text-sidebar-accent-foreground"
                      : "text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
                  )}
                >
                  <span className="block truncate">{project.name}</span>
                  <span className="text-12 text-muted-foreground">
                    {formatRelative(last_activity)}
                  </span>
                </Link>
              ))}

              {projects.isSuccess && projects.data.length === 0 ? (
                <p className="px-2.5 py-3 text-12 text-muted-foreground">
                  Проектов пока нет. Создайте первый — это чат с Alex.
                </p>
              ) : null}
            </div>
          </>
        ) : (
          <p className="px-2.5 py-3 text-12 text-muted-foreground">
            Проекты, команда и баланс появятся, как только вы создадите компанию.
          </p>
        )}
      </div>

      {/* Пользователь */}
      <div className="border-t border-sidebar-border p-3">
        <Link
          href="/profile"
          onClick={onNavigate}
          className={cn(
            "flex items-center gap-2 rounded-sm px-1 py-1.5 transition-colors duration-fast ease-standard hover:bg-sidebar-accent",
            pathname === "/profile" && "bg-sidebar-accent",
          )}
        >
          <UserRound className="h-4 w-4 shrink-0 text-muted-foreground" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-14 text-foreground">{user?.full_name ?? user?.email}</p>
            <p className="truncate text-12 text-muted-foreground">
              {user?.full_name ? user.email : "Личный кабинет"}
            </p>
          </div>
        </Link>
      </div>

      <CreateCompanyDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        onCreated={() => {
          void queryClient.invalidateQueries();
          onNavigate?.();
          router.push("/dashboard");
        }}
      />
    </div>
  );
}

function NavLink({
  href,
  label,
  icon: Icon,
  active,
  onNavigate,
}: {
  href: string;
  label: string;
  icon: typeof LayoutGrid;
  active: boolean;
  onNavigate?: () => void;
}) {
  return (
    <Link
      href={href}
      onClick={onNavigate}
      className={cn(
        "flex items-center gap-2.5 rounded-sm px-2.5 py-2 font-mono text-14 uppercase tracking-[0.04em] transition-colors duration-fast ease-standard",
        active
          ? "bg-sidebar-accent text-sidebar-accent-foreground"
          : "text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
      )}
    >
      <Icon className="h-4 w-4" />
      {label}
    </Link>
  );
}
