"use client";

/**
 * Поле ввода сообщения с прикреплением файлов.
 *
 * Поведение как в рабочих чат-инструментах: Enter отправляет, Shift+Enter —
 * перенос строки, высота растёт под текст, файлы можно перетащить в окно.
 */

import { ArrowUp, Loader2, Paperclip, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";
import type { StoredFile } from "@/lib/types";
import { cn, formatBytes } from "@/lib/utils";

const MAX_HEIGHT_PX = 220;

export function Composer({
  companyId,
  projectId,
  disabled,
  onSend,
  onError,
}: {
  companyId: string;
  projectId: string;
  disabled: boolean;
  onSend: (content: string, attachmentIds: string[]) => Promise<void>;
  onError: (message: string) => void;
}) {
  const [value, setValue] = useState("");
  const [attachments, setAttachments] = useState<StoredFile[]>([]);
  const [uploading, setUploading] = useState(false);
  const [sending, setSending] = useState(false);
  const [dragging, setDragging] = useState(false);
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
        setAttachments((current) => [...current, ...uploaded].slice(0, 10));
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

      <div className="flex items-end gap-2">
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
          aria-label="Прикрепить файл"
        >
          {uploading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Paperclip className="h-4 w-4" />
          )}
        </Button>

        <textarea
          ref={textareaRef}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={handleKeyDown}
          rows={1}
          disabled={disabled}
          placeholder={
            disabled
              ? "Alex работает над предыдущим сообщением…"
              : "Опишите задачу, цель или проблему. Файлы можно перетащить сюда."
          }
          className="max-h-[220px] flex-1 resize-none bg-transparent py-2 text-16 leading-body outline-none placeholder:text-muted-foreground disabled:opacity-40"
        />

        <Button size="icon-sm" onClick={submit} disabled={!canSend} aria-label="Отправить">
          {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowUp className="h-4 w-4" />}
        </Button>
      </div>

      <p className="px-2 pb-1 pt-1.5 font-caption text-10 text-muted-foreground">
        Enter — отправить, Shift+Enter — новая строка
      </p>
    </div>
  );
}
