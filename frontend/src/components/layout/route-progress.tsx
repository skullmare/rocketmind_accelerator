"use client";

/**
 * Полоса загрузки поверх страницы.
 *
 * Ожидание в приложении бывает двух родов: переход между разделами и
 * подгрузка данных. Полоса отвечает за оба — иначе на быстром переходе она
 * мигала бы, а на медленном запросе экран выглядел бы застывшим.
 *
 * Прогресс не измеряется, а имитируется: сколько осталось ждать, клиент не
 * знает. Полоса быстро добегает до 90% и останавливается — это честный
 * сигнал «идёт работа». Реальное завершение дорисовывает её до конца.
 *
 * Мелкие ожидания не показываются вовсе: полоса появляется, только если
 * работа длится дольше `SHOW_DELAY_MS`. Иначе каждый кэшированный переход
 * давал бы вспышку вверху экрана.
 */

import { useIsFetching, useIsMutating } from "@tanstack/react-query";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { cn } from "@/lib/utils";

/** Насколько долгим должно быть ожидание, чтобы его показали. */
const SHOW_DELAY_MS = 180;
/** Шаг подрастания полосы и его период. */
const STEP_MS = 200;
/** Дальше 90% полоса не идёт: конец рисует только реальное завершение. */
const CEILING = 90;
/** Сколько заполненная полоса остаётся на экране, прежде чем растаять. */
const FADE_OUT_MS = 250;

export function RouteProgress() {
  const pathname = usePathname();
  const fetching = useIsFetching();
  const mutating = useIsMutating();

  const [progress, setProgress] = useState(0);
  const [visible, setVisible] = useState(false);

  // Переход между разделами сам по себе не наблюдаем: считаем занятым
  // короткое время после смены адреса, пока новый экран заказывает данные.
  const [navigating, setNavigating] = useState(false);
  const firstRender = useRef(true);

  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    setNavigating(true);
    const timer = window.setTimeout(() => setNavigating(false), SHOW_DELAY_MS * 2);
    return () => window.clearTimeout(timer);
  }, [pathname]);

  const busy = fetching + mutating > 0 || navigating;

  useEffect(() => {
    if (!busy) return;

    const show = window.setTimeout(() => {
      setVisible(true);
      setProgress(10);
    }, SHOW_DELAY_MS);
    // Приращение убывает: начало быстрое, у потолка полоса почти стоит.
    const grow = window.setInterval(
      () => setProgress((value) => value + Math.max((CEILING - value) / 4, 0.5)),
      STEP_MS,
    );

    return () => {
      window.clearTimeout(show);
      window.clearInterval(grow);
    };
  }, [busy]);

  useEffect(() => {
    if (busy || !visible) return;

    // Дорисовка и уборка — по таймеру, а не сразу: полоса должна успеть
    // доехать до конца, иначе завершение выглядит как обрыв.
    const finish = window.setTimeout(() => setProgress(100), 0);
    const hide = window.setTimeout(() => {
      setVisible(false);
      setProgress(0);
    }, FADE_OUT_MS);

    return () => {
      window.clearTimeout(finish);
      window.clearTimeout(hide);
    };
  }, [busy, visible]);

  return (
    <div
      aria-hidden
      className="pointer-events-none fixed inset-x-0 top-0 z-[60] h-0.5"
      // Полоса — украшение поверх контента; о загрузке ридеру сообщают
      // сами экраны своими состояниями, поэтому здесь `aria-hidden`.
    >
      <div
        className={cn(
          "h-full bg-primary transition-[width,opacity] ease-standard",
          visible ? "opacity-100 duration-base" : "opacity-0 duration-fast",
        )}
        style={{ width: `${visible ? Math.min(progress, 100) : 0}%` }}
      />
    </div>
  );
}
