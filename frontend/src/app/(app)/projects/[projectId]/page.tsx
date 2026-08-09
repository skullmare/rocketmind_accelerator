"use client";

/**
 * Экран проекта — чат с Alex.
 *
 * Состояние собирается из двух источников:
 *   * история диалога — обычные HTTP-запросы (React Query);
 *   * текущий ход — поток SSE, из которого собирается пайплайн работы:
 *     текст Alex, вызовы инструментов и работа вызванных агентов.
 *
 * Пайплайн живёт внутри сообщения ассистента и никуда не исчезает после
 * завершения хода: сервер сохраняет его вместе с ответом, поэтому историю
 * можно пересматривать целиком — с раскрытием любого вызова.
 *
 * При перезагрузке страницы во время работы Alex экран восстанавливается:
 * `activeRun` возвращает незавершённый ход, и подписка открывается заново
 * с догоном пропущенных событий.
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowDown, MessageSquare, Sparkles } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { Composer } from "@/components/chat/composer";
import { MessageItem } from "@/components/chat/message-item";
import { StatusLine } from "@/components/chat/status-line";
import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useRunStream } from "@/hooks/use-run-stream";
import { useStickToBottom } from "@/hooks/use-stick-to-bottom";
import { api } from "@/lib/api";
import type { Message, TimelineNode } from "@/lib/types";
import { cn, formatCost } from "@/lib/utils";

const SUGGESTIONS = [
  "Проанализируй рынок и конкурентов в моей нише",
  "Помоги проверить бизнес-идею и посчитать юнит-экономику",
  "Собери план запуска MVP на ближайшие 3 месяца",
  "Составь маркетинговую стратегию с бюджетом",
];

const TERMINAL_STATUSES = ["completed", "failed", "cancelled"];

export default function ProjectChatPage() {
  const params = useParams<{ projectId: string }>();
  const projectId = params.projectId;
  const queryClient = useQueryClient();

  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const { containerRef, contentRef, pinned, ready, onScroll, jumpToBottom, scrollToBottom } =
    useStickToBottom();

  const project = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.projects.get(projectId),
  });

  const messages = useQuery({
    queryKey: ["messages", projectId],
    queryFn: () => api.chat.messages(projectId, { limit: 100 }),
  });

  // Ход мог остаться незавершённым после перезагрузки страницы.
  const activeRun = useQuery({
    queryKey: ["active-run", projectId],
    queryFn: () => api.projects.activeRun(projectId),
    refetchInterval: false,
  });

  // Ход, найденный на сервере, подхватывается один раз — иначе после
  // завершения хода он бы восстанавливался из устаревшего кэша запроса.
  const restoredRunId = activeRun.data?.run_id ?? null;
  const [restoredFrom, setRestoredFrom] = useState<string | null>(null);
  if (restoredRunId && restoredRunId !== restoredFrom) {
    setRestoredFrom(restoredRunId);
    setActiveRunId(restoredRunId);
  }

  const stream = useRunStream(activeRunId);
  const settled = TERMINAL_STATUSES.includes(stream.status);
  const isWorking = Boolean(activeRunId) && !settled;

  // Сохранённый ответ на этот ход, если история его уже вернула.
  const savedAnswer = (messages.data ?? []).find((message) => message.id === stream.messageId);

  // Ход отпускается только после того, как сервер отдал сохранённый пайплайн.
  // Сохранение происходит уже после события о завершении, и без этой проверки
  // пайплайн на мгновение исчезал бы с экрана.
  if (activeRunId && settled && savedAnswer && savedAnswer.timeline.length > 0) {
    setActiveRunId(null);
  }

  // Когда ход завершился — перечитываем историю, чтобы получить
  // финальное сообщение со всеми артефактами и метаданными.
  useEffect(() => {
    if (!activeRunId || !settled) return;
    const timer = setTimeout(() => {
      void queryClient.invalidateQueries({ queryKey: ["messages", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
    }, 500);
    return () => clearTimeout(timer);
  }, [settled, activeRunId, projectId, queryClient]);

  // Первый показ истории: сразу у последнего сообщения, без прокрутки на глазах.
  useLayoutEffect(() => {
    if (!messages.isLoading) jumpToBottom();
  }, [messages.isLoading, projectId, jumpToBottom]);

  const sendMessage = useCallback(
    async (content: string, attachmentIds: string[]) => {
      const { run_id } = await api.chat.send(projectId, content, attachmentIds);
      await queryClient.invalidateQueries({ queryKey: ["messages", projectId] });
      setActiveRunId(run_id);
      jumpToBottom();
    },
    [projectId, queryClient, jumpToBottom],
  );

  // Пока идёт ход, сообщение Alex наполняется из потока. Плейсхолдер нужен
  // только до того, как сервер отдаст сохранённое сообщение.
  const renderedMessages: Message[] = useMemo(() => {
    const history = messages.data ?? [];
    if (!isWorking || !stream.messageId) return history;
    if (history.some((message) => message.id === stream.messageId)) return history;

    return [
      ...history,
      {
        id: stream.messageId,
        role: "assistant",
        content: "",
        status: "streaming",
        position: Number.MAX_SAFE_INTEGER,
        attachments: [],
        artifacts: [],
        timeline: [],
        meta: {},
        run_id: activeRunId,
        created_at: new Date().toISOString(),
      },
    ];
  }, [messages.data, isWorking, stream.messageId, activeRunId]);

  /**
   * Пайплайн сообщения: пока сервер не отдал сохранённый — показываем
   * собранный из потока событий. Оба источника дают одинаковую структуру.
   */
  const pipelineFor = (message: Message): TimelineNode[] | undefined => {
    if (message.id !== stream.messageId || message.timeline.length > 0) return undefined;
    return stream.timeline;
  };

  if (project.isLoading) {
    return (
      <div className="mx-auto max-w-3xl space-y-4 p-8">
        <Skeleton className="h-7 w-56" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      {/* Шапка проекта */}
      <header className="flex items-center justify-between border-b border-border px-6 py-3">
        <div className="min-w-0">
          <h1 className="h5 truncate text-foreground">{project.data?.name}</h1>
          {project.data?.goal ? (
            <p className="truncate text-12 text-muted-foreground">{project.data.goal}</p>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {isWorking ? (
            <Badge variant="yellow-subtle">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />
              Alex работает
            </Badge>
          ) : null}
          {stream.costUsd > 0 ? (
            <span className="font-caption text-12 text-muted-foreground">
              {formatCost(stream.costUsd)}
            </span>
          ) : null}
        </div>
      </header>

      {/* Лента диалога */}
      <div className="relative min-h-0 flex-1">
        <div
          ref={containerRef}
          onScroll={onScroll}
          className={cn(
            "h-full overflow-y-auto transition-opacity",
            // Пока позиция не установлена, лента скрыта: иначе на долю секунды
            // видно её верх и последующий прыжок вниз. Скелетон загрузки
            // прятать не нужно — прокручивать в нём нечего.
            ready || messages.isLoading ? "opacity-100" : "opacity-0",
          )}
          // Браузерная «якорная» прокрутка мешает: она пытается удерживать
          // позицию сама и конфликтует с нашим удержанием низа.
          style={{ overflowAnchor: "none" }}
        >
          <div ref={contentRef} className="mx-auto max-w-3xl px-6 py-4">
            {messages.isLoading ? (
              <div className="space-y-4">
                <Skeleton className="h-16 w-2/3" />
                <Skeleton className="h-24 w-full" />
              </div>
            ) : renderedMessages.length === 0 ? (
              <EmptyState
                icon={MessageSquare}
                title="Начните разговор с Alex"
                description="Опишите задачу, проблему или цель своими словами. Alex разберётся и при необходимости подключит нужных специалистов."
                action={
                  <div className="grid w-full max-w-lg gap-2">
                    {SUGGESTIONS.map((suggestion) => (
                      <button
                        key={suggestion}
                        type="button"
                        onClick={() => void sendMessage(suggestion, [])}
                        className="flex items-center gap-2.5 rounded-lg border border-border bg-card px-4 py-3 text-left text-14 transition-colors duration-fast ease-standard hover:border-ring hover:bg-yellow-900"
                      >
                        <Sparkles className="h-4 w-4 shrink-0 text-yellow-fg-subtle" />
                        {suggestion}
                      </button>
                    ))}
                  </div>
                }
              />
            ) : (
              renderedMessages.map((message) => (
                <MessageItem
                  key={message.id}
                  message={message}
                  timeline={pipelineFor(message)}
                  streaming={message.id === stream.messageId && isWorking}
                />
              ))
            )}

            {/* Что система делает прямо сейчас + возможность остановить ход. */}
            {isWorking ? (
              <div className="ml-12">
                <StatusLine text={stream.statusLine} onCancel={() => void stream.cancel()} />
              </div>
            ) : null}

            {stream.error ? (
              <div className="mt-3 flex items-start gap-2 rounded-lg border border-terracotta-700 bg-terracotta-900 p-3 text-14 text-terracotta-fg-subtle">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                {stream.error}
              </div>
            ) : null}
          </div>
        </div>

        {/* Возврат к последнему сообщению, если пользователь отлистал вверх. */}
        {ready && !pinned ? (
          <button
            type="button"
            onClick={scrollToBottom}
            aria-label="К последнему сообщению"
            className="absolute bottom-4 left-1/2 flex h-10 w-10 -translate-x-1/2 items-center justify-center rounded-full border border-border bg-card text-muted-foreground transition-colors duration-fast ease-standard hover:border-rm-gray-4 hover:text-foreground"
          >
            <ArrowDown className="h-4 w-4" />
          </button>
        ) : null}
      </div>

      {/* Ввод */}
      <div className="border-t border-border px-6 py-4">
        <div className="mx-auto max-w-3xl">
          {project.data ? (
            <Composer
              companyId={project.data.company_id}
              projectId={projectId}
              disabled={isWorking}
              onSend={sendMessage}
              onError={(message) => toast.error(message)}
            />
          ) : null}
        </div>
      </div>
    </div>
  );
}
