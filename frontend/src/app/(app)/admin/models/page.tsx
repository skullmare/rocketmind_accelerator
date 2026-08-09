"use client";

/**
 * Управление AI-моделями и их ценами.
 *
 * «Модель по умолчанию» — та, на которой работают агенты без явно назначенной
 * модели, и служебные задачи (заголовки чатов, свёртка истории). Она всегда
 * одна: назначение новой снимает флаг с предыдущей.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";

export default function AdminModelsPage() {
  const queryClient = useQueryClient();
  const [form, setForm] = useState({
    provider: "openrouter",
    model_key: "",
    display_name: "",
    input_price_per_1m: 0,
    output_price_per_1m: 0,
    context_window: 128000,
    max_output_tokens: 8192,
  });

  const models = useQuery({ queryKey: ["admin-models"], queryFn: api.admin.models });

  const create = useMutation({
    mutationFn: () => api.admin.createModel({ ...form, is_active: true, is_default: false }),
    onSuccess: () => {
      toast.success("Модель добавлена");
      void queryClient.invalidateQueries({ queryKey: ["admin-models"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const makeDefault = useMutation({
    mutationFn: (modelId: string) => api.admin.updateModel(modelId, { is_default: true }),
    onSuccess: (model) => {
      toast.success(`«${model.display_name}» стала моделью по умолчанию`);
      // Агенты показывают модель по умолчанию — их список тоже устарел.
      void queryClient.invalidateQueries({ queryKey: ["admin-models"] });
      void queryClient.invalidateQueries({ queryKey: ["admin-agents"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Модели</CardTitle>
        </CardHeader>
        <CardContent>
          {models.isLoading ? (
            <Skeleton className="h-32" />
          ) : (
            <ul className="divide-y divide-border">
              {(models.data ?? []).map((model) => (
                <li key={model.id} className="flex items-center justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{model.display_name}</span>
                      {model.is_default ? (
                        <Badge variant="yellow-subtle" size="sm">
                          по умолчанию
                        </Badge>
                      ) : null}
                      {!model.is_active ? (
                        <Badge variant="neutral" size="sm">
                          выключена
                        </Badge>
                      ) : null}
                    </div>
                    <p className="font-caption text-12 text-muted-foreground">{model.model_key}</p>
                    <p className="mt-0.5 text-12 text-muted-foreground">
                      ${model.input_price_per_1m} / ${model.output_price_per_1m} за 1M токенов
                    </p>
                  </div>
                  {model.is_default ? (
                    <span className="shrink-0 text-12 text-muted-foreground">
                      используется по умолчанию
                    </span>
                  ) : (
                    <Button
                      size="sm"
                      variant="outline"
                      className="shrink-0"
                      disabled={makeDefault.isPending}
                      onClick={() => makeDefault.mutate(model.id)}
                      title="Агенты без своей модели и служебные задачи перейдут на неё"
                    >
                      Назначить по умолчанию
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Добавить модель</CardTitle>
          <CardDescription>
            Идентификатор берётся из каталога OpenRouter. Цены нужны для оценки
            стоимости: фактические расходы система берёт из ответа провайдера.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div>
            <Label htmlFor="model-key">Идентификатор в OpenRouter</Label>
            <Input
              id="model-key"
              placeholder="anthropic/claude-sonnet-4.5"
              value={form.model_key}
              onChange={(event) => setForm({ ...form, model_key: event.target.value })}
            />
          </div>
          <div>
            <Label htmlFor="model-name">Отображаемое название</Label>
            <Input
              id="model-name"
              value={form.display_name}
              onChange={(event) => setForm({ ...form, display_name: event.target.value })}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label htmlFor="price-in">Цена входа за 1M, $</Label>
              <Input
                id="price-in"
                type="number"
                step="0.01"
                value={form.input_price_per_1m}
                onChange={(event) =>
                  setForm({ ...form, input_price_per_1m: Number(event.target.value) })
                }
              />
            </div>
            <div>
              <Label htmlFor="price-out">Цена выхода за 1M, $</Label>
              <Input
                id="price-out"
                type="number"
                step="0.01"
                value={form.output_price_per_1m}
                onChange={(event) =>
                  setForm({ ...form, output_price_per_1m: Number(event.target.value) })
                }
              />
            </div>
          </div>
          <Button
            onClick={() => create.mutate()}
            disabled={!form.model_key || !form.display_name || create.isPending}
          >
            <Plus className="h-4 w-4" />
            Добавить
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
