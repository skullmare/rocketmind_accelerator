"use client";

/**
 * Базы знаний: создание и удаление баз, загрузка, переиспользование и
 * удаление документов.
 *
 * Один и тот же файл может понадобиться нескольким базам знаний — например,
 * методология и в общей базе платформы, и в базе конкретного направления.
 * Загружать его дважды незачем: файл уже лежит в хранилище, и в новую базу
 * он добавляется ссылкой. Заново выполняется только индексация — у каждой
 * базы свои параметры нарезки и своя коллекция векторов.
 *
 * Переиспользовать можно лишь то, что загружали как документ базы знаний:
 * в том же хранилище лежат аватарки агентов и вложения переписки, и
 * документами они не являются.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Library, Link2, Loader2, Plus, RefreshCw, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input, Label } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { AdminKnowledgeBase } from "@/lib/types";
import { cn, formatBytes, formatRelative } from "@/lib/utils";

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
  const [libraryOpen, setLibraryOpen] = useState(false);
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
      const pending = rows.some((row) => ["pending", "processing"].includes(row.status));
      return pending ? 3000 : false;
    },
  });

  const library = useQuery({
    queryKey: ["kb-available-files", selectedBase],
    queryFn: () => api.admin.availableFiles(selectedBase!),
    enabled: Boolean(selectedBase) && libraryOpen,
  });

  const refreshDocuments = () => {
    void queryClient.invalidateQueries({ queryKey: ["documents", selectedBase] });
    void queryClient.invalidateQueries({ queryKey: ["kb-available-files", selectedBase] });
    void queryClient.invalidateQueries({ queryKey: ["knowledge-bases"] });
  };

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

  const deleteBase = useMutation({
    mutationFn: (baseId: string) => api.admin.deleteKnowledgeBase(baseId),
    onSuccess: (_result, baseId) => {
      toast.success("База знаний удалена");
      if (baseId === selectedBase) setSelectedBase(null);
      void queryClient.invalidateQueries({ queryKey: ["knowledge-bases"] });
      // Агенты показывают подключённые базы — их список тоже устарел.
      void queryClient.invalidateQueries({ queryKey: ["admin-agents"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const upload = useMutation({
    mutationFn: (file: File) => api.admin.uploadDocument(selectedBase!, file),
    onSuccess: () => {
      toast.success("Документ загружен, идёт индексация");
      refreshDocuments();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const attachFile = useMutation({
    mutationFn: (fileId: string) => api.admin.attachFile(selectedBase!, fileId),
    onSuccess: () => {
      toast.success("Документ подключён, идёт индексация");
      refreshDocuments();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const deleteDocument = useMutation({
    mutationFn: (documentId: string) => api.admin.deleteDocument(documentId),
    onSuccess: () => {
      toast.success("Документ удалён из базы знаний");
      refreshDocuments();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const reindex = useMutation({
    mutationFn: (documentId: string) => api.admin.reindexDocument(documentId),
    onSuccess: () => {
      toast.success("Переиндексация запущена");
      refreshDocuments();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  /** База знаний, для которой открыто подтверждение удаления. */
  const [baseToDelete, setBaseToDelete] = useState<AdminKnowledgeBase | null>(null);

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
            ) : (bases.data ?? []).length === 0 ? (
              <p className="py-4 text-14 text-muted-foreground">
                Баз знаний пока нет. Создайте первую ниже.
              </p>
            ) : (
              (bases.data ?? []).map((base) => (
                <div
                  key={base.id}
                  className={cn(
                    "flex items-center gap-1 rounded-sm border px-1 transition-colors duration-fast ease-standard",
                    base.id === selectedBase
                      ? "border-ring bg-yellow-900"
                      : "border-border hover:border-rm-gray-4 hover:bg-rm-gray-1",
                  )}
                >
                  <button
                    type="button"
                    onClick={() => setSelectedBase(base.id)}
                    className="min-w-0 flex-1 px-2 py-2 text-left text-14"
                  >
                    <span className="block truncate font-medium">{base.name}</span>
                    <span className="text-12 text-muted-foreground">
                      {base.company_id ? "компания" : "глобальная"} · {base.document_count}{" "}
                      документов
                    </span>
                  </button>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    className="shrink-0"
                    disabled={deleteBase.isPending}
                    onClick={() => setBaseToDelete(base)}
                    aria-label={`Удалить базу знаний ${base.name}`}
                    title="Удалить базу знаний"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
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

      <div className="space-y-4">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between gap-2">
            <CardTitle>Документы</CardTitle>
            {selectedBase ? (
              <div className="flex items-center gap-2">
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
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setLibraryOpen((value) => !value)}
                >
                  <Library className="h-3.5 w-3.5" />
                  Из загруженных
                </Button>
                <Button
                  size="sm"
                  onClick={() => fileRef.current?.click()}
                  disabled={upload.isPending}
                >
                  {upload.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Upload className="h-3.5 w-3.5" />
                  )}
                  Загрузить
                </Button>
              </div>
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
                {(documents.data ?? []).map((document) => (
                  <li key={document.id} className="flex items-center justify-between gap-3 py-3">
                    <div className="min-w-0">
                      <p className="truncate text-14 font-medium text-foreground">
                        {document.title}
                      </p>
                      <p className="text-12 text-muted-foreground">
                        {document.chunk_count} фрагментов
                        {document.error_message ? ` · ${document.error_message}` : ""}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <Badge variant={STATUS_VARIANTS[document.status] ?? "neutral"}>
                        {document.status}
                      </Badge>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        disabled={reindex.isPending}
                        onClick={() => reindex.mutate(document.id)}
                        aria-label={`Переиндексировать ${document.title}`}
                        title="Переиндексировать"
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        disabled={deleteDocument.isPending}
                        onClick={() => deleteDocument.mutate(document.id)}
                        aria-label={`Удалить документ ${document.title}`}
                        title="Удалить из базы знаний"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        {/* Библиотека ранее загруженных файлов */}
        {selectedBase && libraryOpen ? (
          <Card>
            <CardHeader>
              <CardTitle>Ранее загруженные документы</CardTitle>
            </CardHeader>
            <CardContent>
              <p className="mb-3 text-12 text-muted-foreground">
                Файл уже в хранилище — в эту базу знаний он добавляется ссылкой,
                загружать его повторно не нужно. В списке только документы баз
                знаний: аватарки агентов и вложения переписки сюда не попадают.
              </p>

              {library.isLoading ? (
                <Skeleton className="h-24" />
              ) : (library.data ?? []).length === 0 ? (
                <p className="py-8 text-center text-14 text-muted-foreground">
                  Подходящих файлов нет: переиспользовать можно только документы,
                  ранее загруженные в базу знаний того же владельца.
                </p>
              ) : (
                <ul className="max-h-[40vh] divide-y divide-border overflow-y-auto pr-1">
                  {(library.data ?? []).map((file) => (
                    <li key={file.id} className="flex items-center justify-between gap-3 py-3">
                      <div className="min-w-0">
                        <p className="truncate text-14 text-foreground">{file.filename}</p>
                        <p className="text-12 text-muted-foreground">
                          {formatBytes(file.size_bytes)} · {formatRelative(file.created_at)}
                        </p>
                      </div>
                      {file.is_attached ? (
                        <span className="shrink-0 text-12 text-muted-foreground">
                          уже в базе
                        </span>
                      ) : (
                        <Button
                          size="sm"
                          variant="outline"
                          className="shrink-0"
                          disabled={attachFile.isPending}
                          onClick={() => attachFile.mutate(file.id)}
                        >
                          <Link2 className="h-3.5 w-3.5" />
                          Подключить
                        </Button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        ) : null}
      </div>

      {/* Удаление базы знаний необратимо — подтверждаем явно. */}
      <ConfirmDialog
        open={baseToDelete !== null}
        onOpenChange={(open) => !open && setBaseToDelete(null)}
        title={`Удалить базу знаний «${baseToDelete?.name ?? ""}»?`}
        description={`Будут удалены её документы (${baseToDelete?.document_count ?? 0}) и векторный индекс. Сами файлы останутся в хранилище — их можно подключить к другой базе.`}
        confirmLabel="Удалить базу"
        destructive
        pending={deleteBase.isPending}
        onConfirm={() => {
          if (baseToDelete) deleteBase.mutate(baseToDelete.id);
          setBaseToDelete(null);
        }}
      />
    </div>
  );
}
