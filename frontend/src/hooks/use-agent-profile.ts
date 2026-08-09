"use client";

/**
 * Профиль агента из витрины команды.
 *
 * Сообщения диалога не носят с собой аватарку Alex: в них лежит текст ответа,
 * а не оформление платформы. Каталог агентов один на всё приложение и почти
 * не меняется, поэтому он запрашивается один раз и живёт в кэше React Query —
 * отдельного запроса на каждое сообщение не возникает.
 */

import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api";
import type { AgentProfile } from "@/lib/types";

/** Ключ центрального агента: он ведёт диалог во всех проектах. */
export const ALEX_KEY = "alex";

/** Час — каталог агентов меняется в админке, а не в ходе работы пользователя. */
const CATALOG_STALE_MS = 60 * 60 * 1000;

export function useAgentProfile(key: string): AgentProfile | undefined {
  const agents = useQuery({
    queryKey: ["agents"],
    queryFn: api.agents.list,
    staleTime: CATALOG_STALE_MS,
  });
  return agents.data?.find((agent) => agent.key === key);
}
