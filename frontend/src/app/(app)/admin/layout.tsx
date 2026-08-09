"use client";

/**
 * Каркас админ-панели.
 *
 * Разделы показываются по правам пользователя: роль открывает ровно те
 * вкладки, которые покрыты её правами. Клиентская проверка нужна лишь для
 * того, чтобы не показывать то, чего всё равно нельзя открыть, — настоящая
 * защита в API, где каждый маршрут закрыт своим правом.
 */

import { ShieldAlert } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { EmptyState } from "@/components/ui/empty-state";
import { allowedSections, hasAdminAccess, sectionForPath } from "@/lib/admin-sections";
import { useSession } from "@/lib/store";
import { cn } from "@/lib/utils";

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const user = useSession((state) => state.user);

  // Пока профиль не загружен, ничего не решаем: иначе на секунду показали бы
  // «доступ ограничен» тому, у кого доступ есть.
  if (!user) return null;

  if (!hasAdminAccess(user)) {
    return (
      <EmptyState
        icon={ShieldAlert}
        title="Доступ ограничен"
        description="Раздел администрирования открывается ролью. Обратитесь к системному администратору."
      />
    );
  }

  const sections = allowedSections(user);
  const current = sectionForPath(pathname);
  const allowed = current !== undefined && sections.some((item) => item.href === current.href);

  return (
    <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
      <h1 className="h3 text-foreground">Администрирование платформы</h1>
      <p className="mt-2 text-14 text-muted-foreground">
        Агенты, инструменты, модели и базы знаний — данные, а не код: изменения
        применяются сразу, без деплоя. Доступ к разделам задаётся ролями.
      </p>

      <nav className="mb-6 mt-6 flex flex-wrap gap-1 border-b border-border">
        {sections.map((section) => {
          const active = section.href === current?.href;
          return (
            <Link
              key={section.href}
              href={section.href}
              className={cn(
                "flex items-center gap-2 border-b-2 px-3 py-2.5 font-mono text-14 uppercase tracking-[0.04em] transition-colors duration-fast ease-standard",
                active
                  ? "border-primary text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              <section.icon className="h-4 w-4" />
              {section.label}
            </Link>
          );
        })}
      </nav>

      {allowed ? (
        children
      ) : (
        <EmptyState
          icon={ShieldAlert}
          title="Раздел недоступен"
          description="Ваша роль не включает право на этот раздел. Выберите доступную вкладку выше."
        />
      )}
    </div>
  );
}
