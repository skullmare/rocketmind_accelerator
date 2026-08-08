"use client";

/** Управление AI-моделями и их ценами. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
    onSuccess: () => {
      toast.success("Модель по умолчанию изменена");
      void queryClient.invalidateQueries({ queryKey: ["admin-models"] });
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
            <ul className="divide-y divide-ink-100 dark:divide-ink-800">
              {(models.data ?? []).map((model) => (
                <li key={String(model.id)} className="flex items-center justify-between py-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{String(model.display_name)}</span>
                      {model.is_default ? <Badge variant="brand">по умолчанию</Badge> : null}
                    </div>
                    <p className="font-mono text-xs text-ink-400">{String(model.model_key)}</p>
                    <p className="mt-0.5 text-xs text-ink-500">
                      ${String(model.input_price_per_1m)} / ${String(model.output_price_per_1m)} за 1M
                      токенов
                    </p>
                  </div>
                  {!model.is_default ? (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => makeDefault.mutate(String(model.id))}
                    >
                      Сделать основной
                    </Button>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Добавить модель</CardTitle>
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
