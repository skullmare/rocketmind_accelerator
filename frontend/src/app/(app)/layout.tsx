"use client";

/**
 * Каркас рабочей области: боковая навигация + контент.
 *
 * Здесь же живёт клиентская проверка сессии. Настоящая защита — на backend
 * (каждый запрос проверяет токен и права); этот слой лишь избавляет
 * пользователя от мигания пустыми экранами.
 */

import { Menu, X } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { NoCompanyScreen } from "@/components/layout/no-company";
import { Sidebar } from "@/components/layout/sidebar";
import { Button } from "@/components/ui/button";
import { Logo } from "@/components/ui/logo";
import { Skeleton } from "@/components/ui/skeleton";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { api } from "@/lib/api";
import { useSession } from "@/lib/store";

/** Разделы, которые работают и без компании: аккаунт и админ-панель. */
const COMPANYLESS_ROUTES = ["/profile", "/admin"];

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const user = useSession((state) => state.user);
  const companies = useSession((state) => state.companies);
  const setUser = useSession((state) => state.setUser);
  const setCompanies = useSession((state) => state.setCompanies);

  const [ready, setReady] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    const load = async () => {
      try {
        const [profile, list] = await Promise.all([api.auth.me(), api.companies.list()]);
        setUser(profile);
        setCompanies(list);

        // Онбординг — только для тех, кто его ещё не проходил. Человек,
        // удаливший свою единственную компанию, второй раз через анкету
        // не идёт: он уже рассказал о себе, ему нужна только компания.
        if (list.length === 0 && !profile.onboarding_completed) {
          router.replace("/onboarding");
          return;
        }
        setReady(true);
      } catch {
        router.replace("/login");
      }
    };

    void load();
  }, [router, setUser, setCompanies]);

  // Разделы компании не рендерятся, пока компании нет: их запросы всё равно
  // некуда адресовать, а пустые экраны обещают работу, которой не существует.
  const companyless =
    companies.length === 0 &&
    !COMPANYLESS_ROUTES.some((route) => pathname.startsWith(route));

  if (!ready || !user) {
    return (
      <div className="flex min-h-[100dvh]">
        <div className="hidden w-64 shrink-0 border-r border-sidebar-border bg-sidebar lg:block" />
        <div className="min-w-0 flex-1 space-y-4 p-4 sm:p-8">
          <Skeleton className="h-8 w-48 max-w-full" />
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-32 w-full" />
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-[100dvh] overflow-hidden">
      {/* Десктоп */}
      <div className="hidden w-64 shrink-0 lg:block">
        <Sidebar />
      </div>

      {/* Мобильная навигация поверх контента. Панель уже экрана: край
          контента остаётся виден, и по нему понятно, куда закрывать. */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button
            type="button"
            aria-label="Закрыть меню"
            className="absolute inset-0 bg-rm-gray-alpha-600"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative h-full w-64 max-w-[85vw]">
            <Sidebar onNavigate={() => setMobileOpen(false)} />
          </div>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-2 border-b border-border px-3 py-2 lg:hidden">
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => setMobileOpen((value) => !value)}
            aria-label="Меню"
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </Button>
          <Logo className="h-3.5 w-auto shrink-0 text-foreground" />
          <span className="h5 truncate">R-Accelerator</span>
          <ThemeToggle className="ml-auto" />
        </header>

        <main className="min-h-0 flex-1 overflow-y-auto">
          {companyless ? <NoCompanyScreen /> : children}
        </main>
      </div>
    </div>
  );
}
