"use client";

/**
 * Каркас админ-панели.
 *
 * Доступ ограничен и на клиенте, и на сервере. Клиентская проверка нужна лишь
 * для того, чтобы не показывать разделы, к которым всё равно нет доступа —
 * настоящая защита в API (`require_platform_admin`).
 */

import { Boxes, Cpu, Library, ShieldAlert, Wrench } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { EmptyState } from "@/components/ui/empty-state";
import { useSession } from "@/lib/store";
import { cn } from "@/lib/utils";

const SECTIONS = [
  { href: "/admin", label: "Обзор", icon: Boxes },
  { href: "/admin/agents", label: "Агенты", icon: Cpu },
  { href: "/admin/tools", label: "Инструменты", icon: Wrench },
  { href: "/admin/models", label: "Модели", icon: Boxes },
  { href: "/admin/knowledge", label: "Знания", icon: Library },
] as const;

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const user = useSession((state) => state.user);

  if (user && !user.is_platform_admin) {
    return (
      <EmptyState
        icon={ShieldAlert}
        title="Доступ ограничен"
        description="Раздел доступен только администраторам платформы."
      />
    );
  }

  return (
    <div className="mx-auto max-w-6xl px-6 py-8">
      <h1 className="text-2xl font-semibold text-ink-900 dark:text-white">
        Администрирование AI-инфраструктуры
      </h1>
      <p className="mt-1 text-sm text-ink-500">
        Агенты, инструменты, модели и базы знаний — данные, а не код: изменения
        применяются сразу, без деплоя.
      </p>

      <nav className="mb-6 mt-6 flex flex-wrap gap-1 border-b border-ink-200 dark:border-ink-800">
        {SECTIONS.map((section) => {
          const active = pathname === section.href;
          return (
            <Link
              key={section.href}
              href={section.href}
              className={cn(
                "flex items-center gap-2 border-b-2 px-3 py-2.5 text-sm transition-colors",
                active
                  ? "border-brand font-medium text-ink-900 dark:text-white"
                  : "border-transparent text-ink-500 hover:text-ink-900 dark:hover:text-white",
              )}
            >
              <section.icon className="h-4 w-4" />
              {section.label}
            </Link>
          );
        })}
      </nav>

      {children}
    </div>
  );
}
