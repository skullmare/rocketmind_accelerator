"use client";

/** Обзор платформы: ключевые показатели и последние действия в аудите. */

import { useQuery } from "@tanstack/react-query";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { formatCost, formatRelative } from "@/lib/utils";

export default function AdminOverviewPage() {
  const stats = useQuery({ queryKey: ["admin-stats"], queryFn: api.admin.stats });
  const audit = useQuery({ queryKey: ["admin-audit"], queryFn: api.admin.audit });

  if (stats.isLoading) return <Skeleton className="h-40" />;

  const tiles = stats.data
    ? [
        { label: "Пользователи", value: stats.data.users },
        { label: "Компании", value: stats.data.companies },
        { label: "Проекты", value: stats.data.projects },
        { label: "Ходов за 30 дней", value: stats.data.runs_last_30d },
        { label: "Расход за 30 дней", value: formatCost(stats.data.cost_last_30d_usd) },
        { label: "Активных агентов", value: stats.data.active_agents },
        { label: "Активных инструментов", value: stats.data.active_tools },
      ]
    : [];

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {tiles.map((tile) => (
          <Card key={tile.label}>
            <CardContent className="py-4">
              <p className="text-xs uppercase tracking-wide text-ink-400">{tile.label}</p>
              <p className="mt-1.5 text-2xl font-semibold text-ink-900 dark:text-white">
                {tile.value}
              </p>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Журнал аудита</CardTitle>
        </CardHeader>
        <CardContent>
          {audit.isLoading ? (
            <Skeleton className="h-24" />
          ) : (
            <ul className="divide-y divide-ink-100 text-sm dark:divide-ink-800">
              {(audit.data ?? []).slice(0, 30).map((entry, index) => (
                <li key={index} className="flex items-center justify-between py-2">
                  <span className="font-mono text-xs text-ink-700 dark:text-ink-200">
                    {String(entry.action)}
                  </span>
                  <span className="text-xs text-ink-400">
                    {formatRelative(String(entry.created_at))}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
