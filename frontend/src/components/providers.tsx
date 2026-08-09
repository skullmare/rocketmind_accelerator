"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "next-themes";
import { useState } from "react";
import { Toaster } from "sonner";

import { RouteProgress } from "@/components/layout/route-progress";
import { ApiError } from "@/lib/api";

/**
 * Провайдеры приложения: тема, кэш серверных данных и уведомления.
 *
 * Тему держит `next-themes`: сам по себе переключатель класса на `<html>`
 * пишется за вечер, но правильно он должен ещё и не мигать чужой темой до
 * гидратации, слушать системную настройку и синхронизировать вкладки.
 * Библиотека делает это тремя килобайтами и без зависимостей.
 */
export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            refetchOnWindowFocus: false,
            retry: (failureCount, error) => {
              // Ошибки прав и квот повторять бессмысленно.
              if (error instanceof ApiError && error.status < 500) return false;
              return failureCount < 2;
            },
          },
        },
      }),
  );

  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <QueryClientProvider client={client}>
        <RouteProgress />
        {children}
        {/* Уведомления красятся токенами дизайн-системы, а не палитрой sonner:
            поверхность popover, скругление 8px, без теней. */}
        <Toaster
          position="top-center"
          closeButton
          toastOptions={{
            classNames: {
              toast:
                "rounded-lg border border-border bg-popover text-popover-foreground shadow-none",
              title: "font-body text-14 font-medium",
              description: "font-body text-12 text-muted-foreground",
              actionButton:
                "rounded-sm bg-primary font-mono text-12 uppercase tracking-[0.08em] text-primary-foreground",
              cancelButton:
                "rounded-sm bg-rm-gray-1 font-mono text-12 uppercase tracking-[0.08em] text-foreground",
              // Крестик закрытия рисует sonner своей палитрой — в тёмной теме
              // это был белый кружок поверх тёмного уведомления. Забираем и
              // его: фон уведомления, цвет текста уведомления. Важность нужна
              // потому, что собственные стили sonner приходят из тега <style>,
              // добавленного в head позже нашей таблицы, и по специфичности
              // равны — побеждает тот, кто ниже.
              closeButton:
                "!border-border !bg-inherit !text-current hover:!bg-rm-gray-alpha-200",
              error: "border-red-700 bg-red-900 text-red-fg-subtle",
              success: "border-green-700 bg-green-900 text-green-fg-subtle",
            },
          }}
        />
      </QueryClientProvider>
    </ThemeProvider>
  );
}
