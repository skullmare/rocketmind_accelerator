"use client";

/**
 * Пайплайн хода: что Alex писал, что вызывал и что делали вызванные агенты.
 *
 * Главное свойство — ничего не исчезает. Пайплайн одинаково выглядит во время
 * работы и после её завершения: карточки вызовов остаются на своих местах в
 * ленте, и любую из них можно раскрыть и посмотреть, чем всё закончилось.
 *
 * Раскрытые карточки не схлопываются, когда ход завершается: идентификаторы
 * узлов выводятся из `seq` события и совпадают у живого пайплайна и у
 * сохранённого, поэтому React сохраняет состояние карточек при подмене
 * источника данных.
 *
 * Наружу показывается только то, что пришло в событиях: названия агентов и
 * инструментов, задачи, поисковые запросы, резюме и источники. Внутренних
 * рассуждений модели в потоке событий нет by design.
 */

import {
  AlertCircle,
  AlertTriangle,
  Check,
  ChevronRight,
  FileText,
  Globe,
  Library,
  ListChecks,
  Loader2,
  MinusCircle,
  Users,
  Wrench,
} from "lucide-react";
import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { ArtifactCard } from "@/components/chat/artifact-card";
import { PlanPanel } from "@/components/chat/plan-panel";
import { AgentAvatar } from "@/components/ui/agent-avatar";
import { toolLabel, toolSubtitle } from "@/lib/timeline";
import type { AgentNode, TimelineNode, ToolNode } from "@/lib/types";
import { cn, formatDuration } from "@/lib/utils";

const TOOL_ICONS: Record<string, typeof Globe> = {
  web_search: Globe,
  knowledge_search: Library,
  create_document: FileText,
  update_plan: ListChecks,
  run_workflow: Users,
};

export function Timeline({
  nodes,
  streaming = false,
}: {
  nodes: TimelineNode[];
  /** Ход ещё идёт — у последнего фрагмента текста показываем курсор. */
  streaming?: boolean;
}) {
  if (nodes.length === 0) return null;

  const lastTextIndex = findLastIndex(nodes, (node) => node.kind === "text");

  return (
    <div className="space-y-1">
      {nodes.map((node, index) => (
        <TimelineItem
          key={node.id}
          node={node}
          typing={streaming && index === lastTextIndex && index === nodes.length - 1}
        />
      ))}
    </div>
  );
}

function TimelineItem({ node, typing }: { node: TimelineNode; typing: boolean }) {
  switch (node.kind) {
    case "text":
      return (
        <div className="prose-chat py-1">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{node.text}</ReactMarkdown>
          {typing ? (
            <span className="ml-0.5 inline-block h-4 w-1.5 translate-y-0.5 animate-pulse bg-primary" />
          ) : null}
        </div>
      );

    case "tool":
      return (
        <Rail>
          <ToolRow tool={node} />
        </Rail>
      );

    case "agent":
      return (
        <Rail>
          <AgentRow agent={node} />
        </Rail>
      );

    case "plan":
      return <PlanPanel items={node.items} />;

    case "artifact":
      return (
        <div className="my-2">
          <ArtifactCard artifact={node.artifact} />
        </div>
      );

    case "error":
      return (
        <Rail>
          <div className="flex items-start gap-2 py-1.5 text-14 text-terracotta-fg-subtle">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            {node.message}
          </div>
        </Rail>
      );
  }
}

/** Вертикальная направляющая: показывает, что действие принадлежит ходу. */
function Rail({ children }: { children: React.ReactNode }) {
  return (
    <div className="border-l border-border pl-3.5">{children}</div>
  );
}

// --- Вызов инструмента ------------------------------------------------------

function ToolRow({ tool }: { tool: ToolNode }) {
  const [expanded, setExpanded] = useState(false);
  const Icon = TOOL_ICONS[tool.tool_key] ?? Wrench;
  const subtitle = toolSubtitle(tool);
  const details = Boolean(tool.summary || tool.sources.length > 0);

  return (
    <div className="py-0.5">
      <button
        type="button"
        onClick={() => setExpanded((value) => !value)}
        disabled={!details}
        className={cn(
          "flex w-full items-center gap-2 rounded-sm px-1.5 py-1 text-left text-14 transition-colors duration-fast ease-standard",
          details && "hover:bg-rm-gray-1",
        )}
      >
        <Icon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <span className="shrink-0 font-medium text-foreground">
          {toolLabel(tool)}
        </span>
        {subtitle ? (
          <span className="min-w-0 flex-1 truncate text-muted-foreground">
            {subtitle}
          </span>
        ) : (
          <span className="flex-1" />
        )}
        {tool.duration_seconds ? (
          <span className="shrink-0 font-caption text-12 text-muted-foreground">
            {formatDuration(tool.duration_seconds)}
          </span>
        ) : null}
        <ToolStatusIcon status={tool.status} />
        {details ? (
          <ChevronRight
            className={cn(
              "h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform duration-fast ease-standard",
              expanded && "rotate-90",
            )}
          />
        ) : null}
      </button>

      {expanded ? (
        <div className="ml-7 mt-1 space-y-2 border-l border-border pl-3">
          {tool.summary ? (
            <p className="text-14 text-muted-foreground">{tool.summary}</p>
          ) : null}
          {tool.sources.length > 0 ? (
            <ul className="space-y-1">
              {tool.sources.map((source) => (
                <li key={source.url} className="truncate text-12">
                  <a
                    href={source.url}
                    target="_blank"
                    rel="noopener noreferrer nofollow"
                    className="text-muted-foreground underline decoration-rm-gray-4 underline-offset-2 transition-colors duration-fast ease-standard hover:text-foreground"
                  >
                    {source.title || source.url}
                  </a>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

// --- Работа вызванного агента -----------------------------------------------

function AgentRow({ agent }: { agent: AgentNode }) {
  // Работающий агент раскрыт: видно, чем он занят и какие инструменты вызывает.
  // Завершённый — свёрнут, но открывается одним кликом.
  const [expanded, setExpanded] = useState(agent.status === "running");
  const running = agent.status === "running";

  return (
    <div className="my-1.5 overflow-hidden rounded-lg border border-border bg-rm-gray-1">
      <button
        type="button"
        onClick={() => setExpanded((value) => !value)}
        className="flex w-full items-start gap-2.5 px-3 py-2.5 text-left transition-colors duration-fast ease-standard hover:bg-rm-gray-2"
      >
        <AgentAvatar
          name={agent.agent_name}
          avatarUrl={agent.avatar_url}
          thinking={running}
          size="sm"
        />

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-14 font-medium text-foreground">
              {agent.agent_name}
            </span>
            <AgentStatusIcon status={agent.status} />
            {agent.duration_seconds ? (
              <span className="font-caption text-12 text-muted-foreground">
                {formatDuration(agent.duration_seconds)}
              </span>
            ) : null}
            {!expanded && agent.children.length > 0 ? (
              <span className="text-12 text-muted-foreground">
                {agent.children.length} {plural(agent.children.length)}
              </span>
            ) : null}
          </div>
          <p className="mt-0.5 line-clamp-2 text-14 text-muted-foreground">
            {agent.progress || agent.summary || agent.objective}
          </p>
        </div>

        <ChevronRight
          className={cn(
            "mt-1 h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-fast ease-standard",
            expanded && "rotate-90",
          )}
        />
      </button>

      {expanded ? (
        <div className="space-y-2 border-t border-border px-3 py-2.5">
          {agent.objective ? (
            <p className="text-14 text-muted-foreground">
              <span className="font-medium text-foreground">Задача: </span>
              {agent.objective}
            </p>
          ) : null}

          {agent.children.length > 0 ? (
            <div className="border-l border-border pl-2.5">
              {agent.children.map((tool) => (
                <ToolRow key={tool.id} tool={tool} />
              ))}
            </div>
          ) : null}

          {agent.summary ? (
            <p className="text-14 text-foreground">{agent.summary}</p>
          ) : null}

          {agent.highlights.length > 0 ? (
            <ul className="space-y-1">
              {agent.highlights.map((item) => (
                <li
                  key={item}
                  className="flex items-start gap-2 text-14 text-muted-foreground"
                >
                  <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-primary" />
                  {item}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

// --- Состояния --------------------------------------------------------------

function ToolStatusIcon({ status }: { status: ToolNode["status"] }) {
  const className = "h-3.5 w-3.5 shrink-0";
  if (status === "running")
    return <Loader2 className={cn(className, "animate-spin text-yellow-fg-subtle")} />;
  if (status === "ok") return <Check className={cn(className, "text-green-fg-subtle")} />;
  if (status === "interrupted")
    return <MinusCircle className={cn(className, "text-muted-foreground")} />;
  return <AlertCircle className={cn(className, "text-destructive")} />;
}

function AgentStatusIcon({ status }: { status: AgentNode["status"] }) {
  const className = "h-3.5 w-3.5 shrink-0";
  if (status === "running")
    return <Loader2 className={cn(className, "animate-spin text-yellow-fg-subtle")} />;
  if (status === "completed") return <Check className={cn(className, "text-green-fg-subtle")} />;
  if (status === "skipped" || status === "interrupted")
    return <MinusCircle className={cn(className, "text-muted-foreground")} />;
  return <AlertCircle className={cn(className, "text-destructive")} />;
}

function plural(count: number): string {
  const tail = count % 10;
  const teen = count % 100 >= 11 && count % 100 <= 14;
  if (!teen && tail === 1) return "инструмент";
  if (!teen && tail >= 2 && tail <= 4) return "инструмента";
  return "инструментов";
}

function findLastIndex<T>(items: T[], predicate: (item: T) => boolean): number {
  for (let index = items.length - 1; index >= 0; index -= 1) {
    const item = items[index];
    if (item !== undefined && predicate(item)) return index;
  }
  return -1;
}
