"use client";

/**
 * Экран проекта — чат с Alex.
 *
 * Состояние собирается из двух источников:
 *   * история диалога — обычные HTTP-запросы (React Query);
 *   * текущий ход — поток SSE, который наполняет ответ Alex, план работы,
 *     активность агентов и артефакты в реальном времени.
 *
 * При перезагрузке страницы во время работы Alex экран восстанавливается:
 * `activeRun` возвращает незавершённый ход, и подписка открывается заново
 * с догоном пропущенных событий.
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, MessageSquare, Sparkles } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { AgentActivityPanel } from "@/components/chat/agent-activity-panel";
import { Composer } from "@/components/chat/composer";
import { MessageItem } from "@/components/chat/message-item";
import { PlanPanel } from "@/components/chat/plan-panel";
import { StatusLine } from "@/components/chat/status-line";
import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useRunStream } from "@/hooks/use-run-stream";
import { api } from "@/lib/api";
import type { Message } from "@/lib/types";
import { formatCost } from "@/lib/utils";

const SUGGESTIONS = [
  "Проанализируй рынок и конкурентов в моей нише",
  "Помоги проверить бизнес-идею и посчитать юнит-экономику",
  "Собери план запуска MVP на ближайшие 3 месяца",
  "Составь маркетинговую стратегию с бюджетом",
];

export default function ProjectChatPage() {
  const params = useParams<{ projectId: string }>();
  const projectId = params.projectId;
  const queryClient = useQueryClient();

  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const pinnedToBottom = useRef(true);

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

  // Когда ход завершился — перечитываем историю, чтобы получить
  // финальное сообщение со всеми артефактами и метаданными.
  useEffect(() => {
    if (!activeRunId) return;
    if (["completed", "failed", "cancelled"].includes(stream.status)) {
      const timer = setTimeout(() => {
        void queryClient.invalidateQueries({ queryKey: ["messages", projectId] });
        void queryClient.invalidateQueries({ queryKey: ["projects"] });
        setActiveRunId(null);
      }, 400);
      return () => clearTimeout(timer);
    }
  }, [stream.status, activeRunId, projectId, queryClient]);

  // Автопрокрутка вниз, пока пользователь сам не отлистал вверх.
  useEffect(() => {
    if (pinnedToBottom.current) {
      bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages.data, stream.content, stream.agents, stream.plan]);

  const handleScroll = useCallback(() => {
    const element = scrollRef.current;
    if (!element) return;
    const distance = element.scrollHeight - element.scrollTop - element.clientHeight;
    pinnedToBottom.current = distance < 120;
  }, []);

  const sendMessage = useCallback(
    async (content: string, attachmentIds: string[]) => {
      const { run_id } = await api.chat.send(projectId, content, attachmentIds);
      pinnedToBottom.current = true;
      await queryClient.invalidateQueries({ queryKey: ["messages", projectId] });
      setActiveRunId(run_id);
    },
    [projectId, queryClient],
  );

  const isWorking = Boolean(activeRunId) && !["completed", "failed", "cancelled"].includes(stream.status);

  // Пока идёт ход, placeholder-сообщение Alex наполняется из потока.
  const renderedMessages: Message[] = useMemo(() => {
    const history = messages.data ?? [];
    if (!isWorking || !stream.messageId) return history;

    const alreadyPresent = history.some((message) => message.id === stream.messageId);
    if (alreadyPresent) return history;

    return [
      ...history,
      {
        id: stream.messageId,
        role: "assistant",
        content: stream.content,
        status: "streaming",
        position: Number.MAX_SAFE_INTEGER,
        attachments: [],
        artifacts: stream.artifacts,
        meta: {},
        run_id: activeRunId,
        created_at: new Date().toISOString(),
      },
    ];
  }, [messages.data, isWorking, stream.messageId, stream.content, stream.artifacts, activeRunId]);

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
      <header className="flex items-center justify-between border-b border-ink-200 px-6 py-3 dark:border-ink-800">
        <div className="min-w-0">
          <h1 className="truncate font-semibold text-ink-900 dark:text-white">
            {project.data?.name}
          </h1>
          {project.data?.goal ? (
            <p className="truncate text-xs text-ink-500">{project.data.goal}</p>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {isWorking ? (
            <Badge variant="brand">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand-700" />
              Alex работает
            </Badge>
          ) : null}
          {stream.costUsd > 0 ? (
            <span className="text-xs text-ink-400">{formatCost(stream.costUsd)}</span>
          ) : null}
        </div>
      </header>

      {/* Лента диалога */}
      <div ref={scrollRef} onScroll={handleScroll} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl px-6 py-4">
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
                      className="flex items-center gap-2.5 rounded-xl border border-ink-200 px-4 py-3 text-left text-sm transition-colors hover:border-brand hover:bg-brand-50/50 dark:border-ink-800 dark:hover:bg-brand-900/10"
                    >
                      <Sparkles className="h-4 w-4 shrink-0 text-brand-600" />
                      {suggestion}
                    </button>
                  ))}
                </div>
              }
            />
          ) : (
            <>
              {renderedMessages.map((message) => (
                <div key={message.id}>
                  <MessageItem
                    message={message}
                    streamingContent={
                      message.id === stream.messageId && isWorking ? stream.content : undefined
                    }
                  />

                  {/* Процесс работы показывается под текущим ответом Alex. */}
                  {message.id === stream.messageId && isWorking ? (
                    <div className="ml-12">
                      <PlanPanel items={stream.plan} />
                      <AgentActivityPanel agents={stream.agents} />
                    </div>
                  ) : null}
                </div>
              ))}

              {isWorking && !stream.content ? (
                <div className="ml-1">
                  <PlanPanel items={stream.plan} />
                  <AgentActivityPanel agents={stream.agents} />
                  <StatusLine text={stream.statusLine} onCancel={() => void stream.cancel()} />
                </div>
              ) : null}

              {isWorking && stream.content ? (
                <div className="ml-12">
                  <StatusLine text={stream.statusLine} onCancel={() => void stream.cancel()} />
                </div>
              ) : null}
            </>
          )}

          {stream.error ? (
            <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-900/50 dark:bg-amber-900/20 dark:text-amber-200">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              {stream.error}
            </div>
          ) : null}

          <div ref={bottomRef} className="h-2" />
        </div>
      </div>

      {/* Ввод */}
      <div className="border-t border-ink-200 px-6 py-4 dark:border-ink-800">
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
