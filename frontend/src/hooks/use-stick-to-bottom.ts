"use client";

/**
 * Поведение прокрутки чата.
 *
 * Требования, из которых оно собрано:
 *  1. чат открывается сразу у последнего сообщения — без пролистывания
 *     истории на глазах у пользователя;
 *  2. пока Alex пишет, лента держится нижним краем и не дёргается;
 *  3. если пользователь отлистал вверх, его никто не возвращает вниз —
 *     вместо этого появляется кнопка возврата.
 *
 * Как это достигается:
 *  * прокрутка всегда мгновенная (`scrollTop = scrollHeight`), без анимации:
 *    анимированный `scrollIntoView` на каждой дельте потока и создавал эффект
 *    «скачущего» чата, догоняя сам себя;
 *  * за высотой содержимого следит `ResizeObserver` — он ловит и дельты
 *    текста, и раскрытие карточек, и дозагрузку разметки;
 *  * до первой установки позиции лента скрыта, поэтому «проматывание сверху
 *    вниз» не видно вообще.
 */

import { useCallback, useEffect, useRef, useState } from "react";

/** Насколько близко к низу нужно быть, чтобы лента считалась «прилипшей». */
const PIN_THRESHOLD_PX = 80;

export function useStickToBottom() {
  const containerRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  // Признак «держимся низа» живёт в ref: его читает наблюдатель размера,
  // которому не нужен новый рендер, и дублируется в состояние для кнопки.
  const pinnedRef = useRef(true);
  const [pinned, setPinned] = useState(true);
  const [ready, setReady] = useState(false);

  const setPinnedState = useCallback((value: boolean) => {
    pinnedRef.current = value;
    setPinned((current) => (current === value ? current : value));
  }, []);

  /** Мгновенно переводит ленту к последнему сообщению. */
  const jumpToBottom = useCallback(() => {
    const container = containerRef.current;
    if (container) container.scrollTop = container.scrollHeight;
    setPinnedState(true);
    setReady(true);
  }, [setPinnedState]);

  /** Возврат вниз по кнопке — здесь анимация уместна: её попросил человек. */
  const scrollToBottom = useCallback(() => {
    const container = containerRef.current;
    if (!container) return;
    setPinnedState(true);
    container.scrollTo({ top: container.scrollHeight, behavior: "smooth" });
  }, [setPinnedState]);

  // Содержимое растёт (дельты текста, новые карточки) — держим нижний край.
  useEffect(() => {
    const container = containerRef.current;
    const content = contentRef.current;
    if (!container || !content) return;

    const observer = new ResizeObserver(() => {
      if (pinnedRef.current) container.scrollTop = container.scrollHeight;
    });
    observer.observe(content);
    return () => observer.disconnect();
  }, []);

  const onScroll = useCallback(() => {
    const container = containerRef.current;
    if (!container) return;
    const distance = container.scrollHeight - container.scrollTop - container.clientHeight;
    setPinnedState(distance < PIN_THRESHOLD_PX);
  }, [setPinnedState]);

  return { containerRef, contentRef, pinned, ready, onScroll, jumpToBottom, scrollToBottom };
}
