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
 *
 * Отдельный инвариант — **экран обязан выйти из состояния «идёт работа»**.
 * Поток для этого недостаточен: соединение может не открыться вовсе,
 * оборваться навсегда или замолчать. Поэтому у хука есть второй источник
 * правды — состояние хода на сервере. Он опрашивается только тогда, когда
 * поток перестаёт быть надёжным (нет соединения или давно нет событий), и
 * гасит работу, если ход на сервере уже завершён.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";
import { EMPTY_TIMELINE, applyEvent, type TimelineState } from "@/lib/timeline";
import type { RunEvent, RunStatus, TimelineNode } from "@/lib/types";

const MAX_RECONNECT_ATTEMPTS = 6;
const RECONNECT_BASE_MS = 1000;
/** Как часто сверяться с состоянием хода на сервере, когда поток замолчал. */
const STATUS_POLL_MS = 8000;
/** Сколько тишины в потоке считается подозрительной (heartbeat идёт чаще). */
const SILENCE_LIMIT_MS = 45_000;

const TERMINAL_STATUSES: readonly string[] = [
  "completed",
  "failed",
  "cancelled",
  "timed_out",
];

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
    // Служебный первый кадр: сервер сразу сообщает, чем закончился ход.
    // Без него клиент, подключившийся к уже завершённому ходу, ждал бы
    // события, которого больше не будет.
    case "connected": {
      const status = text("status");
      return TERMINAL_STATUSES.includes(status)
        ? settle(next, status as RunStatus)
        : next;
    }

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
      return settle(next, "completed");

    case "run_failed":
      return { ...settle(next, "failed"), error: text("reason") };

    case "run_cancelled":
      return settle(next, "cancelled");

    default:
      return next;
  }
}

/** Перевести состояние в терминальное: работа закончилась, что бы ни было. */
function settle(state: InternalState, status: RunStatus): InternalState {
  return { ...state, status, statusLine: "", connected: false };
}

/** Кадр, после которого поток закончится: продолжения не будет. */
function isFinalFrame(event: RunEvent): boolean {
  // Сервер закрывает поток и по достижении предельной длительности соединения
  // — там работа продолжается, и переподключиться обязательно нужно.
  if (event.type === "stream_closed") return event.payload.reason === "run_finished";
  if (event.type === "connected") {
    const status = event.payload.status;
    return typeof status === "string" && TERMINAL_STATUSES.includes(status);
  }
  return (
    event.type === "run_finished" ||
    event.type === "run_failed" ||
    event.type === "run_cancelled"
  );
}

export function useRunStream(runId: string | null) {
  const [state, setState] = useState<InternalState>(INITIAL_STATE);
  const [trackedRunId, setTrackedRunId] = useState<string | null>(runId);
  const lastSeqRef = useRef(0);
  const attemptsRef = useRef(0);
  // Отметка времени последнего события. Ноль означает «событий ещё не было»;
  // реальное значение ставится при подключении, а не во время рендера —
  // рендер обязан оставаться чистым.
  const lastEventAtRef = useRef(0);
  // Поток закрылся штатно: ход завершён или сервер сказал `stream_closed`.
  // Переподключаться в этом случае незачем — событий больше не будет.
  const doneRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);

  // Смена хода сбрасывает состояние прямо во время рендера — это
  // рекомендованный React способ, он не порождает лишний проход рендера,
  // в отличие от сброса внутри эффекта.
  if (trackedRunId !== runId) {
    setTrackedRunId(runId);
    setState(runId ? { ...INITIAL_STATE, status: "connecting" } : INITIAL_STATE);
  }

  const settled = TERMINAL_STATUSES.includes(state.status);

  useEffect(() => {
    if (!runId) return;

    // Счётчики живут в ref, потому что их изменение не должно вызывать рендер.
    // Сбрасываются здесь, а не во время рендера: ref — не состояние React.
    lastSeqRef.current = 0;
    attemptsRef.current = 0;
    lastEventAtRef.current = Date.now();
    doneRef.current = false;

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
        lastEventAtRef.current = Date.now();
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

          lastEventAtRef.current = Date.now();
          for (const event of events) {
            if (event.seq) lastSeqRef.current = Math.max(lastSeqRef.current, event.seq);
            if (isFinalFrame(event)) doneRef.current = true;
          }
          // Кадры одного чтения применяются одним обновлением состояния:
          // при быстром потоке дельт это заметно снижает число перерисовок.
          setState((current) => events.reduce(reduce, current));
        }
        // Сервер закрыл поток. Штатное закрытие (ход завершён) — конец работы;
        // всё остальное могло быть обрывом прокси, и его надо переподключить.
        if (!cancelled && !doneRef.current) throw new Error("Поток закрыт сервером");
      } catch {
        if (cancelled || controller.signal.aborted) return;

        // Обрыв связи — переподключаемся с экспоненциальной паузой,
        // догоняя пропущенные события по последнему seq.
        attemptsRef.current += 1;
        if (attemptsRef.current > MAX_RECONNECT_ATTEMPTS) {
          // Дальше работает опрос состояния хода: он и погасит плашку
          // работы, когда ход на сервере закончится.
          setState((current) => ({ ...current, connected: false }));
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

  // Страховка на случай, когда поток молчит или не открылся: состояние хода
  // на сервере — второй источник правды, и он всегда доходит до конца.
  useEffect(() => {
    if (!runId || settled) return;

    const timer = setInterval(() => {
      const since = lastEventAtRef.current;
      const silent = since === 0 || Date.now() - since > SILENCE_LIMIT_MS;
      if (!silent && state.connected) return;

      void api.runs
        .get(runId)
        .then(({ run }) => {
          if (!TERMINAL_STATUSES.includes(run.status)) return;
          setState((current) =>
            TERMINAL_STATUSES.includes(current.status)
              ? current
              : {
                  ...settle(current, run.status),
                  error: current.error ?? run.error_message,
                },
          );
        })
        .catch(() => undefined);
    }, STATUS_POLL_MS);

    return () => clearInterval(timer);
  }, [runId, settled, state.connected]);

  const cancel = useCallback(async () => {
    if (!runId) return;
    setState((current) => ({ ...current, statusLine: "Останавливаю…" }));
    await api.runs.cancel(runId);
    // Ход мог быть закрыт прямо сейчас — сервером, у которого не осталось
    // исполнителя. Проверяем сразу, чтобы кнопка сработала на глазах.
    const { run } = await api.runs.get(runId);
    if (TERMINAL_STATUSES.includes(run.status)) {
      setState((current) =>
        TERMINAL_STATUSES.includes(current.status) ? current : settle(current, run.status),
      );
    }
  }, [runId]);

  return { ...state, cancel };
}

/**
 * Разбирает один SSE-кадр вида `event: …\nid: …\ndata: {…}`.
 *
 * Тип берётся из тела события, а при его отсутствии — из имени кадра: так
 * читаются служебные кадры (`connected`, `heartbeat`, `stream_closed`),
 * у которых своего поля `type` нет.
 */
function parseFrame(frame: string): RunEvent | null {
  const lines = frame.split("\n");
  const dataLine = lines.find((line) => line.startsWith("data:"));
  if (!dataLine) return null;

  const eventLine = lines.find((line) => line.startsWith("event:"));
  const eventName = eventLine ? eventLine.slice(6).trim() : "";

  try {
    const parsed = JSON.parse(dataLine.slice(5).trim()) as Partial<RunEvent> &
      Record<string, unknown>;
    const type = parsed.type ?? eventName;
    if (!type) return null;
    return {
      seq: parsed.seq ?? 0,
      type,
      run_id: parsed.run_id ?? "",
      step_key: parsed.step_key ?? null,
      agent_key: parsed.agent_key ?? null,
      payload: parsed.payload ?? (parsed as Record<string, unknown>),
      ts: parsed.ts ?? new Date().toISOString(),
    } as RunEvent;
  } catch {
    return null;
  }
}
