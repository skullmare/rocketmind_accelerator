"use client";

import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * Кнопка по разделу 6.1 дизайн-системы Rocketmind.
 *
 * Вариант и размер — ортогональные оси: вариант задаёт стиль, размер —
 * контекст (форма → md, компактный UI → sm, inline в карточке → xs).
 * Текст кнопки — категория Label: Loos Condensed, uppercase, tracking 0.08em;
 * это однострочный контрол, а не абзац.
 *
 * Скругление 4px, теней нет — стиль flat.
 *
 * Выключенное состояние: у залитых цветом вариантов заливка заменяется на
 * тихую поверхность, у остальных гасится прозрачностью. Просто приглушить
 * прозрачностью жёлтую кнопку нельзя: на тёмном фоне полупрозрачный жёлтый
 * превращается в грязно-оливковое пятно, а тёмный текст на нём почти
 * пропадает. Выключенная кнопка должна выглядеть выключенной, а не сломанной.
 */
const DISABLED_FILLED =
  "disabled:border-border disabled:bg-rm-gray-1 disabled:text-muted-foreground";

/**
 * Оптическая поправка иконки рядом с подписью.
 *
 * Flex центрирует иконку и строку по их коробкам, но подпись набрана
 * заглавными: место под выносные элементы снизу остаётся пустым, и центр
 * букв оказывается выше центра строки. Геометрически всё ровно, а глаз
 * видит съехавшую вниз иконку — поэтому её поднимают на полпикселя.
 */
const ICON_NUDGE = "[&_svg]:-translate-y-[0.5px]";

const buttonVariants = cva(
  cn(
    "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap",
    "rounded-sm border border-transparent font-mono uppercase tracking-[0.08em]",
    "transition-all duration-fast ease-standard",
    "focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring",
    "disabled:pointer-events-none",
    "[&_svg]:pointer-events-none [&_svg]:shrink-0",
  ),
  {
    variants: {
      variant: {
        // Главный CTA — единственное место, где жёлтый занимает площадь.
        // Одна такая кнопка на экран или секцию.
        primary: cn(
          "bg-primary text-primary-foreground hover:bg-primary-hover active:bg-primary-active",
          DISABLED_FILLED,
        ),
        // Вторичный CTA: инверсия по теме, затемнение прозрачностью.
        secondary: cn(
          "bg-secondary text-secondary-foreground hover:opacity-[0.88] active:opacity-[0.76]",
          DISABLED_FILLED,
        ),
        // Третичное, тихое действие — нейтральный filled без инверсии.
        ghost: cn(
          "border-border bg-rm-gray-1 text-foreground hover:bg-rm-gray-2 active:bg-rm-gray-3",
          "disabled:text-muted-foreground",
        ),
        // Нейтральный вариант: фильтры, чипы-выборы, состояния on/off.
        outline: cn(
          "border-border bg-card text-foreground hover:border-rm-gray-4 hover:bg-rm-gray-1",
          "disabled:text-muted-foreground",
        ),
        // Опасное действие. Всегда с подтверждением.
        destructive: cn(
          "bg-red-900 text-red-fg-subtle hover:bg-red-700 active:bg-red-500",
          "focus-visible:ring-destructive",
          DISABLED_FILLED,
        ),
        link: "text-foreground underline-offset-4 hover:underline disabled:opacity-40",
      },
      size: {
        xs: cn("h-7 px-3 text-12", ICON_NUDGE),
        sm: cn("h-8 px-3 text-12", ICON_NUDGE),
        md: cn("h-10 px-4 text-14", ICON_NUDGE),
        lg: cn("h-12 px-6 text-16", ICON_NUDGE),
        // Кнопки без подписи: там иконка и есть содержимое, поправка не нужна.
        icon: "h-10 w-10 p-0",
        "icon-sm": "h-8 w-8 p-0",
      },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return (
      <Comp className={cn(buttonVariants({ variant, size }), className)} ref={ref} {...props} />
    );
  },
);
Button.displayName = "Button";

export { buttonVariants };
