"use client";

/**
 * Визуализация работы команды агентов внутри одного хода.
 *
 * Задача блока — сделать понятным то, что обычно скрыто: кого Alex привлёк,
 * что каждый агент делает прямо сейчас, какими инструментами пользуется и
 * чем закончил. Пользователь видит процесс, а не «крутилку».
 *
 * Показываются ТОЛЬКО безопасные события: названия агентов, задачи, поисковые
 * запросы и резюме результатов. Внутренние рассуждения модели сюда не
 * приходят — их не существует в потоке событий by design.
 */

import {
  AlertCircle,
  Check,
  ChevronDown,
  Globe,
  Library,
  Loader2,
  MinusCircle,
} from "lucide-react";
import { useState } from "react";

import { AgentAvatar } from "@/components/ui/agent-avatar";
import { Badge } from "@/components/ui/badge";
import type { AgentActivity, ToolActivity } from "@/lib/types";
import { cn, formatDuration } from "@/lib/utils";

const TOOL_ICONS: Record<string, typeof Globe> = {
  web_search: Globe,
  knowledge_search: Library,
};

export function AgentActivityPanel({ agents }: { agents: AgentActivity[] }) {
  if (agents.length === 0) return null;

  const running = agents.filter((agent) => agent.status === "running").length;

  return (
    <div className="my-3 overflow-hidden rounded-xl border border-ink-200 bg-ink-50/60 dark:border-ink-800 dark:bg-ink-900/50">
      <div className="flex items-center justify-between border-b border-ink-200 px-4 py-2.5 dark:border-ink-800">
        <span className="text-[13px] font-semibold text-ink-700 dark:text-ink-200">
          Команда за работой
        </span>
        <Badge variant={running > 0 ? "brand" : "neutral"}>
          {running > 0 ? `${running} в работе` : `${agents.length} готово`}
        </Badge>
      </div>

      <div className="divide-y divide-ink-200 dark:divide-ink-800">
        {agents.map((agent) => (
          <AgentRow key={agent.stepKey} agent={agent} />
        ))}
      </div>
    </div>
  );
}

function AgentRow({ agent }: { agent: AgentActivity }) {
  const [expanded, setExpanded] = useState(agent.status === "running");
  const isRunning = agent.status === "running";

  return (
    <div className="px-4 py-3">
      <button
        type="button"
        onClick={() => setExpanded((value) => !value)}
        className="flex w-full items-start gap-3 text-left"
      >
        <AgentAvatar name={agent.agentName} thinking={isRunning} size="sm" />

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-sm font-medium text-ink-900 dark:text-white">
              {agent.agentName}
            </span>
            <StatusIcon status={agent.status} />
            {agent.durationSeconds ? (
              <span className="text-xs text-ink-400">
                {formatDuration(agent.durationSeconds)}
              </span>
            ) : null}
          </div>
          <p className="mt-0.5 line-clamp-2 text-[13px] text-ink-500 dark:text-ink-400">
            {agent.summary ?? agent.objective}
          </p>
        </div>

        <ChevronDown
          className={cn(
            "mt-1 h-4 w-4 shrink-0 text-ink-400 transition-transform",
            expanded && "rotate-180",
          )}
        />
      </button>

      {expanded ? (
        <div className="ml-10 mt-3 space-y-2 animate-fade-in">
          <div className="rounded-lg bg-white p-3 text-[13px] text-ink-600 dark:bg-ink-950 dark:text-ink-300">
            <span className="font-medium text-ink-800 dark:text-ink-100">Задача: </span>
            {agent.objective}
          </div>
          {agent.tools.map((tool, index) => (
            <ToolRow key={`${tool.toolKey}-${index}`} tool={tool} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

function ToolRow({ tool }: { tool: ToolActivity }) {
  const Icon = TOOL_ICONS[tool.toolKey] ?? Globe;

  return (
    <div className="rounded-lg border border-ink-200 bg-white px-3 py-2 dark:border-ink-800 dark:bg-ink-950">
      <div className="flex items-center gap-2 text-[13px]">
        <Icon className="h-3.5 w-3.5 shrink-0 text-ink-400" />
        <span className="font-medium text-ink-700 dark:text-ink-200">{tool.toolName}</span>
        {tool.status === "running" ? (
          <Loader2 className="h-3 w-3 animate-spin text-brand-600" />
        ) : tool.status === "ok" ? (
          <Check className="h-3.5 w-3.5 text-success" />
        ) : (
          <AlertCircle className="h-3.5 w-3.5 text-danger" />
        )}
      </div>

      {tool.query ? (
        <p className="mt-1 truncate text-xs text-ink-500 dark:text-ink-400">«{tool.query}»</p>
      ) : null}

      {tool.sources && tool.sources.length > 0 ? (
        <ul className="mt-2 space-y-1">
          {tool.sources.slice(0, 4).map((source) => (
            <li key={source.url} className="truncate text-xs">
              <a
                href={source.url}
                target="_blank"
                rel="noopener noreferrer nofollow"
                className="text-ink-500 underline decoration-ink-300 underline-offset-2 hover:text-ink-800 dark:text-ink-400 dark:hover:text-ink-100"
              >
                {source.title}
              </a>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function StatusIcon({ status }: { status: AgentActivity["status"] }) {
  if (status === "running") return <Loader2 className="h-3.5 w-3.5 animate-spin text-brand-600" />;
  if (status === "completed") return <Check className="h-3.5 w-3.5 text-success" />;
  if (status === "skipped") return <MinusCircle className="h-3.5 w-3.5 text-ink-400" />;
  return <AlertCircle className="h-3.5 w-3.5 text-danger" />;
}
