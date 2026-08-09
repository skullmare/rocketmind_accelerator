"use client";

/**
 * Поле ввода сообщения с прикреплением файлов.
 *
 * Поведение как в рабочих чат-инструментах: Enter отправляет, Shift+Enter —
 * перенос строки, высота растёт под текст, файлы можно перетащить в окно.
 *
 * Кроме загрузки с компьютера, файл можно взять из уже загруженных файлов
 * компании: один и тот же прайс или отчёт нужен в разных проектах, и
 * загружать его заново — лишняя работа и лишняя копия в хранилище. Список
 * ограничен текущей компанией: файлы одной компании невидимы другой.
 */

import { ArrowUp, FolderOpen, Loader2, Paperclip, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { useMediaQuery } from "@/hooks/use-media-query";
import { api, ApiError } from "@/lib/api";
import type { StoredFile } from "@/lib/types";
import { cn, formatBytes, formatRelative } from "@/lib/utils";

const MAX_HEIGHT_PX = 220;
const MAX_ATTACHMENTS = 10;

/** Добавляет файлы к вложениям, пропуская уже прикреплённые и повторы внутри партии. */
function mergeAttachments(current: StoredFile[], added: StoredFile[]): StoredFile[] {
  const known = new Set(current.map((file) => file.id));
  const merged = [...current];

  for (const file of added) {
    if (known.has(file.id)) continue;
    known.add(file.id);
    merged.push(file);
  }
  return merged.slice(0, MAX_ATTACHMENTS);
}

export function Composer({
  companyId,
  projectId,
  disabled,
  initialValue = "",
  onSend,
  onError,
}: {
  companyId: string;
  projectId: string;
  disabled: boolean;
  /** Черновик, перенесённый из другого экрана. Подставляется при монтировании. */
  initialValue?: string;
  onSend: (content: string, attachmentIds: string[]) => Promise<void>;
  onError: (message: string) => void;
}) {
  const [value, setValue] = useState(initialValue);
  const wide = useMediaQuery("(min-width: 640px)");

  const [attachments, setAttachments] = useState<StoredFile[]>([]);
  const [uploading, setUploading] = useState(false);
  const [sending, setSending] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [library, setLibrary] = useState<StoredFile[] | null>(null);
  const [libraryLoading, setLibraryLoading] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Поле растёт под содержимое до предела, дальше появляется прокрутка.
  useEffect(() => {
    const element = textareaRef.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, MAX_HEIGHT_PX)}px`;
  }, [value]);

  const uploadFiles = useCallback(
    async (files: FileList | File[]) => {
      setUploading(true);
      try {
        const uploaded: StoredFile[] = [];
        for (const file of Array.from(files)) {
          uploaded.push(await api.files.upload(companyId, file, projectId));
        }
        // Один и тот же файл — одно вложение. Хранилище узнаёт повторную
        // загрузку по контрольной сумме и возвращает уже существующую
        // запись, поэтому две одинаковые картинки приходят с одним и тем
        // же id: без этой проверки в списке появлялись бы две карточки
        // одного файла.
        setAttachments((current) => mergeAttachments(current, uploaded));
      } catch (error) {
        onError(
          error instanceof ApiError ? error.message : "Не удалось загрузить файл",
        );
      } finally {
        setUploading(false);
      }
    },
    [companyId, projectId, onError],
  );

  /** Открывает список файлов компании; он перечитывается при каждом открытии. */
  const openLibrary = useCallback(async () => {
    setLibraryOpen(true);
    setLibraryLoading(true);
    try {
      setLibrary(await api.files.listForCompany(companyId));
    } catch (error) {
      setLibraryOpen(false);
      onError(
        error instanceof ApiError ? error.message : "Не удалось получить список файлов",
      );
    } finally {
      setLibraryLoading(false);
    }
  }, [companyId, onError]);

  const attachExisting = (file: StoredFile) => {
    setAttachments((current) => mergeAttachments(current, [file]));
    setLibraryOpen(false);
  };

  const submit = async () => {
    const content = value.trim();
    if ((!content && attachments.length === 0) || disabled || sending) return;

    setSending(true);
    try {
      await onSend(content, attachments.map((file) => file.id));
      setValue("");
      setAttachments([]);
    } catch (error) {
      onError(error instanceof ApiError ? error.message : "Не удалось отправить сообщение");
    } finally {
      setSending(false);
    }
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  };

  const canSend = (value.trim().length > 0 || attachments.length > 0) && !disabled && !sending;

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        if (event.dataTransfer.files.length > 0) void uploadFiles(event.dataTransfer.files);
      }}
      className={cn(
        "rounded-lg border bg-card p-2 transition-colors duration-fast ease-standard",
        dragging ? "border-ring bg-yellow-900" : "border-border",
      )}
    >
      {libraryOpen ? (
        <div className="mb-2 rounded-sm border border-border bg-rm-gray-1">
          <div className="flex items-center justify-between border-b border-border px-3 py-2">
            <span className="font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
              Файлы компании
            </span>
            <button
              type="button"
              onClick={() => setLibraryOpen(false)}
              className="rounded-sm p-0.5 text-muted-foreground transition-colors duration-fast ease-standard hover:text-foreground"
              aria-label="Закрыть список файлов"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          {libraryLoading ? (
            <p className="px-3 py-4 text-14 text-muted-foreground">Загружаем список…</p>
          ) : (library ?? []).length === 0 ? (
            <p className="px-3 py-4 text-14 text-muted-foreground">
              В компании ещё нет загруженных файлов.
            </p>
          ) : (
            <ul className="max-h-56 divide-y divide-border overflow-y-auto">
              {(library ?? []).map((file) => {
                const already = attachments.some((item) => item.id === file.id);
                return (
                  <li key={file.id}>
                    <button
                      type="button"
                      disabled={already}
                      onClick={() => attachExisting(file)}
                      className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-14 transition-colors duration-fast ease-standard hover:bg-rm-gray-2 disabled:opacity-40"
                    >
                      <span className="min-w-0 truncate">{file.filename}</span>
                      <span className="shrink-0 text-12 text-muted-foreground">
                        {already
                          ? "уже прикреплён"
                          : `${formatBytes(file.size_bytes)} · ${formatRelative(file.created_at)}`}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      ) : null}

      {attachments.length > 0 ? (
        <div className="mb-2 flex flex-wrap gap-2 px-1">
          {attachments.map((file) => (
            <div
              key={file.id}
              className="flex items-center gap-2 rounded-sm border border-border bg-rm-gray-1 py-1 pl-2.5 pr-1 text-12"
            >
              <span className="max-w-[180px] truncate">{file.filename}</span>
              <span className="text-muted-foreground">{formatBytes(file.size_bytes)}</span>
              <button
                type="button"
                onClick={() =>
                  setAttachments((current) => current.filter((item) => item.id !== file.id))
                }
                className="rounded-sm p-0.5 text-muted-foreground transition-colors duration-fast ease-standard hover:bg-rm-gray-2 hover:text-foreground"
                aria-label={`Убрать ${file.filename}`}
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          ))}
        </div>
      ) : null}

      <div className="flex items-end gap-1 sm:gap-2">
        <input
          ref={fileInputRef}
          type="file"
          multiple
          className="hidden"
          accept=".pdf,.docx,.xlsx,.pptx,.csv,.txt,.md,.json,.png,.jpg,.jpeg,.webp"
          onChange={(event) => {
            if (event.target.files?.length) void uploadFiles(event.target.files);
            event.target.value = "";
          }}
        />

        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => fileInputRef.current?.click()}
          disabled={uploading || disabled}
          aria-label="Загрузить файл с компьютера"
          title="Загрузить файл"
        >
          {uploading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Paperclip className="h-4 w-4" />
          )}
        </Button>

        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => void openLibrary()}
          disabled={uploading || disabled}
          aria-label="Выбрать из файлов компании"
          title="Файлы компании"
        >
          <FolderOpen className="h-4 w-4" />
        </Button>

        <textarea
          ref={textareaRef}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={handleKeyDown}
          rows={1}
          disabled={disabled}
          // Подсказка про перетаскивание — только на широком экране: на
          // телефоне перетаскивать нечем, а длинный плейсхолдер разворачивает
          // поле ввода на три строки ещё до первого символа.
          placeholder={
            disabled
              ? "Alex работает над предыдущим сообщением…"
              : wide
                ? "Опишите задачу, цель или проблему. Файлы можно перетащить сюда."
                : "Опишите задачу"
          }
          className="max-h-[220px] min-w-0 flex-1 resize-none bg-transparent py-2 text-16 leading-body outline-none placeholder:text-muted-foreground disabled:opacity-40"
        />

        <Button size="icon-sm" onClick={submit} disabled={!canSend} aria-label="Отправить">
          {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowUp className="h-4 w-4" />}
        </Button>
      </div>

      {/* Подсказка про клавиши — только там, где есть клавиатура. */}
      <p className="hidden px-2 pb-1 pt-1.5 font-caption text-10 text-muted-foreground sm:block">
        Enter — отправить, Shift+Enter — новая строка
      </p>
    </div>
  );
}
