"use client";

/** Одна реплика диалога: пользователя или Alex. */

import { AlertTriangle, Paperclip, User as UserIcon } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { ArtifactCard } from "@/components/chat/artifact-card";
import { Timeline } from "@/components/chat/timeline";
import { AgentAvatar } from "@/components/ui/agent-avatar";
import { Badge } from "@/components/ui/badge";
import type { Message, TimelineNode } from "@/lib/types";
import { cn, formatCost, formatRelative } from "@/lib/utils";

export function MessageItem({
  message,
  timeline,
  streaming = false,
}: {
  message: Message;
  /**
   * Пайплайн хода. Для завершённых ходов приходит вместе с сообщением, для
   * текущего — собирается из потока событий.
   */
  timeline?: TimelineNode[];
  streaming?: boolean;
}) {
  if (message.role === "user") {
    return <UserMessage message={message} />;
  }
  return <AssistantMessage message={message} timeline={timeline} streaming={streaming} />;
}

function UserMessage({ message }: { message: Message }) {
  return (
    <div className="flex justify-end gap-3 py-3 animate-fade-in">
      <div className="max-w-[75%]">
        <div className="rounded-lg rounded-tr-sm bg-secondary px-4 py-2.5 text-16 leading-body text-secondary-foreground">
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        </div>

        {message.attachments.length > 0 ? (
          <div className="mt-2 flex flex-wrap justify-end gap-1.5">
            {message.attachments.map((attachment) => (
              <Badge key={attachment.file_id} variant="neutral" size="sm">
                <Paperclip className="h-3 w-3" />
                {attachment.filename}
              </Badge>
            ))}
          </div>
        ) : null}

        <p className="mt-1 text-right font-caption text-12 text-muted-foreground">
          {formatRelative(message.created_at)}
        </p>
      </div>

      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-border bg-rm-gray-1 text-muted-foreground">
        <UserIcon className="h-4 w-4" />
      </div>
    </div>
  );
}

function AssistantMessage({
  message,
  timeline,
  streaming,
}: {
  message: Message;
  timeline?: TimelineNode[];
  streaming: boolean;
}) {
  const nodes = timeline?.length ? timeline : message.timeline;
  const failed = message.status === "failed";
  // Артефакты и текст ответа входят в пайплайн. Плоское содержимое остаётся
  // запасным путём: для сообщений без пайплайна и для сообщений об ошибке.
  const hasPipeline = nodes.length > 0;

  return (
    <div className="flex gap-3 py-3 animate-fade-in">
      <AgentAvatar name="Alex" thinking={streaming} accentColor="#ffcc00" />

      <div className="min-w-0 flex-1">
        <div className="mb-1 flex items-center gap-2">
          <span className="h5 text-foreground">Alex</span>
          {message.meta.agents_used && message.meta.agents_used.length > 0 ? (
            <Badge variant="violet-subtle" size="sm">
              {message.meta.agents_used.length} агент
              {message.meta.agents_used.length > 1 ? "ов" : ""}
            </Badge>
          ) : null}
          {message.meta.cost_usd ? (
            <span className="font-caption text-12 text-muted-foreground">
              {formatCost(message.meta.cost_usd)}
            </span>
          ) : null}
        </div>

        {hasPipeline ? <Timeline nodes={nodes} streaming={streaming} /> : null}

        {failed ? (
          <div className="mt-2 flex items-start gap-2 rounded-lg border border-red-700 bg-red-900 p-3 text-14 text-red-fg-subtle">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{message.content || "Не удалось получить ответ."}</span>
          </div>
        ) : null}

        {!hasPipeline && !failed ? (
          <div className={cn("prose-chat", streaming && "after:animate-pulse")}>
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
            {streaming ? (
              <span className="ml-0.5 inline-block h-4 w-1.5 translate-y-0.5 animate-pulse bg-primary" />
            ) : null}
          </div>
        ) : null}

        {message.status === "cancelled" ? (
          <p className="mt-2 text-14 text-muted-foreground">Выполнение остановлено.</p>
        ) : null}

        {/* Документы показываются отдельно, только если пайплайна нет. */}
        {!hasPipeline && message.artifacts.length > 0 ? (
          <div className="mt-3 space-y-2">
            {message.artifacts.map((artifact) => (
              <ArtifactCard key={artifact.artifact_id} artifact={artifact} />
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}
