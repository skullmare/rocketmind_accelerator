"use client";

/** Одна реплика диалога: пользователя или Alex. */

import { AlertTriangle, Paperclip, User as UserIcon } from "lucide-react";
import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { ArtifactCard } from "@/components/chat/artifact-card";
import { Timeline } from "@/components/chat/timeline";
import { AgentAvatar } from "@/components/ui/agent-avatar";
import { Badge } from "@/components/ui/badge";
import { ALEX_KEY, useAgentProfile } from "@/hooks/use-agent-profile";
import type { Artifact, Attachment, Message, TimelineNode } from "@/lib/types";
import { cn, formatCost, formatRelative } from "@/lib/utils";

/**
 * Оставляет по одной записи на идентификатор.
 *
 * Хранилище узнаёт повторную загрузку по контрольной сумме и отдаёт уже
 * существующий файл, поэтому в старых сообщениях один и тот же `file_id`
 * может встречаться дважды. React в таком списке ругается на неуникальный
 * ключ и вправе выбросить одну из карточек.
 */
function uniqueBy<T>(items: T[], key: (item: T) => string): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    const id = key(item);
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

/**
 * Реплика перерисовывается только когда меняется она сама.
 *
 * Во время потока дельты приходят по несколько раз в секунду, и без этого
 * каждая из них перерисовывала бы всю историю диалога — вместе с разметкой
 * markdown в каждом прошлом ответе. Мемоизация оставляет работу только
 * тому сообщению, которое сейчас пишется.
 */
export const MessageItem = memo(function MessageItem({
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
});

function UserMessage({ message }: { message: Message }) {
  // Файлы можно отправить без единого слова. Пузырь под пустой текст
  // рисовался чёрной полосой во всю ширину реплики — показываем только то,
  // что пользователь действительно отправил.
  const text = message.content.trim();
  const attachments = uniqueBy<Attachment>(message.attachments, (item) => item.file_id);

  return (
    <div className="flex justify-end gap-2 py-3 animate-fade-in sm:gap-3">
      {/* На узком экране реплика занимает почти всю ширину: обрезать её до
          трёх четвертей там значит гонять текст в колонку из двух слов. */}
      <div className="min-w-0 max-w-[85%] sm:max-w-[75%]">
        {text ? (
          <div className="rounded-lg rounded-tr-sm bg-secondary px-4 py-2.5 text-16 leading-body text-secondary-foreground">
            <p className="whitespace-pre-wrap break-words">{text}</p>
          </div>
        ) : null}

        {attachments.length > 0 ? (
          <div className={cn("flex flex-wrap justify-end gap-1.5", text && "mt-2")}>
            {attachments.map((attachment) => (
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

      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-border bg-rm-gray-1 text-muted-foreground sm:h-12 sm:w-12">
        <UserIcon className="h-5 w-5" />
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
  // Аватарка Alex живёт в каталоге агентов, а не в сообщении: платформа
  // меняет её в админке, и старые ответы не должны показывать старое лицо.
  const alex = useAgentProfile(ALEX_KEY);
  const nodes = timeline?.length ? timeline : message.timeline;
  const artifacts = uniqueBy<Artifact>(message.artifacts, (item) => item.artifact_id);
  const failed = message.status === "failed";
  // Артефакты и текст ответа входят в пайплайн. Плоское содержимое остаётся
  // запасным путём: для сообщений без пайплайна и для сообщений об ошибке.
  const hasPipeline = nodes.length > 0;

  return (
    <div className="flex gap-3 py-3 animate-fade-in">
      <AgentAvatar
        name={alex?.name ?? "Alex"}
        avatarUrl={alex?.avatar_url}
        thinkingUrl={alex?.avatar_thinking_url}
        thinking={streaming}
        accentColor={alex?.accent_color ?? "#ffcc00"}
      />

      <div className="min-w-0 flex-1">
        <div className="mb-1 flex items-center gap-2">
          <span className="h5 text-foreground">{alex?.name ?? "Alex"}</span>
          {message.meta.agents_used && message.meta.agents_used.length > 0 ? (
            <Badge variant="violet-subtle" size="sm">
              {message.meta.agents_used.length} агент
              {message.meta.agents_used.length > 1 ? "ов" : ""}
            </Badge>
          ) : null}
          {message.meta.cost_rub ? (
            <span className="font-caption text-12 text-muted-foreground">
              {formatCost(message.meta.cost_rub)}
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
        {!hasPipeline && artifacts.length > 0 ? (
          <div className="mt-3 space-y-2">
            {artifacts.map((artifact) => (
              <ArtifactCard key={artifact.artifact_id} artifact={artifact} />
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}
