"use client";

/**
 * Подписка на поток событий хода Alex.
 *
 * Что делает хук:
 *  1. открывает SSE-соединение и сворачивает события в пайплайн хода
 *     (`lib/timeline.ts`): текст, вызовы инструментов, работа агентов;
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
import { EMPTY_TIMELINE, applyEvent, type TimelineState } from "@/lib/timeline";
import type { RunEvent, RunStatus, TimelineNode } from "@/lib/types";

const MAX_RECONNECT_ATTEMPTS = 6;
const RECONNECT_BASE_MS = 1000;

export interface StreamState {
  status: RunStatus | "connecting" | "idle";
  /** Пайплайн текущего хода: текст Alex вперемешку с вызовами. */
  timeline: TimelineNode[];
  messageId: string | null;
  /** Текущая фраза о том, чем занята система. */
  statusLine: string;
  error: string | null;
  costRub: number;
  connected: boolean;
}

interface InternalState extends StreamState {
  fold: TimelineState;
}

const INITIAL_STATE: InternalState = {
  status: "idle",
  timeline: [],
  messageId: null,
  statusLine: "",
  error: null,
  costRub: 0,
  connected: false,
  fold: EMPTY_TIMELINE,
};

/** Свести событие к состоянию интерфейса. */
function reduce(state: InternalState, event: RunEvent): InternalState {
  const text = (key: string): string => {
    const value = event.payload[key];
    return typeof value === "string" ? value : "";
  };

  // Структура хода собирается свёрткой; ниже — только поля вокруг неё.
  const fold = applyEvent(state.fold, event);
  const next: InternalState =
    fold === state.fold ? state : { ...state, fold, timeline: fold.nodes };

  switch (event.type) {
    case "run_started":
      return { ...next, status: "running", statusLine: "Alex получил задачу" };

    case "message_started":
      return { ...next, messageId: text("message_id"), statusLine: "" };

    case "thinking_started":
    case "planning":
    case "progress":
    case "budget_warning":
      return { ...next, statusLine: text("message") };

    case "message_completed":
      return {
        ...next,
        costRub: (event.payload.cost_rub as number | undefined) ?? next.costRub,
        statusLine: "",
      };

    case "error":
      return { ...next, error: text("message") };

    case "run_finished":
      return { ...next, status: "completed", statusLine: "", connected: false };

    case "run_failed":
      return { ...next, status: "failed", error: text("reason"), connected: false };

    case "run_cancelled":
      return { ...next, status: "cancelled", statusLine: "", connected: false };

    default:
      return next;
  }
}

export function useRunStream(runId: string | null) {
  const [state, setState] = useState<InternalState>(INITIAL_STATE);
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

          const events = frames
            .map(parseFrame)
            .filter((event): event is RunEvent => event !== null);
          if (events.length === 0) continue;

          for (const event of events) {
            if (event.seq) lastSeqRef.current = Math.max(lastSeqRef.current, event.seq);
          }
          // Кадры одного чтения применяются одним обновлением состояния:
          // при быстром потоке дельт это заметно снижает число перерисовок.
          setState((current) => events.reduce(reduce, current));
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
