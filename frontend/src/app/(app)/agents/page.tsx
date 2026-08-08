"use client";

/** Витрина команды агентов: кто есть в системе и что умеет. */

import { useQuery } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useState } from "react";

import { AgentAvatar } from "@/components/ui/agent-avatar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const CATEGORY_LABELS: Record<string, string> = {
  orchestration: "Оркестрация",
  strategy: "Стратегия",
  research: "Исследования",
  marketing: "Маркетинг",
  product: "Продукт",
  finance: "Финансы",
  operations: "Операции",
  reporting: "Отчётность",
};

export default function AgentsPage() {
  const [category, setCategory] = useState<string>("all");

  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents.list });

  const categories = ["all", ...new Set((agents.data ?? []).map((agent) => agent.category))];
  const visible = (agents.data ?? []).filter(
    (agent) => category === "all" || agent.category === category,
  );

  return (
    <div className="mx-auto max-w-5xl px-6 py-8">
      <h1 className="text-2xl font-semibold text-ink-900 dark:text-white">Команда агентов</h1>
      <p className="mt-1 text-sm text-ink-500">
        Alex сам решает, кого привлечь к задаче. Вам не нужно выбирать агента вручную.
      </p>

      <div className="mb-6 mt-6 flex flex-wrap gap-2">
        {categories.map((item) => (
          <button
            key={item}
            type="button"
            onClick={() => setCategory(item)}
            className={cn(
              "rounded-full px-3.5 py-1.5 text-sm transition-colors",
              category === item
                ? "bg-ink-900 text-white dark:bg-white dark:text-ink-900"
                : "bg-ink-100 text-ink-600 hover:bg-ink-200 dark:bg-ink-800 dark:text-ink-300",
            )}
          >
            {item === "all" ? "Все" : (CATEGORY_LABELS[item] ?? item)}
          </button>
        ))}
      </div>

      {agents.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2">
          {[0, 1, 2, 3].map((index) => (
            <Skeleton key={index} className="h-32" />
          ))}
        </div>
      ) : visible.length === 0 ? (
        <Card>
          <EmptyState
            icon={Sparkles}
            title="Агенты не найдены"
            description="В этой категории пока нет активных агентов."
          />
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {visible.map((agent) => (
            <Card key={agent.key}>
              <CardContent>
                <div className="flex items-start gap-3">
                  <AgentAvatar
                    name={agent.name}
                    avatarUrl={agent.avatar_url}
                    accentColor={agent.accent_color}
                    size="lg"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <h3 className="font-medium text-ink-900 dark:text-white">{agent.name}</h3>
                      <Badge variant="outline">
                        {CATEGORY_LABELS[agent.category] ?? agent.category}
                      </Badge>
                    </div>
                    <p className="mt-1 text-sm text-ink-500">{agent.description}</p>

                    {agent.capabilities.length > 0 ? (
                      <ul className="mt-3 flex flex-wrap gap-1.5">
                        {agent.capabilities.slice(0, 4).map((capability) => (
                          <li
                            key={capability}
                            className="rounded-md bg-ink-100 px-2 py-0.5 text-xs text-ink-600 dark:bg-ink-800 dark:text-ink-300"
                          >
                            {capability}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
