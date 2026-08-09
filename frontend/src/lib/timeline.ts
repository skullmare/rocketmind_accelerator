/**
 * Свёртка потока событий в пайплайн хода.
 *
 * Пользователь видит не ленту фактов, а структуру работы: что Alex написал,
 * что вызвал, что делали вызванные агенты и какими инструментами они
 * пользовались — в том порядке, в котором это происходило.
 *
 *     текст Alex
 *       ├ инструмент web_search              ✓
 *       ├ агент «Аналитик рынка»             ✓
 *       │    └ инструмент knowledge_search   ✓
 *     текст Alex
 *       ├ агент «Финансист»                  ⋯
 *       └ агент «Маркетолог»                 ⋯
 *
 * Те же правила реализованы на сервере (`backend/app/ai/events/timeline.py`):
 * во время хода пайплайн строится здесь, а после завершения приходит готовым
 * в сообщении. Обе свёртки обязаны давать одинаковый результат на одинаковых
 * событиях, поэтому правки вносятся в оба файла разом.
 *
 * Свёртка чистая и идемпотентная: состояние — только массив узлов, повторные
 * события отбрасываются по `seq`. Это делает поток устойчивым к обрывам связи,
 * после которых часть событий приходит второй раз.
 */

import type {
  AgentNode,
  PlanItem,
  RunEvent,
  TimelineNode,
  ToolNode,
} from "@/lib/types";

/** Аккумулятор свёртки: узлы плюс служебные индексы для быстрого поиска. */
export interface TimelineState {
  nodes: TimelineNode[];
  lastSeq: number;
}

export const EMPTY_TIMELINE: TimelineState = { nodes: [], lastSeq: 0 };

/** Применяет событие к пайплайну и возвращает новое состояние. */
export function applyEvent(state: TimelineState, event: RunEvent): TimelineState {
  if (event.seq && event.seq <= state.lastSeq) return state;

  const nodes = reduceNodes(state.nodes, event);
  if (nodes === state.nodes && event.seq === state.lastSeq) return state;
  return { nodes, lastSeq: event.seq || state.lastSeq };
}

function reduceNodes(nodes: TimelineNode[], event: RunEvent): TimelineNode[] {
  const id = `e${event.seq}`;

  switch (event.type) {
    case "message_delta": {
      const text = str(event, "text");
      if (!text) return nodes;
      const tail = nodes[nodes.length - 1];
      // Текст приклеивается к последнему фрагменту; новый начинается только
      // после вызова инструмента или агента.
      if (tail?.kind === "text") {
        return replaceLast(nodes, { ...tail, text: tail.text + text });
      }
      return [...nodes, { kind: "text", id, text }];
    }

    case "tool_started": {
      const node: ToolNode = {
        kind: "tool",
        id,
        call_id: str(event, "call_id"),
        tool_key: str(event, "tool_key"),
        tool_name: str(event, "tool_name") || str(event, "tool_key"),
        status: "running",
        input: (event.payload.display_input as ToolNode["input"]) ?? {},
        summary: "",
        sources: [],
        duration_seconds: null,
      };
      const stepKey = str(event, "step_key");
      const owner = stepKey ? findAgent(nodes, stepKey) : undefined;
      if (!owner) return [...nodes, node];
      return replaceAgent(nodes, { ...owner, children: [...owner.children, node] });
    }

    case "tool_finished":
      return updateTool(nodes, event);

    case "delegation_started":
    case "agent_started": {
      const stepKey = str(event, "step_key");
      if (findAgent(nodes, stepKey)) return nodes;
      const node: AgentNode = {
        kind: "agent",
        id,
        step_key: stepKey,
        agent_key: str(event, "agent_key"),
        agent_name: str(event, "agent_name") || str(event, "agent_key"),
        objective: str(event, "objective"),
        status: "running",
        summary: "",
        highlights: [],
        progress: "",
        duration_seconds: null,
        avatar_url: str(event, "avatar_url") || null,
        children: [],
      };
      return [...nodes, node];
    }

    case "progress": {
      const agent = findAgent(nodes, str(event, "step_key"));
      if (!agent) return nodes;
      return replaceAgent(nodes, { ...agent, progress: str(event, "message") });
    }

    case "result": {
      const agent = findAgent(nodes, str(event, "step_key"));
      if (!agent) return nodes;
      return replaceAgent(nodes, {
        ...agent,
        summary: str(event, "summary") || agent.summary,
        highlights: list<string>(event, "highlights"),
      });
    }

    case "delegation_finished":
    case "agent_finished": {
      const agent = findAgent(nodes, str(event, "step_key"));
      if (!agent) return nodes;
      const status = str(event, "status");
      return replaceAgent(nodes, {
        ...agent,
        status:
          status === "completed" || status === "skipped" || status === "failed"
            ? status
            : "failed",
        summary: str(event, "summary") || agent.summary,
        duration_seconds: num(event, "duration_seconds"),
        progress: "",
        children: agent.children.map(closeIfRunning),
      });
    }

    case "plan_updated": {
      const items = list<Record<string, string>>(event, "steps")
        .filter((item) => item && item.title)
        .map((item) => ({
          id: String(item.id ?? ""),
          title: String(item.title ?? ""),
          status: (item.status ?? "pending") as PlanItem["status"],
        }));
      if (items.length === 0) return nodes;

      const note = str(event, "reason");
      const existing = nodes.findIndex((node) => node.kind === "plan");
      // План живёт одним узлом на своём месте в ленте: обновление статусов
      // не должно порождать вторую карточку и не должно перепрыгивать вниз.
      if (existing === -1) return [...nodes, { kind: "plan", id, items, note }];
      return nodes.map((node, index) =>
        index === existing && node.kind === "plan" ? { ...node, items, note } : node,
      );
    }

    case "artifact_ready":
      return [
        ...nodes,
        { kind: "artifact", id, artifact: event.payload as unknown as ArtifactPayload },
      ];

    case "error": {
      const message = str(event, "message");
      if (!message) return nodes;
      const agent = findAgent(nodes, str(event, "step_key"));
      if (agent) {
        return replaceAgent(nodes, { ...agent, summary: agent.summary || message });
      }
      return [...nodes, { kind: "error", id, message }];
    }

    case "run_finished":
    case "run_failed":
    case "run_cancelled":
      // Ход закончился — то, что осталось «в работе», уже не завершится.
      return nodes.map((node) => {
        if (node.kind === "tool") return closeIfRunning(node);
        if (node.kind !== "agent") return node;
        return {
          ...node,
          status: node.status === "running" ? "interrupted" : node.status,
          children: node.children.map(closeIfRunning),
        };
      });

    default:
      return nodes;
  }
}

type ArtifactPayload = Extract<TimelineNode, { kind: "artifact" }>["artifact"];

/**
 * Закрывает карточку вызова инструмента.
 *
 * Вызов ищется по `call_id`: он различает одновременные вызовы одного и того
 * же инструмента, которые иначе схлопывались бы в одну карточку.
 */
function updateTool(nodes: TimelineNode[], event: RunEvent): TimelineNode[] {
  const stepKey = str(event, "step_key");
  const owner = stepKey ? findAgent(nodes, stepKey) : undefined;

  const patch = (tool: ToolNode): ToolNode => {
    const status = str(event, "status");
    return {
      ...tool,
      status: status === "ok" || status === "failed" || status === "timeout" ? status : "failed",
      summary: str(event, "summary"),
      sources: list<{ title: string; url: string }>(event, "sources"),
      duration_seconds: num(event, "duration_seconds"),
    };
  };

  if (owner) {
    const index = findToolIndex(owner.children, event);
    if (index === -1) return nodes;
    return replaceAgent(nodes, {
      ...owner,
      children: owner.children.map((tool, i) => (i === index ? patch(tool) : tool)),
    });
  }

  const scope = nodes.filter((node): node is ToolNode => node.kind === "tool");
  const target = scope[findToolIndex(scope, event)];
  if (!target) return nodes;
  return nodes.map((node) => (node === target ? patch(target) : node));
}

function findToolIndex(tools: ToolNode[], event: RunEvent): number {
  const callId = str(event, "call_id");
  if (callId) {
    const byCallId = lastIndexOf(tools, (tool) => tool.call_id === callId);
    if (byCallId !== -1) return byCallId;
  }
  // Запасной путь для событий, записанных до появления `call_id`.
  const toolKey = str(event, "tool_key");
  return lastIndexOf(tools, (tool) => tool.tool_key === toolKey && tool.status === "running");
}

function closeIfRunning(tool: ToolNode): ToolNode {
  return tool.status === "running" ? { ...tool, status: "interrupted" } : tool;
}

function findAgent(nodes: TimelineNode[], stepKey: string): AgentNode | undefined {
  if (!stepKey) return undefined;
  return nodes.find(
    (node): node is AgentNode => node.kind === "agent" && node.step_key === stepKey,
  );
}

function replaceAgent(nodes: TimelineNode[], agent: AgentNode): TimelineNode[] {
  return nodes.map((node) =>
    node.kind === "agent" && node.step_key === agent.step_key ? agent : node,
  );
}

function replaceLast(nodes: TimelineNode[], node: TimelineNode): TimelineNode[] {
  return [...nodes.slice(0, -1), node];
}

function lastIndexOf<T>(items: T[], predicate: (item: T) => boolean): number {
  for (let index = items.length - 1; index >= 0; index -= 1) {
    const item = items[index];
    if (item !== undefined && predicate(item)) return index;
  }
  return -1;
}

function str(event: RunEvent, key: string): string {
  const value = event.payload[key];
  return typeof value === "string" ? value : "";
}

function num(event: RunEvent, key: string): number | null {
  const value = event.payload[key];
  return typeof value === "number" ? value : null;
}

function list<T>(event: RunEvent, key: string): T[] {
  const value = event.payload[key];
  return Array.isArray(value) ? (value as T[]) : [];
}

// --- Представление ----------------------------------------------------------

const TOOL_LABELS: Record<string, string> = {
  web_search: "Поиск в интернете",
  knowledge_search: "Поиск в базе знаний",
  create_document: "Подготовка документа",
  update_plan: "Обновление плана",
  run_workflow: "Запуск команды агентов",
  delegate_to_agent: "Передача задачи агенту",
};

/** Человекочитаемое название вызова инструмента. */
export function toolLabel(tool: ToolNode): string {
  return TOOL_LABELS[tool.tool_key] ?? tool.tool_name ?? tool.tool_key;
}

/** Короткое описание аргументов вызова — то, что показываем под названием. */
export function toolSubtitle(tool: ToolNode): string {
  const input = tool.input ?? {};
  return input.query ?? input.title ?? input.objective ?? "";
}

/** Сводка пайплайна для свёрнутого вида: «2 агента · 5 инструментов». */
export function summarizeTimeline(nodes: TimelineNode[]): {
  agents: number;
  tools: number;
  running: number;
} {
  let agents = 0;
  let tools = 0;
  let running = 0;

  for (const node of nodes) {
    if (node.kind === "tool") {
      tools += 1;
      if (node.status === "running") running += 1;
    }
    if (node.kind === "agent") {
      agents += 1;
      tools += node.children.length;
      if (node.status === "running") running += 1;
      running += node.children.filter((tool) => tool.status === "running").length;
    }
  }
  return { agents, tools, running };
}
