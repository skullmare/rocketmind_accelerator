"use client";

/** Обзор платформы: ключевые показатели и журнал аудита с пагинацией. */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { formatCost, formatRelative } from "@/lib/utils";

const PAGE_SIZE = 25;

export default function AdminOverviewPage() {
  const [page, setPage] = useState(0);
  const [actionFilter, setActionFilter] = useState("");

  const stats = useQuery({ queryKey: ["admin-stats"], queryFn: api.admin.stats });

  const audit = useQuery({
    queryKey: ["admin-audit", page, actionFilter],
    queryFn: () =>
      api.admin.audit({
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
        action: actionFilter || undefined,
      }),
    // Предыдущая страница остаётся на экране, пока грузится следующая —
    // список не «схлопывается» при каждом переключении.
    placeholderData: keepPreviousData,
  });

  if (stats.isLoading) return <Skeleton className="h-40" />;

  const tiles = stats.data
    ? [
        { label: "Пользователи", value: String(stats.data.users) },
        { label: "Компании", value: String(stats.data.companies) },
        { label: "Проекты", value: String(stats.data.projects) },
        { label: "Ходов за 30 дней", value: String(stats.data.runs_last_30d) },
        { label: "Расход за 30 дней", value: formatCost(stats.data.cost_last_30d_rub) },
        { label: "Активных агентов", value: String(stats.data.active_agents) },
        { label: "Активных инструментов", value: String(stats.data.active_tools) },
      ]
    : [];

  const total = audit.data?.total ?? 0;
  const pageCount = Math.max(Math.ceil(total / PAGE_SIZE), 1);
  const rangeStart = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const rangeEnd = Math.min((page + 1) * PAGE_SIZE, total);

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {tiles.map((tile) => (
          <Card key={tile.label}>
            <CardContent className="py-4">
              <p className="font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
                {tile.label}
              </p>
              <p className="mt-2 font-heading text-24 font-bold uppercase tracking-[-0.01em] text-foreground">
                {tile.value}
              </p>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle>Журнал аудита</CardTitle>
          <Input
            value={actionFilter}
            onChange={(event) => {
              setActionFilter(event.target.value);
              setPage(0);
            }}
            placeholder="Фильтр по действию: admin, auth, run…"
            className="sm:max-w-xs"
          />
        </CardHeader>

        <CardContent>
          {audit.isLoading ? (
            <Skeleton className="h-40" />
          ) : (audit.data?.items.length ?? 0) === 0 ? (
            <p className="py-10 text-center text-14 text-muted-foreground">
              {actionFilter ? "По этому фильтру записей нет." : "Записей пока нет."}
            </p>
          ) : (
            <ul className="divide-y divide-border text-14">
              {audit.data?.items.map((entry) => (
                <li key={entry.id} className="flex items-center justify-between gap-3 py-2">
                  <div className="min-w-0">
                    <span className="font-caption text-12 text-foreground">{entry.action}</span>
                    {entry.target_type ? (
                      <span className="ml-2 text-12 text-muted-foreground">{entry.target_type}</span>
                    ) : null}
                  </div>
                  <span className="shrink-0 text-12 text-muted-foreground">
                    {formatRelative(entry.created_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}

          {total > 0 ? (
            <div className="mt-4 flex items-center justify-between border-t border-border pt-4">
              <span className="text-12 text-muted-foreground">
                {rangeStart}–{rangeEnd} из {total}
              </span>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page === 0 || audit.isFetching}
                  onClick={() => setPage((value) => Math.max(value - 1, 0))}
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Назад
                </Button>
                <span className="font-caption text-12 text-muted-foreground">
                  {page + 1} / {pageCount}
                </span>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!audit.data?.has_more || audit.isFetching}
                  onClick={() => setPage((value) => value + 1)}
                >
                  Вперёд
                  <ChevronRight className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
