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
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 sm:py-8">
      <h1 className="h3 text-foreground">Команда агентов</h1>
      <p className="mt-2 text-14 text-muted-foreground">
        Alex сам решает, кого привлечь к задаче. Вам не нужно выбирать агента вручную.
      </p>

      <div className="mb-6 mt-6 flex flex-wrap gap-2">
        {categories.map((item) => (
          <button
            key={item}
            type="button"
            onClick={() => setCategory(item)}
            className={cn(
              "h-8 rounded-sm border px-3 font-mono text-12 uppercase tracking-[0.04em] transition-colors duration-fast ease-standard",
              category === item
                ? "border-transparent bg-secondary text-secondary-foreground"
                : "border-border bg-card text-muted-foreground hover:border-rm-gray-4 hover:bg-rm-gray-1",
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
                      <h3 className="h5 text-foreground">{agent.name}</h3>
                      <Badge variant="violet-subtle" size="sm">
                        {CATEGORY_LABELS[agent.category] ?? agent.category}
                      </Badge>
                    </div>
                    <p className="mt-2 text-14 text-muted-foreground">{agent.description}</p>

                    {agent.capabilities.length > 0 ? (
                      <ul className="mt-3 flex flex-wrap gap-1.5">
                        {agent.capabilities.slice(0, 4).map((capability) => (
                          <li
                            key={capability}
                            className="rounded-sm border border-border bg-rm-gray-1 px-2 py-0.5 text-12 text-muted-foreground"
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
