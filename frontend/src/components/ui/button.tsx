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
 */
const buttonVariants = cva(
  cn(
    "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap",
    "rounded-sm border border-transparent font-mono uppercase tracking-[0.08em]",
    "transition-all duration-fast ease-standard",
    "focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring",
    "disabled:pointer-events-none disabled:opacity-40",
    "[&_svg]:pointer-events-none [&_svg]:shrink-0",
  ),
  {
    variants: {
      variant: {
        // Главный CTA — единственное место, где жёлтый занимает площадь.
        // Одна такая кнопка на экран или секцию.
        primary:
          "bg-primary text-primary-foreground hover:bg-primary-hover active:bg-primary-active",
        // Вторичный CTA: инверсия по теме, затемнение прозрачностью.
        secondary:
          "bg-secondary text-secondary-foreground hover:opacity-[0.88] active:opacity-[0.76]",
        // Третичное, тихое действие — нейтральный filled без инверсии.
        ghost:
          "border-border bg-rm-gray-1 text-foreground hover:bg-rm-gray-2 active:bg-rm-gray-3",
        // Нейтральный вариант: фильтры, чипы-выборы, состояния on/off.
        outline: "border-border bg-card text-foreground hover:border-rm-gray-4 hover:bg-rm-gray-1",
        // Опасное действие. Всегда с подтверждением.
        destructive:
          "bg-red-900 text-red-fg-subtle hover:bg-red-700 active:bg-red-500 focus-visible:ring-destructive",
        link: "text-foreground underline-offset-4 hover:underline",
      },
      size: {
        xs: "h-7 px-3 text-12",
        sm: "h-8 px-3 text-12",
        md: "h-10 px-4 text-14",
        lg: "h-12 px-6 text-16",
        icon: "h-10 w-10 p-0",
        "icon-sm": "h-8 w-8 p-0",
      },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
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
