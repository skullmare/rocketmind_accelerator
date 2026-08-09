"use client";

/** Базы знаний: создание, загрузка документов, статус индексации. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Статус документа — цветовая кодировка бейджами в стиле `subtle`. */
const STATUS_VARIANTS = {
  indexed: "green-subtle",
  processing: "yellow-subtle",
  pending: "neutral",
  failed: "red-subtle",
} as const;

export default function AdminKnowledgePage() {
  const queryClient = useQueryClient();
  const [selectedBase, setSelectedBase] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", slug: "" });
  const fileRef = useRef<HTMLInputElement>(null);

  const bases = useQuery({
    queryKey: ["knowledge-bases"],
    queryFn: api.admin.knowledgeBases,
  });

  const documents = useQuery({
    queryKey: ["documents", selectedBase],
    queryFn: () => api.admin.documents(selectedBase!),
    enabled: Boolean(selectedBase),
    // Индексация идёт в фоне — обновляем список, пока есть незавершённые документы.
    refetchInterval: (query) => {
      const rows = query.state.data ?? [];
      const pending = rows.some((row) =>
        ["pending", "processing"].includes(String(row.status)),
      );
      return pending ? 3000 : false;
    },
  });

  const createBase = useMutation({
    // Идентификатор необязателен: сервер построит его из названия.
    mutationFn: () =>
      api.admin.createKnowledgeBase({
        name: form.name.trim(),
        ...(form.slug.trim() ? { slug: form.slug.trim() } : {}),
      }),
    onSuccess: (base) => {
      toast.success(`База знаний «${base.name}» создана`);
      setForm({ name: "", slug: "" });
      void queryClient.invalidateQueries({ queryKey: ["knowledge-bases"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const upload = useMutation({
    mutationFn: (file: File) => api.admin.uploadDocument(selectedBase!, file),
    onSuccess: () => {
      toast.success("Документ загружен, идёт индексация");
      void queryClient.invalidateQueries({ queryKey: ["documents", selectedBase] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <div className="grid gap-6 lg:grid-cols-[320px_1fr]">
      <div className="space-y-4">
        <Card>
          <CardHeader>
            <CardTitle>Базы знаний</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1">
            {bases.isLoading ? (
              <Skeleton className="h-20" />
            ) : (
              (bases.data ?? []).map((base) => (
                <button
                  key={base.id}
                  type="button"
                  onClick={() => setSelectedBase(base.id)}
                  className={cn(
                    "w-full rounded-sm border px-3 py-2 text-left text-14 transition-colors duration-fast ease-standard",
                    base.id === selectedBase
                      ? "border-ring bg-yellow-900"
                      : "border-border hover:border-rm-gray-4 hover:bg-rm-gray-1",
                  )}
                >
                  <span className="block font-medium">{base.name}</span>
                  <span className="text-12 text-muted-foreground">
                    {base.company_id ? "компания" : "глобальная"} · {base.document_count} документов
                  </span>
                </button>
              ))
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Новая база</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <div>
              <Label htmlFor="kb-name">Название</Label>
              <Input
                id="kb-name"
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
              />
            </div>
            <div>
              <Label htmlFor="kb-slug">Идентификатор (необязательно)</Label>
              <Input
                id="kb-slug"
                placeholder="создастся из названия"
                value={form.slug}
                onChange={(event) => setForm({ ...form, slug: event.target.value })}
              />
              <p className="mt-1.5 text-12 text-muted-foreground">
                Оставьте пустым — идентификатор построится автоматически.
              </p>
            </div>
            <Button
              onClick={() => createBase.mutate()}
              disabled={!form.name.trim() || createBase.isPending}
            >
              {createBase.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Plus className="h-4 w-4" />
              )}
              Создать
            </Button>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>Документы</CardTitle>
          {selectedBase ? (
            <>
              <input
                ref={fileRef}
                type="file"
                className="hidden"
                accept=".pdf,.docx,.xlsx,.csv,.txt,.md"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) upload.mutate(file);
                  event.target.value = "";
                }}
              />
              <Button size="sm" onClick={() => fileRef.current?.click()} disabled={upload.isPending}>
                {upload.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Upload className="h-3.5 w-3.5" />
                )}
                Загрузить
              </Button>
            </>
          ) : null}
        </CardHeader>
        <CardContent>
          {!selectedBase ? (
            <p className="py-12 text-center text-14 text-muted-foreground">
              Выберите базу знаний слева.
            </p>
          ) : documents.isLoading ? (
            <Skeleton className="h-24" />
          ) : (documents.data ?? []).length === 0 ? (
            <p className="py-12 text-center text-14 text-muted-foreground">
              В базе пока нет документов.
            </p>
          ) : (
            <ul className="divide-y divide-border">
              {(documents.data ?? []).map((document) => {
                const status = String(document.status) as keyof typeof STATUS_VARIANTS;
                return (
                  <li
                    key={String(document.id)}
                    className="flex items-center justify-between py-3"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-14 font-medium text-foreground">{String(document.title)}</p>
                      <p className="text-12 text-muted-foreground">
                        {String(document.chunk_count)} фрагментов
                        {document.error_message ? ` · ${String(document.error_message)}` : ""}
                      </p>
                    </div>
                    <Badge variant={STATUS_VARIANTS[status] ?? "neutral"}>{status}</Badge>
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
