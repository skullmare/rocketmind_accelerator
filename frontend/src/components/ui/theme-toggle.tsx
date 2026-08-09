"use client";

/**
 * Переключатель темы.
 *
 * Тема — свойство рабочего места, а не аккаунта: один и тот же человек днём
 * сидит у окна, а вечером в темноте, и выбор хранится локально (localStorage,
 * `next-themes`), без похода на сервер.
 *
 * Какая тема сейчас, разметка не знает: на сервере нет ни localStorage, ни
 * системной настройки. Поэтому иконки рисуются обе, а нужную показывает CSS
 * по классу `dark` на `<html>` — его ставит `next-themes` до первой отрисовки.
 * Обычный приём с флагом «смонтировано» дал бы пустое место в кнопке на
 * первом кадре.
 */

import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";

import { cn } from "@/lib/utils";

export function ThemeToggle({ className }: { className?: string }) {
  const { resolvedTheme, setTheme } = useTheme();

  return (
    <button
      type="button"
      onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
      aria-label="Переключить тему"
      title="Переключить тему"
      className={cn(
        "flex h-8 w-8 shrink-0 items-center justify-center rounded-sm text-muted-foreground",
        "transition-colors duration-fast ease-standard hover:bg-sidebar-accent hover:text-foreground",
        className,
      )}
    >
      <Moon className="h-4 w-4 dark:hidden" />
      <Sun className="hidden h-4 w-4 dark:block" />
    </button>
  );
}
