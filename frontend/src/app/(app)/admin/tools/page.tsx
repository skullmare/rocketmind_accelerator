"use client";

/**
 * Инструменты агентов: список и включение/выключение.
 *
 * Создавать инструменты в интерфейсе нельзя, и это не упущение: инструмент —
 * это код (`TOOL_IMPLEMENTATIONS`), а не запись в таблице. Форма позволяла
 * завести конфигурацию, за которой ничего не стоит, — набор инструментов
 * задаётся сидом вместе с реализацией. Здесь их только включают и выключают.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";

export default function AdminToolsPage() {
  const queryClient = useQueryClient();

  const tools = useQuery({
    queryKey: ["admin-tools"],
    queryFn: api.admin.tools,
  });

  const toggle = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) =>
      api.admin.updateTool(id, { is_active: !isActive }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["admin-tools"] }),
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    // Список прижат к левому краю, как и в остальных разделах админки:
    // после удаления формы создания карточка осталась одна, и центрировать
    // её значило бы ломать общую вертикаль страницы.
    <div className="max-w-3xl">
      <Card>
        <CardHeader>
          <CardTitle>Инструменты</CardTitle>
        </CardHeader>
        <CardContent>
          {tools.isLoading ? (
            <Skeleton className="h-32" />
          ) : (
            <ul className="divide-y divide-border">
              {(tools.data ?? []).map((tool) => (
                <li
                  key={String(tool.id)}
                  className="flex flex-col gap-2 py-3 sm:flex-row sm:items-start sm:justify-between"
                >
                  <div className="min-w-0 sm:pr-3">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{String(tool.name)}</span>
                      <Badge variant={tool.is_active ? "green-subtle" : "neutral"} size="sm">
                        {tool.is_active ? "активен" : "выключен"}
                      </Badge>
                    </div>
                    <p className="mt-0.5 line-clamp-2 text-14 text-muted-foreground">
                      {String(tool.description)}
                    </p>
                    <p className="mt-1 font-caption text-12 text-muted-foreground">
                      {String(tool.key)} → {String(tool.implementation)}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    className="self-start sm:shrink-0"
                    onClick={() =>
                      toggle.mutate({
                        id: String(tool.id),
                        isActive: Boolean(tool.is_active),
                      })
                    }
                  >
                    {tool.is_active ? "Выключить" : "Включить"}
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
