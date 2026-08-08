"use client";

/** Управление инструментами агентов. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";

export default function AdminToolsPage() {
  const queryClient = useQueryClient();
  const [form, setForm] = useState({
    key: "",
    name: "",
    description: "",
    implementation: "",
    timeout_seconds: 60,
    max_calls_per_run: 10,
    cost_per_call_usd: 0,
  });

  const tools = useQuery({ queryKey: ["admin-tools"], queryFn: api.admin.tools });
  const implementations = useQuery({
    queryKey: ["tool-implementations"],
    queryFn: api.admin.toolImplementations,
  });

  const create = useMutation({
    mutationFn: () => api.admin.createTool({ ...form, config: {}, is_active: true }),
    onSuccess: () => {
      toast.success("Инструмент создан");
      setForm({ ...form, key: "", name: "", description: "" });
      void queryClient.invalidateQueries({ queryKey: ["admin-tools"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const toggle = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) =>
      api.admin.updateTool(id, { is_active: !isActive }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["admin-tools"] }),
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Инструменты</CardTitle>
        </CardHeader>
        <CardContent>
          {tools.isLoading ? (
            <Skeleton className="h-32" />
          ) : (
            <ul className="divide-y divide-ink-100 dark:divide-ink-800">
              {(tools.data ?? []).map((tool) => (
                <li key={String(tool.id)} className="flex items-start justify-between py-3">
                  <div className="min-w-0 pr-3">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{String(tool.name)}</span>
                      <Badge variant={tool.is_active ? "success" : "neutral"}>
                        {tool.is_active ? "активен" : "выключен"}
                      </Badge>
                    </div>
                    <p className="mt-0.5 line-clamp-2 text-sm text-ink-500">
                      {String(tool.description)}
                    </p>
                    <p className="mt-1 font-mono text-xs text-ink-400">
                      {String(tool.key)} → {String(tool.implementation)}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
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

      <Card>
        <CardHeader>
          <CardTitle>Новый инструмент</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <div>
            <Label htmlFor="tool-impl">Реализация</Label>
            <select
              id="tool-impl"
              value={form.implementation}
              onChange={(event) => setForm({ ...form, implementation: event.target.value })}
              className="h-10 w-full rounded-lg border border-ink-200 bg-white px-3 text-sm dark:border-ink-700 dark:bg-ink-900"
            >
              <option value="">Выберите реализацию</option>
              {(implementations.data ?? []).map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
            <p className="mt-1.5 text-xs text-ink-400">
              Реализации регистрируются в коде; здесь создаётся их конфигурация.
            </p>
          </div>

          <div>
            <Label htmlFor="tool-key">Ключ</Label>
            <Input
              id="tool-key"
              placeholder="deep_web_search"
              value={form.key}
              onChange={(event) => setForm({ ...form, key: event.target.value })}
            />
          </div>

          <div>
            <Label htmlFor="tool-name">Название</Label>
            <Input
              id="tool-name"
              value={form.name}
              onChange={(event) => setForm({ ...form, name: event.target.value })}
            />
          </div>

          <div>
            <Label htmlFor="tool-description">Описание для модели</Label>
            <Textarea
              id="tool-description"
              rows={3}
              value={form.description}
              onChange={(event) => setForm({ ...form, description: event.target.value })}
            />
          </div>

          <Button
            onClick={() => create.mutate()}
            disabled={!form.key || !form.implementation || create.isPending}
          >
            <Plus className="h-4 w-4" />
            Создать
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
