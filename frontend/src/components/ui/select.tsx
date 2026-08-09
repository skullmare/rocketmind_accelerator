"use client";

/**
 * Выпадающий список.
 *
 * Нативный `<select>` рисует операционная система: в каждом браузере свой
 * шрифт, своя высота строки и свой список — токены дизайн-системы до него
 * не доходят. Поэтому список собран на Radix Select: разметка наша, а
 * клавиатура, типизация первых букв, позиционирование и доступность —
 * его. Значение по-прежнему одно строковое, как у нативного элемента,
 * поэтому формы не усложняются.
 *
 * Пустая строка — не значение: Radix запрещает `value=""` у пункта, а
 * «не выбрано» и так выражается плейсхолдером. Поэтому вариант «ничего не
 * выбрано» задаётся `emptyOption`, а наружу отдаётся всё та же пустая строка.
 *
 * Длинные подписи обрезаются многоточием и в поле, и в списке. Ключи моделей
 * OpenRouter бывают длиннее любого разумного поля; перенос по строкам ломал
 * бы высоту строк и превращал ровный список в лесенку.
 */

import * as SelectPrimitive from "@radix-ui/react-select";
import { Check, ChevronDown } from "lucide-react";
import * as React from "react";

import { cn } from "@/lib/utils";

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

/** Служебное значение пункта «не выбрано»: наружу уходит пустая строка. */
const EMPTY_VALUE = "__empty__";

export function Select({
  value,
  onValueChange,
  options,
  emptyOption,
  placeholder = "Не выбрано",
  disabled = false,
  id,
  className,
  "aria-label": ariaLabel,
}: {
  value: string;
  onValueChange: (value: string) => void;
  options: SelectOption[];
  /** Подпись пункта «ничего не выбрано». Без неё выбор обязателен. */
  emptyOption?: string;
  placeholder?: string;
  disabled?: boolean;
  id?: string;
  className?: string;
  "aria-label"?: string;
}) {
  return (
    <SelectPrimitive.Root
      value={value === "" ? (emptyOption ? EMPTY_VALUE : "") : value}
      onValueChange={(next) => onValueChange(next === EMPTY_VALUE ? "" : next)}
      disabled={disabled}
    >
      <SelectPrimitive.Trigger
        id={id}
        aria-label={ariaLabel}
        className={cn(
          "flex h-10 w-full items-center justify-between gap-2 rounded-sm px-4 text-14",
          "border border-border bg-rm-gray-1 text-foreground",
          "transition-colors duration-fast ease-standard",
          "data-[placeholder]:text-muted-foreground",
          "hover:border-rm-gray-4 focus:border-ring focus:outline-none focus-visible:ring-0",
          "data-[state=open]:border-ring",
          "disabled:cursor-not-allowed disabled:opacity-40",
          className,
        )}
      >
        <span className="min-w-0 flex-1 truncate text-left">
          <SelectPrimitive.Value placeholder={placeholder} />
        </span>
        <SelectPrimitive.Icon asChild>
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform duration-fast ease-standard" />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>

      <SelectPrimitive.Portal>
        <SelectPrimitive.Content
          position="popper"
          sideOffset={4}
          className={cn(
            // Ширина списка равна ширине поля: иначе длинный ключ модели
            // растягивал бы выпадашку шире формы.
            "z-50 max-h-72 w-[var(--radix-select-trigger-width)] overflow-hidden",
            "rounded-lg border border-border bg-popover text-popover-foreground",
            "data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95",
            "data-[state=closed]:animate-out data-[state=closed]:fade-out-0",
          )}
        >
          <SelectPrimitive.Viewport className="p-1">
            {emptyOption ? <Item value={EMPTY_VALUE} label={emptyOption} /> : null}
            {options.map((option) => (
              <Item
                key={option.value}
                value={option.value}
                label={option.label}
                disabled={option.disabled}
              />
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}

/** Пункт списка: галочка у выбранного, тихая подсветка под курсором. */
function Item({ value, label, disabled }: { value: string; label: string; disabled?: boolean }) {
  return (
    <SelectPrimitive.Item
      value={value}
      disabled={disabled}
      title={label}
      className={cn(
        "relative flex cursor-pointer select-none items-center gap-2 rounded-sm py-1.5 pl-7 pr-3 text-14",
        "overflow-hidden outline-none transition-colors duration-fast ease-standard",
        "data-[highlighted]:bg-rm-gray-1 data-[state=checked]:font-medium",
        "data-[disabled]:pointer-events-none data-[disabled]:opacity-40",
      )}
    >
      <SelectPrimitive.ItemIndicator className="absolute left-2 flex items-center">
        <Check className="h-3.5 w-3.5 text-foreground" />
      </SelectPrimitive.ItemIndicator>
      {/* Полное название остаётся в подсказке: обрезанный ключ модели без
          неё не прочитать. */}
      <SelectPrimitive.ItemText className="min-w-0 flex-1 truncate">
        {label}
      </SelectPrimitive.ItemText>
    </SelectPrimitive.Item>
  );
}
