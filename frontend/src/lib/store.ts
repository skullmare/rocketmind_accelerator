"use client";

/**
 * Клиентское состояние: текущий пользователь и выбранная компания.
 *
 * Серверные данные держит React Query — здесь только то, что действительно
 * является состоянием интерфейса. Выбранная компания сохраняется в
 * localStorage, чтобы не сбрасываться при перезагрузке.
 */

import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { CompanyWithRole, User } from "./types";

interface SessionState {
  user: User | null;
  companies: CompanyWithRole[];
  currentCompanyId: string | null;
  setUser: (user: User | null) => void;
  setCompanies: (companies: CompanyWithRole[]) => void;
  setCurrentCompany: (companyId: string | null) => void;
  reset: () => void;
}

export const useSession = create<SessionState>()(
  persist(
    (set) => ({
      user: null,
      companies: [],
      currentCompanyId: null,

      setUser: (user) => set({ user }),

      setCompanies: (companies) =>
        set((state) => ({
          companies,
          // Если сохранённая компания больше недоступна — берём первую.
          currentCompanyId:
            state.currentCompanyId &&
            companies.some((item) => item.company.id === state.currentCompanyId)
              ? state.currentCompanyId
              : (companies[0]?.company.id ?? null),
        })),

      setCurrentCompany: (companyId) => set({ currentCompanyId: companyId }),

      reset: () => set({ user: null, companies: [], currentCompanyId: null }),
    }),
    {
      name: "raccel-session",
      // Пользователь и список компаний перезапрашиваются с сервера,
      // в хранилище держим только выбор интерфейса.
      partialize: (state) => ({ currentCompanyId: state.currentCompanyId }),
    },
  ),
);

/** Текущая компания вместе с ролью пользователя в ней. */
export function useCurrentCompany(): CompanyWithRole | null {
  const companies = useSession((state) => state.companies);
  const currentId = useSession((state) => state.currentCompanyId);
  return companies.find((item) => item.company.id === currentId) ?? null;
}
