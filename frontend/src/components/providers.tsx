"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { Toaster } from "sonner";

import { ApiError } from "@/lib/api";

/** Провайдеры приложения: кэш серверных данных и уведомления. */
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
    <QueryClientProvider client={client}>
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
            error: "border-red-700 bg-red-900 text-red-fg-subtle",
            success: "border-green-700 bg-green-900 text-green-fg-subtle",
          },
        }}
      />
    </QueryClientProvider>
  );
}
