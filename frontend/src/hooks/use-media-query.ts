"use client";

/**
 * Подписка на медиазапрос.
 *
 * Почти вся адаптивность делается классами Tailwind, и трогать её из React
 * не нужно. Хук — для тех случаев, когда от ширины зависит не оформление,
 * а само содержимое: например, текст подсказки, который на телефоне не
 * должен занимать три строки. Скрывать такой текст через CSS нельзя —
 * он остался бы в разметке и в поле ввода.
 *
 * Состояние читается через `useSyncExternalStore`: браузерное `matchMedia` —
 * внешний источник, и такой способ не порождает лишних перерисовок и не
 * ломает гидратацию. На сервере ширины нет, поэтому там экран считается
 * узким: мобильная разметка — безопасное значение по умолчанию.
 */

import { useCallback, useSyncExternalStore } from "react";

export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (onChange: () => void) => {
      const list = window.matchMedia(query);
      list.addEventListener("change", onChange);
      return () => list.removeEventListener("change", onChange);
    },
    [query],
  );

  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(query).matches,
    () => false,
  );
}
