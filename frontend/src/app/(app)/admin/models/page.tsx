"use client";

/**
 * Модели: подключение из каталога OpenRouter.
 *
 * Формы добавления модели здесь нет намеренно. Список моделей и их цены
 * публикует провайдер, поэтому вводить их руками — только повод ошибиться
 * на порядок в цене и получить неверный счёт. Каталог отфильтрован до
 * моделей, на которых агент действительно может работать: текст на входе и
 * выходе плюс поддержка вызова инструментов.
 *
 * «Модель по умолчанию» — та, на которой работают агенты без явно назначенной
 * модели, и служебные задачи (заголовки чатов, свёртка истории). Она всегда
 * одна: назначение новой снимает флаг с предыдущей.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Loader2, Plus, RefreshCw, Search, Trash2 } from "lucide-react";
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

/** Цена за 1M токенов: вход / выход. */
function priceLabel(input: number, output: number): string {
  const format = (value: number) => (value > 0 ? `$${value.toFixed(2)}` : "бесплатно");
  return `${format(input)} / ${format(output)} за 1M токенов`;
}

export default function AdminModelsPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");

  const models = useQuery({ queryKey: ["admin-models"], queryFn: api.admin.models });
  const catalog = useQuery({
    queryKey: ["model-catalog"],
    queryFn: () => api.admin.modelCatalog(),
    // Каталог провайдера меняется днями, а не минутами — сервер кэширует его
    // на час, клиенту незачем перезапрашивать чаще.
    staleTime: 10 * 60_000,
  });

  const refreshAll = () => {
    void queryClient.invalidateQueries({ queryKey: ["admin-models"] });
    void queryClient.invalidateQueries({ queryKey: ["model-catalog"] });
    void queryClient.invalidateQueries({ queryKey: ["admin-agents"] });
  };

  const connect = useMutation({
    mutationFn: (modelKey: string) => api.admin.importModel(modelKey),
    onSuccess: (model) => {
      toast.success(`Модель «${model.display_name}» подключена`);
      refreshAll();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const disconnect = useMutation({
    mutationFn: (modelId: string) => api.admin.deleteModel(modelId),
    onSuccess: () => {
      toast.success("Модель отключена");
      refreshAll();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const makeDefault = useMutation({
    mutationFn: (modelId: string) => api.admin.updateModel(modelId, { is_default: true }),
    onSuccess: (model) => {
      toast.success(`«${model.display_name}» стала моделью по умолчанию`);
      refreshAll();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const syncPrices = useMutation({
    mutationFn: () => api.admin.syncModelPrices(),
    onSuccess: (result) => {
      toast.success(result.message);
      refreshAll();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const needle = search.trim().toLowerCase();
  const catalogRows = (catalog.data ?? []).filter(
    (model) =>
      !needle ||
      model.model_key.toLowerCase().includes(needle) ||
      model.display_name.toLowerCase().includes(needle),
  );

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-3">
          <div>
            <CardTitle>Подключённые модели</CardTitle>
            <CardDescription>
              Доступны для назначения агентам в разделе «Агенты».
            </CardDescription>
          </div>
          <Button
            size="sm"
            variant="outline"
            className="shrink-0"
            onClick={() => syncPrices.mutate()}
            disabled={syncPrices.isPending}
            title="Перечитать цены из каталога OpenRouter"
          >
            {syncPrices.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RefreshCw className="h-3.5 w-3.5" />
            )}
            Обновить цены
          </Button>
        </CardHeader>
        <CardContent>
          {models.isLoading ? (
            <Skeleton className="h-32" />
          ) : (models.data ?? []).length === 0 ? (
            <p className="py-8 text-center text-14 text-muted-foreground">
              Пока не подключено ни одной модели. Выберите нужные в каталоге справа.
            </p>
          ) : (
            <ul className="divide-y divide-border">
              {(models.data ?? []).map((model) => (
                <li key={model.id} className="flex items-start justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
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
                    <p className="font-caption text-12 text-muted-foreground">
                      {model.model_key}
                    </p>
                    <p className="mt-0.5 text-12 text-muted-foreground">
                      {priceLabel(model.input_price_per_1m, model.output_price_per_1m)}
                    </p>
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    {model.is_default ? (
                      <span className="text-12 text-muted-foreground">используется</span>
                    ) : (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={makeDefault.isPending}
                          onClick={() => makeDefault.mutate(model.id)}
                          title="Агенты без своей модели и служебные задачи перейдут на неё"
                        >
                          По умолчанию
                        </Button>
                        <Button
                          size="icon-sm"
                          variant="ghost"
                          disabled={disconnect.isPending}
                          onClick={() => disconnect.mutate(model.id)}
                          aria-label={`Отключить ${model.display_name}`}
                          title="Отключить модель"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Каталог OpenRouter</CardTitle>
          <CardDescription>
            Только модели, пригодные для агентов: текст на входе и выходе плюс
            поддержка вызова инструментов. Цены приходят из каталога.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div>
            <Label htmlFor="model-search">Поиск по каталогу</Label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                id="model-search"
                className="pl-9"
                placeholder="anthropic, gpt, gemini…"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
          </div>

          {catalog.isLoading ? (
            <Skeleton className="h-64" />
          ) : catalog.isError ? (
            <div className="space-y-3 py-6 text-center">
              <p className="text-14 text-muted-foreground">
                Каталог недоступен: проверьте OPENROUTER_API_KEY и связь с провайдером.
              </p>
              <Button size="sm" variant="outline" onClick={() => void catalog.refetch()}>
                <RefreshCw className="h-3.5 w-3.5" />
                Повторить
              </Button>
            </div>
          ) : (
            <>
              <p className="text-12 text-muted-foreground">
                Найдено моделей: {catalogRows.length}
              </p>
              <ul className="max-h-[60vh] divide-y divide-border overflow-y-auto pr-1">
                {catalogRows.map((model) => (
                  <li
                    key={model.model_key}
                    className="flex items-start justify-between gap-3 py-3"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-14 font-medium text-foreground">
                        {model.display_name}
                      </p>
                      <p className="truncate font-caption text-12 text-muted-foreground">
                        {model.model_key}
                      </p>
                      <p className="mt-0.5 text-12 text-muted-foreground">
                        {priceLabel(model.input_price_per_1m, model.output_price_per_1m)} ·
                        контекст {Math.round(model.context_window / 1000)}K
                      </p>
                    </div>

                    {model.is_connected ? (
                      <span className="flex shrink-0 items-center gap-1.5 text-12 text-muted-foreground">
                        <Check className="h-3.5 w-3.5 text-yellow-fg-subtle" />
                        подключена
                      </span>
                    ) : (
                      <Button
                        size="sm"
                        variant="outline"
                        className="shrink-0"
                        disabled={connect.isPending}
                        onClick={() => connect.mutate(model.model_key)}
                      >
                        <Plus className="h-3.5 w-3.5" />
                        Подключить
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
