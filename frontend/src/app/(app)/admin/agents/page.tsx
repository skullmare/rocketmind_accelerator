"use client";

/**
 * Управление агентами.
 *
 * Alex помечен как системный: его можно редактировать, но нельзя удалить или
 * отключить — интерфейс отражает это ограничение, а backend его гарантирует.
 *
 * Инструменты и базы знаний показываются переключателями с текущим
 * состоянием: сервер возвращает подключённые связи вместе с агентом, поэтому
 * после сохранения видно, что именно подключено.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ImagePlus, Loader2, Plus, Save, Trash2, X } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { AgentAvatar } from "@/components/ui/agent-avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input, Label, Select, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { AdminAgent } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Поля агента, которые редактируются формой. */
type AgentDraft = Partial<
  Pick<
    AdminAgent,
    | "name"
    | "description"
    | "system_prompt"
    | "model_id"
    | "temperature"
    | "max_tool_iterations"
    | "is_active"
  >
>;

/** Категории агентов — совпадают с `AgentCategory` на backend. */
const CATEGORIES = [
  { value: "strategy", label: "Стратегия" },
  { value: "research", label: "Исследования" },
  { value: "marketing", label: "Маркетинг" },
  { value: "product", label: "Продукт" },
  { value: "finance", label: "Финансы" },
  { value: "operations", label: "Операции" },
  { value: "reporting", label: "Отчётность" },
] as const;

const EMPTY_NEW_AGENT = {
  key: "",
  name: "",
  description: "",
  category: "strategy",
  system_prompt: "",
  model_id: "",
};

export default function AdminAgentsPage() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [draft, setDraft] = useState<AgentDraft>({});
  const [newAgent, setNewAgent] = useState<typeof EMPTY_NEW_AGENT | null>(null);

  const agents = useQuery({ queryKey: ["admin-agents"], queryFn: api.admin.agents });
  const tools = useQuery({ queryKey: ["admin-tools"], queryFn: api.admin.tools });
  const models = useQuery({ queryKey: ["admin-models"], queryFn: api.admin.models });
  const bases = useQuery({ queryKey: ["knowledge-bases"], queryFn: api.admin.knowledgeBases });

  const selected = agents.data?.find((agent) => agent.id === selectedId);
  const hasChanges = Object.keys(draft).length > 0;

  const refreshAgents = () => queryClient.invalidateQueries({ queryKey: ["admin-agents"] });

  const save = useMutation({
    mutationFn: () => api.admin.updateAgent(selectedId!, draft),
    onSuccess: () => {
      toast.success("Настройки агента сохранены");
      setDraft({});
      void refreshAgents();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  // Агенты — данные, а не код: новый агент появляется записью в БД и сразу
  // попадает в каталог возможностей Alex, без деплоя.
  const create = useMutation({
    mutationFn: () =>
      api.admin.createAgent({
        key: newAgent!.key.trim(),
        name: newAgent!.name.trim(),
        description: newAgent!.description.trim(),
        category: newAgent!.category,
        system_prompt: newAgent!.system_prompt.trim(),
        // Пустое значение означает «модель по умолчанию».
        model_id: newAgent!.model_id || null,
      }),
    onSuccess: (agent) => {
      toast.success(`Агент «${agent.name}» создан и доступен Alex`);
      setNewAgent(null);
      setSelectedId(agent.id);
      setDraft({});
      void refreshAgents();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const remove = useMutation({
    mutationFn: (agentId: string) => api.admin.deleteAgent(agentId),
    onSuccess: () => {
      toast.success("Агент удалён");
      setSelectedId(null);
      void refreshAgents();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  // Переключение связи отправляет полный набор: сервер заменяет список целиком.
  const toggleTools = useMutation({
    mutationFn: (toolIds: string[]) => api.admin.setAgentTools(selectedId!, toolIds),
    onSuccess: () => {
      toast.success("Инструменты агента обновлены");
      void refreshAgents();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const toggleKnowledge = useMutation({
    mutationFn: (baseIds: string[]) => api.admin.setAgentKnowledge(selectedId!, baseIds),
    onSuccess: () => {
      toast.success("Базы знаний агента обновлены");
      void refreshAgents();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  if (agents.isLoading) return <Skeleton className="h-64" />;

  const modelName = (modelId: string | null): string =>
    models.data?.find((model) => model.id === modelId)?.display_name ??
    (models.data?.find((model) => model.is_default)?.display_name
      ? `по умолчанию (${models.data.find((model) => model.is_default)?.display_name})`
      : "по умолчанию");

  return (
    <div className="grid gap-6 lg:grid-cols-[300px_1fr]">
      {/* Список агентов */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <p className="font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
            Агенты ({agents.data?.length ?? 0})
          </p>
          <Button
            size="xs"
            variant="outline"
            onClick={() => {
              setNewAgent(newAgent ? null : { ...EMPTY_NEW_AGENT });
              setSelectedId(null);
            }}
          >
            {newAgent ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
            {newAgent ? "Отмена" : "Новый"}
          </Button>
        </div>

        <div className="max-h-[70vh] space-y-1 overflow-y-auto pr-1">
          {agents.data?.map((agent) => (
            <button
              key={agent.id}
              type="button"
              onClick={() => {
                setSelectedId(agent.id);
                setNewAgent(null);
                setDraft({});
              }}
              className={cn(
                "w-full rounded-sm border px-3 py-2 text-left text-14 transition-colors duration-fast ease-standard",
                agent.id === selectedId
                  ? "border-ring bg-yellow-900"
                  : "border-border hover:border-rm-gray-4 hover:bg-rm-gray-1",
              )}
            >
              <span className="flex items-center gap-2">
                <span className="truncate font-medium">{agent.name}</span>
                {agent.is_system ? (
                  <Badge variant="yellow-subtle" size="sm">
                    Alex
                  </Badge>
                ) : null}
                {!agent.is_active ? (
                  <Badge variant="neutral" size="sm">
                    выкл
                  </Badge>
                ) : null}
              </span>
              <span className="mt-0.5 block truncate font-caption text-12 text-muted-foreground">
                {agent.key}
              </span>
            </button>
          ))}
        </div>
      </div>

      {/* Редактор */}
      <Card>
        <CardContent>
          {newAgent ? (
            <NewAgentForm
              value={newAgent}
              models={(models.data ?? []).map((model) => ({
                id: model.id,
                label: model.display_name + (model.is_default ? " (по умолчанию)" : ""),
              }))}
              pending={create.isPending}
              onChange={setNewAgent}
              onSubmit={() => create.mutate()}
            />
          ) : !selected ? (
            <p className="py-16 text-center text-14 text-muted-foreground">
              Выберите агента слева, чтобы изменить его настройки, или создайте нового.
            </p>
          ) : (
            <div className="space-y-5">
              <div className="flex items-start justify-between gap-4">
                <div className="min-w-0">
                  <h2 className="h5 text-foreground">{selected.name}</h2>
                  <p className="font-caption text-12 text-muted-foreground">{selected.key}</p>
                  <p className="mt-1 text-12 text-muted-foreground">
                    Модель: {modelName(selected.model_id)}
                  </p>
                </div>
                {selected.is_system ? (
                  <Badge variant="yellow-subtle">Системный агент — удаление запрещено</Badge>
                ) : (
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => remove.mutate(selected.id)}
                    disabled={remove.isPending}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Удалить
                  </Button>
                )}
              </div>

              <div>
                <Label htmlFor="agent-name">Название</Label>
                <Input
                  id="agent-name"
                  value={draft.name ?? selected.name}
                  onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                />
              </div>

              <AvatarEditor agent={selected} onChanged={() => void refreshAgents()} />

              <div>
                <Label htmlFor="agent-description">
                  Описание — его читает Alex, когда выбирает исполнителя
                </Label>
                <Textarea
                  id="agent-description"
                  rows={2}
                  value={draft.description ?? selected.description}
                  onChange={(event) => setDraft({ ...draft, description: event.target.value })}
                />
              </div>

              <div>
                <Label htmlFor="agent-prompt">Системный промпт</Label>
                <Textarea
                  id="agent-prompt"
                  rows={12}
                  className="font-caption text-14"
                  value={draft.system_prompt ?? selected.system_prompt}
                  onChange={(event) => setDraft({ ...draft, system_prompt: event.target.value })}
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <Label htmlFor="agent-model">Модель</Label>
                  <Select
                    id="agent-model"
                    value={draft.model_id ?? selected.model_id ?? ""}
                    onChange={(event) =>
                      setDraft({ ...draft, model_id: event.target.value || null })
                    }
                  >
                    <option value="">Модель по умолчанию</option>
                    {models.data?.map((model) => (
                      <option key={model.id} value={model.id}>
                        {model.display_name}
                        {model.is_default ? " (по умолчанию)" : ""}
                      </option>
                    ))}
                  </Select>
                </div>

                <div>
                  <Label htmlFor="agent-temperature">Температура</Label>
                  <Input
                    id="agent-temperature"
                    type="number"
                    step="0.1"
                    min="0"
                    max="2"
                    value={draft.temperature ?? selected.temperature}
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
                    value={draft.max_tool_iterations ?? selected.max_tool_iterations}
                    onChange={(event) =>
                      setDraft({ ...draft, max_tool_iterations: Number(event.target.value) })
                    }
                  />
                </div>
              </div>

              <ToggleGroup
                title="Инструменты"
                hint="Агент может вызвать только подключённые инструменты."
                items={(tools.data ?? []).map((tool) => ({
                  id: tool.id,
                  label: tool.name,
                  disabled: !tool.is_active,
                  note: tool.is_active ? undefined : "инструмент выключен",
                }))}
                selectedIds={selected.tool_ids}
                pending={toggleTools.isPending}
                onToggle={(ids) => toggleTools.mutate(ids)}
              />

              <ToggleGroup
                title="Базы знаний"
                hint="Агент ищет только в подключённых базах."
                items={(bases.data ?? []).map((base) => ({
                  id: base.id,
                  label: base.name,
                  note: `${base.document_count} док.`,
                }))}
                selectedIds={selected.knowledge_base_ids}
                pending={toggleKnowledge.isPending}
                onToggle={(ids) => toggleKnowledge.mutate(ids)}
              />

              <div className="flex items-center gap-3 border-t border-border pt-4">
                <Button onClick={() => save.mutate()} disabled={!hasChanges || save.isPending}>
                  {save.isPending ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Save className="h-4 w-4" />
                  )}
                  Сохранить
                </Button>
                {hasChanges ? (
                  <>
                    <span className="text-12 text-muted-foreground">Есть несохранённые изменения</span>
                    <Button variant="ghost" size="sm" onClick={() => setDraft({})}>
                      Отменить
                    </Button>
                  </>
                ) : null}
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

/**
 * Аватарки агента: анфас и «думающая».
 *
 * Две картинки, а не одна: пока агент работает, интерфейс показывает вторую —
 * это единственный индикатор активности, который занимает площадь на экране.
 * Если «думающая» не загружена, показывается обычная, поэтому обязательной
 * является только первая.
 */
function AvatarEditor({ agent, onChanged }: { agent: AdminAgent; onChanged: () => void }) {
  return (
    <div>
      <Label className="mb-1.5">Аватарки</Label>
      <div className="flex flex-wrap gap-6">
        <AvatarSlot
          agent={agent}
          variant="default"
          title="Анфас"
          hint="Обычное состояние"
          url={agent.avatar_url}
          onChanged={onChanged}
        />
        <AvatarSlot
          agent={agent}
          variant="thinking"
          title="За работой"
          hint="Пока агент думает"
          url={agent.avatar_thinking_url}
          onChanged={onChanged}
        />
      </div>
      <p className="mt-1.5 text-12 text-muted-foreground">
        PNG, JPEG или WebP до 2 МБ. Квадратное изображение: аватар круглый и
        обрезается по центру. Без картинки показываются инициалы.
      </p>
    </div>
  );
}

function AvatarSlot({
  agent,
  variant,
  title,
  hint,
  url,
  onChanged,
}: {
  agent: AdminAgent;
  variant: "default" | "thinking";
  title: string;
  hint: string;
  url: string | null;
  onChanged: () => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);

  const upload = useMutation({
    mutationFn: (file: File) => api.admin.setAgentAvatar(agent.id, variant, file),
    onSuccess: () => {
      toast.success(`Аватарка «${title.toLowerCase()}» обновлена`);
      onChanged();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const clear = useMutation({
    mutationFn: () => api.admin.clearAgentAvatar(agent.id, variant),
    onSuccess: () => {
      toast.success("Аватарка снята");
      onChanged();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <div className="flex items-center gap-3">
      <AgentAvatar
        name={agent.name}
        avatarUrl={url}
        thinkingUrl={null}
        size="lg"
        accentColor={agent.accent_color}
      />
      <div>
        <p className="text-14 text-foreground">{title}</p>
        <p className="text-12 text-muted-foreground">{hint}</p>
        <div className="mt-1.5 flex items-center gap-2">
          <input
            ref={inputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) upload.mutate(file);
              event.target.value = "";
            }}
          />
          <Button
            size="xs"
            variant="outline"
            disabled={upload.isPending || clear.isPending}
            onClick={() => inputRef.current?.click()}
          >
            {upload.isPending ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <ImagePlus className="h-3 w-3" />
            )}
            {url ? "Заменить" : "Загрузить"}
          </Button>
          {url ? (
            <Button
              size="xs"
              variant="ghost"
              disabled={upload.isPending || clear.isPending}
              onClick={() => clear.mutate()}
            >
              Снять
            </Button>
          ) : null}
        </div>
      </div>
    </div>
  );
}

/**
 * Форма нового агента.
 *
 * Полей ровно столько, сколько нужно, чтобы агент заработал: ключ, имя,
 * описание (по нему Alex выбирает исполнителя), категория, системный промпт и
 * модель. Остальное — инструменты, базы знаний, температуру, лимиты —
 * настраивают уже у созданного агента, разумных значений по умолчанию для
 * старта достаточно.
 */
function NewAgentForm({
  value,
  models,
  pending,
  onChange,
  onSubmit,
}: {
  value: {
    key: string;
    name: string;
    description: string;
    category: string;
    system_prompt: string;
    model_id: string;
  };
  models: { id: string; label: string }[];
  pending: boolean;
  onChange: (value: NewAgentFormValue) => void;
  onSubmit: () => void;
}) {
  const keyIsValid = /^[a-z0-9_]+$/.test(value.key);
  const canSubmit =
    keyIsValid &&
    value.name.trim().length > 0 &&
    value.description.trim().length > 0 &&
    value.system_prompt.trim().length >= 10;

  return (
    <div className="space-y-5">
      <div>
        <h2 className="h5 text-foreground">Новый агент</h2>
        <p className="mt-1 text-12 text-muted-foreground">
          Агент — это данные, а не код: после сохранения он сразу попадает
          в каталог возможностей Alex и может получать задачи.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <Label htmlFor="new-agent-key">Ключ</Label>
          <Input
            id="new-agent-key"
            placeholder="unit_economics"
            value={value.key}
            aria-invalid={value.key.length > 0 && !keyIsValid}
            onChange={(event) =>
              onChange({ ...value, key: event.target.value.trim().toLowerCase() })
            }
          />
          <p className="mt-1.5 text-12 text-muted-foreground">
            Латиница, цифры и подчёркивание. Менять его потом нельзя: на ключ
            ссылаются история ходов и записи расходов.
          </p>
        </div>

        <div>
          <Label htmlFor="new-agent-category">Категория</Label>
          <Select
            id="new-agent-category"
            value={value.category}
            onChange={(event) => onChange({ ...value, category: event.target.value })}
          >
            {CATEGORIES.map((category) => (
              <option key={category.value} value={category.value}>
                {category.label}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <div>
        <Label htmlFor="new-agent-name">Название</Label>
        <Input
          id="new-agent-name"
          placeholder="Аналитик юнит-экономики"
          value={value.name}
          onChange={(event) => onChange({ ...value, name: event.target.value })}
        />
      </div>

      <div>
        <Label htmlFor="new-agent-description">
          Описание — его читает Alex, когда выбирает исполнителя
        </Label>
        <Textarea
          id="new-agent-description"
          rows={2}
          placeholder="Считает юнит-экономику, LTV, CAC и точку безубыточности по данным компании"
          value={value.description}
          onChange={(event) => onChange({ ...value, description: event.target.value })}
        />
      </div>

      <div>
        <Label htmlFor="new-agent-prompt">Системный промпт</Label>
        <Textarea
          id="new-agent-prompt"
          rows={12}
          className="font-caption text-14"
          placeholder="Опишите роль агента, порядок работы и формат результата."
          value={value.system_prompt}
          onChange={(event) => onChange({ ...value, system_prompt: event.target.value })}
        />
      </div>

      <div>
        <Label htmlFor="new-agent-model">Модель</Label>
        <Select
          id="new-agent-model"
          value={value.model_id}
          onChange={(event) => onChange({ ...value, model_id: event.target.value })}
        >
          <option value="">Модель по умолчанию</option>
          {models.map((model) => (
            <option key={model.id} value={model.id}>
              {model.label}
            </option>
          ))}
        </Select>
      </div>

      <div className="flex items-center gap-3 border-t border-border pt-4">
        <Button onClick={onSubmit} disabled={!canSubmit || pending}>
          {pending ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Plus className="h-4 w-4" />
          )}
          Создать агента
        </Button>
        <span className="text-12 text-muted-foreground">
          Инструменты и базы знаний подключаются после создания.
        </span>
      </div>
    </div>
  );
}

type NewAgentFormValue = {
  key: string;
  name: string;
  description: string;
  category: string;
  system_prompt: string;
  model_id: string;
};

/** Набор переключаемых связей агента с отображением текущего состояния. */
function ToggleGroup({
  title,
  hint,
  items,
  selectedIds,
  pending,
  onToggle,
}: {
  title: string;
  hint: string;
  items: { id: string; label: string; note?: string; disabled?: boolean }[];
  selectedIds: string[];
  pending: boolean;
  onToggle: (ids: string[]) => void;
}) {
  const selected = new Set(selectedIds);

  return (
    <div>
      <div className="mb-1.5 flex items-center gap-2">
        <Label className="mb-0">{title}</Label>
        <span className="text-12 text-muted-foreground">
          подключено: {selectedIds.length} из {items.length}
        </span>
        {pending ? (
          <Loader2 className="h-3 w-3 animate-spin text-yellow-fg-subtle" />
        ) : null}
      </div>

      {items.length === 0 ? (
        <p className="text-14 text-muted-foreground">Пока нечего подключать.</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {items.map((item) => {
            const isOn = selected.has(item.id);
            return (
              <button
                key={item.id}
                type="button"
                disabled={pending || item.disabled}
                onClick={() =>
                  onToggle(
                    isOn
                      ? selectedIds.filter((id) => id !== item.id)
                      : [...selectedIds, item.id],
                  )
                }
                className={cn(
                  "flex items-center gap-2 rounded-sm border px-3 py-1.5 text-14 transition-colors duration-fast ease-standard disabled:opacity-40",
                  isOn
                    ? "border-ring bg-yellow-900 font-medium"
                    : "border-border hover:border-rm-gray-4 hover:bg-rm-gray-1",
                )}
              >
                {isOn ? <Check className="h-3.5 w-3.5 text-yellow-fg-subtle" /> : null}
                {item.label}
                {item.note ? (
                  <span className="text-12 text-muted-foreground">{item.note}</span>
                ) : null}
              </button>
            );
          })}
        </div>
      )}
      <p className="mt-1.5 text-12 text-muted-foreground">{hint}</p>
    </div>
  );
}
