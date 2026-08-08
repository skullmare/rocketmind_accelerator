"use client";

/**
 * Подписка на поток событий хода Alex.
 *
 * Что делает хук:
 *  1. открывает SSE-соединение и собирает из событий состояние: текст ответа,
 *     план работы, активность агентов и инструментов, артефакты;
 *  2. переживает обрывы связи — при переподключении запрашивает события,
 *     начиная с последнего полученного `seq` (без дублей и пропусков);
 *  3. закрывает соединение по завершении хода.
 *
 * Нативный `EventSource` не используется: он не умеет отправлять куки
 * кросс-доменно в части браузеров и не даёт управлять переподключением.
 * Поэтому поток читается через `fetch` + `ReadableStream`.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";
import type { AgentActivity, Artifact, PlanItem, RunEvent, RunStatus } from "@/lib/types";

const MAX_RECONNECT_ATTEMPTS = 6;
const RECONNECT_BASE_MS = 1000;

export interface StreamState {
  status: RunStatus | "connecting" | "idle";
  /** Текст ответа Alex, накопленный из дельт. */
  content: string;
  messageId: string | null;
  /** Текущая фраза о том, чем занята система. */
  statusLine: string;
  plan: PlanItem[];
  agents: AgentActivity[];
  artifacts: Artifact[];
  error: string | null;
  costUsd: number;
  connected: boolean;
}

const INITIAL_STATE: StreamState = {
  status: "idle",
  content: "",
  messageId: null,
  statusLine: "",
  plan: [],
  agents: [],
  artifacts: [],
  error: null,
  costUsd: 0,
  connected: false,
};

/** Свести событие к состоянию интерфейса. */
function reduce(state: StreamState, event: RunEvent): StreamState {
  const payload = event.payload;
  const text = (key: string): string => {
    const value = payload[key];
    return typeof value === "string" ? value : "";
  };

  switch (event.type) {
    case "run_started":
      return { ...state, status: "running", statusLine: "Alex получил задачу" };

    case "message_started":
      return { ...state, messageId: text("message_id"), statusLine: "" };

    case "message_delta":
      return { ...state, content: state.content + text("text") };

    case "message_completed":
      return {
        ...state,
        artifacts: (payload.artifacts as Artifact[] | undefined) ?? state.artifacts,
        costUsd: (payload.cost_usd as number | undefined) ?? state.costUsd,
        statusLine: "",
      };

    case "thinking_started":
    case "planning":
      return { ...state, statusLine: text("message") };

    case "plan_updated":
    case "plan_ready": {
      const items = (payload.steps as PlanItem[] | undefined) ?? [];
      return { ...state, plan: items, statusLine: text("reason") || state.statusLine };
    }

    case "delegation_started":
    case "agent_started": {
      const activity: AgentActivity = {
        stepKey: text("step_key"),
        agentKey: text("agent_key"),
        agentName: text("agent_name") || text("agent_key"),
        objective: text("objective"),
        status: "running",
        tools: [],
        startedAt: Date.now(),
      };
      return {
        ...state,
        statusLine: `${activity.agentName} приступил к работе`,
        agents: [...state.agents.filter((a) => a.stepKey !== activity.stepKey), activity],
      };
    }

    case "progress":
      return { ...state, statusLine: text("message") };

    case "result":
      return {
        ...state,
        agents: state.agents.map((agent) =>
          agent.stepKey === text("step_key")
            ? { ...agent, summary: text("summary") }
            : agent,
        ),
      };

    case "delegation_finished":
    case "agent_finished": {
      const stepKey = text("step_key");
      const status = text("status");
      return {
        ...state,
        agents: state.agents.map((agent) =>
          agent.stepKey === stepKey
            ? {
                ...agent,
                status:
                  status === "completed"
                    ? "completed"
                    : status === "skipped"
                      ? "skipped"
                      : "failed",
                summary: text("summary") || agent.summary,
                durationSeconds: payload.duration_seconds as number | undefined,
              }
            : agent,
        ),
      };
    }

    case "tool_started": {
      const stepKey = text("step_key");
      const display = (payload.display_input ?? {}) as Record<string, string | undefined>;
      const tool = {
        toolKey: text("tool_key"),
        toolName: text("tool_name") || text("tool_key"),
        status: "running" as const,
        query: display.query,
      };
      if (!stepKey) {
        return { ...state, statusLine: toolStatusLine(tool.toolKey, display.query) };
      }
      return {
        ...state,
        agents: state.agents.map((agent) =>
          agent.stepKey === stepKey ? { ...agent, tools: [...agent.tools, tool] } : agent,
        ),
      };
    }

    case "tool_finished": {
      const stepKey = text("step_key");
      const toolKey = text("tool_key");
      const finishedStatus = text("status") as "ok" | "failed" | "timeout";
      if (!stepKey) {
        return { ...state, statusLine: "" };
      }
      return {
        ...state,
        agents: state.agents.map((agent) =>
          agent.stepKey === stepKey
            ? {
                ...agent,
                tools: agent.tools.map((tool) =>
                  tool.toolKey === toolKey && tool.status === "running"
                    ? {
                        ...tool,
                        status: finishedStatus,
                        summary: text("summary"),
                        sources: payload.sources as { title: string; url: string }[] | undefined,
                      }
                    : tool,
                ),
              }
            : agent,
        ),
      };
    }

    case "artifact_ready":
      return {
        ...state,
        artifacts: [...state.artifacts, payload as unknown as Artifact],
      };

    case "budget_warning":
      return { ...state, statusLine: text("message") };

    case "error":
      return { ...state, error: text("message") };

    case "run_finished":
      return { ...state, status: "completed", statusLine: "", connected: false };

    case "run_failed":
      return { ...state, status: "failed", error: text("reason"), connected: false };

    case "run_cancelled":
      return { ...state, status: "cancelled", statusLine: "", connected: false };

    default:
      return state;
  }
}

function toolStatusLine(toolKey: string, query?: string): string {
  const labels: Record<string, string> = {
    web_search: "Ищу в интернете",
    knowledge_search: "Ищу в базе знаний",
    create_document: "Готовлю документ",
    update_plan: "Обновляю план работы",
    run_workflow: "Запускаю команду агентов",
    delegate_to_agent: "Передаю задачу специалисту",
  };
  const label = labels[toolKey] ?? "Работаю с инструментом";
  return query ? `${label}: ${query}` : label;
}

export function useRunStream(runId: string | null) {
  const [state, setState] = useState<StreamState>(INITIAL_STATE);
  const [trackedRunId, setTrackedRunId] = useState<string | null>(runId);
  const lastSeqRef = useRef(0);
  const attemptsRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  // Смена хода сбрасывает состояние прямо во время рендера — это
  // рекомендованный React способ, он не порождает лишний проход рендера,
  // в отличие от сброса внутри эффекта.
  if (trackedRunId !== runId) {
    setTrackedRunId(runId);
    setState(runId ? { ...INITIAL_STATE, status: "connecting" } : INITIAL_STATE);
  }

  useEffect(() => {
    if (!runId) return;

    // Счётчики живут в ref, потому что их изменение не должно вызывать рендер.
    // Сбрасываются здесь, а не во время рендера: ref — не состояние React.
    lastSeqRef.current = 0;
    attemptsRef.current = 0;

    let cancelled = false;

    const connect = async (): Promise<void> => {
      const controller = new AbortController();
      abortRef.current = controller;

      try {
        const response = await fetch(api.runs.streamUrl(runId, lastSeqRef.current), {
          credentials: "include",
          headers: { Accept: "text/event-stream" },
          signal: controller.signal,
        });
        if (!response.ok || !response.body) {
          throw new Error(`Поток недоступен (${response.status})`);
        }

        attemptsRef.current = 0;
        setState((current) => ({ ...current, connected: true }));

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (!cancelled) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split("\n\n");
          buffer = frames.pop() ?? "";

          for (const frame of frames) {
            const event = parseFrame(frame);
            if (!event) continue;
            if (event.seq) lastSeqRef.current = Math.max(lastSeqRef.current, event.seq);
            setState((current) => reduce(current, event));
          }
        }
      } catch {
        if (cancelled || controller.signal.aborted) return;

        // Обрыв связи — переподключаемся с экспоненциальной паузой,
        // догоняя пропущенные события по последнему seq.
        attemptsRef.current += 1;
        if (attemptsRef.current > MAX_RECONNECT_ATTEMPTS) {
          setState((current) => ({
            ...current,
            connected: false,
            error: "Соединение потеряно. Обновите страницу.",
          }));
          return;
        }
        setState((current) => ({ ...current, connected: false }));
        const delay = RECONNECT_BASE_MS * 2 ** (attemptsRef.current - 1);
        await new Promise((resolve) => setTimeout(resolve, delay));
        if (!cancelled) await connect();
      }
    };

    void connect();

    return () => {
      cancelled = true;
      abortRef.current?.abort();
    };
  }, [runId]);

  const cancel = useCallback(async () => {
    if (runId) await api.runs.cancel(runId);
  }, [runId]);

  return { ...state, cancel };
}

/** Разбирает один SSE-кадр вида `event: …\nid: …\ndata: {…}`. */
function parseFrame(frame: string): RunEvent | null {
  const dataLine = frame
    .split("\n")
    .find((line) => line.startsWith("data:"));
  if (!dataLine) return null;

  try {
    const parsed = JSON.parse(dataLine.slice(5).trim()) as RunEvent;
    return parsed.type ? parsed : null;
  } catch {
    return null;
  }
}
