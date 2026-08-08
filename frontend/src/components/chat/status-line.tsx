"use client";

/**
 * Строка текущего состояния системы.
 *
 * Показывает понятное описание этапа («Ищу в интернете: рынок EdTech»),
 * а не внутренние рассуждения модели — их поток событий не передаёт.
 */

import { Square } from "lucide-react";

import { AgentAvatar } from "@/components/ui/agent-avatar";
import { Button } from "@/components/ui/button";

export function StatusLine({
  text,
  onCancel,
}: {
  text: string;
  onCancel?: () => void;
}) {
  return (
    <div className="flex items-center gap-3 px-1 py-2 animate-fade-in">
      <AgentAvatar name="Alex" thinking size="sm" accentColor="#ffcc00" />
      <span className="flex-1 text-sm text-ink-500 dark:text-ink-400">
        {text || "Alex думает"}
        <span className="ml-1 inline-flex gap-0.5">
          <Dot delay="0ms" />
          <Dot delay="150ms" />
          <Dot delay="300ms" />
        </span>
      </span>
      {onCancel ? (
        <Button size="sm" variant="ghost" onClick={onCancel}>
          <Square className="h-3 w-3" />
          Остановить
        </Button>
      ) : null}
    </div>
  );
}

function Dot({ delay }: { delay: string }) {
  return (
    <span
      className="inline-block h-1 w-1 animate-bounce rounded-full bg-ink-400"
      style={{ animationDelay: delay }}
    />
  );
}
