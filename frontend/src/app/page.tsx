"use client";

/** Точка входа: направляет пользователя туда, где он должен оказаться. */

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { api } from "@/lib/api";
import { useSession } from "@/lib/store";

export default function RootPage() {
  const router = useRouter();
  const setUser = useSession((state) => state.setUser);
  const setCompanies = useSession((state) => state.setCompanies);

  useEffect(() => {
    const resolveDestination = async () => {
      try {
        const user = await api.auth.me();
        setUser(user);

        const companies = await api.companies.list();
        setCompanies(companies);

        // Без компании работать не с чем — ведём в онбординг.
        router.replace(companies.length === 0 ? "/onboarding" : "/dashboard");
      } catch {
        router.replace("/login");
      }
    };

    void resolveDestination();
  }, [router, setUser, setCompanies]);

  return (
    <div className="flex min-h-screen items-center justify-center">
      <div className="flex items-center gap-3 text-ink-400">
        <span className="h-2 w-2 animate-pulse rounded-full bg-brand" />
        Загрузка
      </div>
    </div>
  );
}
