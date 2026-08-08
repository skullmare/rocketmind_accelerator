"use client";

/**
 * Управление агентами.
 *
 * Alex помечен как системный: его можно редактировать, но нельзя удалить или
 * отключить — интерфейс отражает это ограничение, а backend его гарантирует.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus, Save, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

type AgentRecord = Record<string, never>;

export default function AdminAgentsPage() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, unknown>>({});

  const agents = useQuery({ queryKey: ["admin-agents"], queryFn: api.admin.agents });
  const tools = useQuery({ queryKey: ["admin-tools"], queryFn: api.admin.tools });
  const models = useQuery({ queryKey: ["admin-models"], queryFn: api.admin.models });

  const selected = (agents.data ?? []).find(
    (agent) => String((agent as AgentRecord).id) === selectedId,
  ) as AgentRecord | undefined;

  const save = useMutation({
    mutationFn: () => api.admin.updateAgent(selectedId!, draft),
    onSuccess: () => {
      toast.success("Агент обновлён");
      setDraft({});
      void queryClient.invalidateQueries({ queryKey: ["admin-agents"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const remove = useMutation({
    mutationFn: (agentId: string) => api.admin.deleteAgent(agentId),
    onSuccess: () => {
      toast.success("Агент удалён");
      setSelectedId(null);
      void queryClient.invalidateQueries({ queryKey: ["admin-agents"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const setToolLinks = useMutation({
    mutationFn: (toolIds: string[]) => api.admin.setAgentTools(selectedId!, toolIds),
    onSuccess: () => {
      toast.success("Инструменты обновлены");
      void queryClient.invalidateQueries({ queryKey: ["admin-agents"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  if (agents.isLoading) return <Skeleton className="h-64" />;

  const field = (key: string): string =>
    String(draft[key] ?? (selected ? selected[key as keyof AgentRecord] : "") ?? "");

  return (
    <div className="grid gap-6 lg:grid-cols-[300px_1fr]">
      {/* Список агентов */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-sm font-medium">Агенты ({agents.data?.length ?? 0})</span>
          <Button size="sm" variant="outline" disabled title="Создание агента — форма ниже">
            <Plus className="h-3.5 w-3.5" />
          </Button>
        </div>

        <div className="max-h-[70vh] space-y-1 overflow-y-auto pr-1">
          {(agents.data ?? []).map((agent) => {
            const record = agent as AgentRecord;
            const id = String(record.id);
            return (
              <button
                key={id}
                type="button"
                onClick={() => {
                  setSelectedId(id);
                  setDraft({});
                }}
                className={cn(
                  "w-full rounded-lg border px-3 py-2 text-left text-sm transition-colors",
                  id === selectedId
                    ? "border-brand bg-brand-50 dark:bg-brand-900/20"
                    : "border-ink-200 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-900",
                )}
              >
                <div className="flex items-center gap-2">
                  <span className="truncate font-medium">{String(record.name)}</span>
                  {record.is_system ? <Badge variant="brand">Alex</Badge> : null}
                  {!record.is_active ? <Badge variant="neutral">выкл</Badge> : null}
                </div>
                <span className="font-mono text-xs text-ink-400">{String(record.key)}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Редактор */}
      <Card>
        <CardContent>
          {!selected ? (
            <p className="py-16 text-center text-sm text-ink-500">
              Выберите агента слева, чтобы изменить его настройки.
            </p>
          ) : (
            <div className="space-y-4">
              <div className="flex items-start justify-between">
                <div>
                  <h2 className="text-lg font-semibold">{String(selected.name)}</h2>
                  <p className="font-mono text-xs text-ink-400">{String(selected.key)}</p>
                </div>
                {!selected.is_system ? (
                  <Button
                    variant="danger"
                    size="sm"
                    onClick={() => remove.mutate(String(selected.id))}
                    disabled={remove.isPending}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Удалить
                  </Button>
                ) : (
                  <Badge variant="brand">Системный агент — удаление запрещено</Badge>
                )}
              </div>

              <div>
                <Label htmlFor="agent-name">Название</Label>
                <Input
                  id="agent-name"
                  value={field("name")}
                  onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                />
              </div>

              <div>
                <Label htmlFor="agent-description">
                  Описание (его видит Alex при выборе исполнителя)
                </Label>
                <Textarea
                  id="agent-description"
                  rows={2}
                  value={field("description")}
                  onChange={(event) => setDraft({ ...draft, description: event.target.value })}
                />
              </div>

              <div>
                <Label htmlFor="agent-prompt">Системный промпт</Label>
                <Textarea
                  id="agent-prompt"
                  rows={12}
                  className="font-mono text-[13px]"
                  value={field("system_prompt")}
                  onChange={(event) => setDraft({ ...draft, system_prompt: event.target.value })}
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <Label htmlFor="agent-model">Модель</Label>
                  <select
                    id="agent-model"
                    value={field("model_id")}
                    onChange={(event) => setDraft({ ...draft, model_id: event.target.value })}
                    className="h-10 w-full rounded-lg border border-ink-200 bg-white px-3 text-sm dark:border-ink-700 dark:bg-ink-900"
                  >
                    <option value="">По умолчанию</option>
                    {(models.data ?? []).map((model) => (
                      <option key={String(model.id)} value={String(model.id)}>
                        {String(model.display_name)}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <Label htmlFor="agent-temperature">Температура</Label>
                  <Input
                    id="agent-temperature"
                    type="number"
                    step="0.1"
                    min="0"
                    max="2"
                    value={field("temperature")}
                    onChange={(event) =>
                      setDraft({ ...draft, temperature: Number(event.target.value) })
                    }
                  />
                </div>

                <div>
                  <Label htmlFor="agent-iterations">Итераций инструментов</Label>
                  <Input
                    id="agent-iterations"
                    type="number"
                    min="1"
                    max="12"
                    value={field("max_tool_iterations")}
                    onChange={(event) =>
                      setDraft({ ...draft, max_tool_iterations: Number(event.target.value) })
                    }
                  />
                </div>
              </div>

              <div>
                <Label>Подключённые инструменты</Label>
                <div className="flex flex-wrap gap-2">
                  {(tools.data ?? []).map((tool) => (
                    <button
                      key={String(tool.id)}
                      type="button"
                      onClick={() => setToolLinks.mutate([String(tool.id)])}
                      className="rounded-lg border border-ink-200 px-3 py-1.5 text-sm hover:border-brand dark:border-ink-700"
                    >
                      {String(tool.name)}
                    </button>
                  ))}
                </div>
                <p className="mt-1.5 text-xs text-ink-400">
                  Нажатие заменяет набор инструментов агента выбранным.
                </p>
              </div>

              <div className="flex items-center gap-3 border-t border-ink-100 pt-4 dark:border-ink-800">
                <Button
                  onClick={() => save.mutate()}
                  disabled={Object.keys(draft).length === 0 || save.isPending}
                >
                  {save.isPending ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Save className="h-4 w-4" />
                  )}
                  Сохранить
                </Button>
                {Object.keys(draft).length > 0 ? (
                  <span className="text-xs text-ink-500">Есть несохранённые изменения</span>
                ) : null}
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
