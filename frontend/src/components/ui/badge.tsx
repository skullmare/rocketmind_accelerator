import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * Бейдж по разделу 6.1.1 дизайн-системы Rocketmind.
 *
 * Форма — `rounded-sm` (4px), не pill: дизайн-система flat, без теней и
 * скруглённых «пузырей». Шрифт — Loos Condensed, uppercase, tracking 0.04em.
 *
 * Цветных solid-бейджей в системе нет: всё цветное живёт в стиле `subtle`
 * (тихий фон уровня 900, бордер 700, текст fg-subtle), чтобы статусы читались,
 * но не перегружали экран. `neutral` — единственный нейтральный filled.
 *
 * Бейдж не несёт действия. Для кликабельных тегов — `Button outline xs`.
 */
const badgeVariants = cva(
  cn(
    "inline-flex items-center gap-1.5 whitespace-nowrap rounded-sm border px-2",
    "font-mono uppercase tracking-[0.04em]",
    "[&_svg]:pointer-events-none [&_svg]:shrink-0",
  ),
  {
    variants: {
      variant: {
        neutral: "border-border bg-rm-gray-1 text-muted-foreground",
        "yellow-subtle": "border-yellow-700 bg-yellow-900 text-yellow-fg-subtle",
        "violet-subtle": "border-violet-700 bg-violet-900 text-violet-fg-subtle",
        "sky-subtle": "border-sky-700 bg-sky-900 text-sky-fg-subtle",
        "terracotta-subtle": "border-terracotta-700 bg-terracotta-900 text-terracotta-fg-subtle",
        "pink-subtle": "border-pink-700 bg-pink-900 text-pink-fg-subtle",
        "blue-subtle": "border-blue-700 bg-blue-900 text-blue-fg-subtle",
        "red-subtle": "border-red-700 bg-red-900 text-red-fg-subtle",
        "green-subtle": "border-green-700 bg-green-900 text-green-fg-subtle",
      },
      size: {
        sm: "h-5 text-10",
        md: "h-6 text-12",
        lg: "h-7 text-14",
      },
    },
    defaultVariants: { variant: "neutral", size: "md" },
  },
);

export function Badge({
  className,
  variant,
  size,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ variant, size }), className)} {...props} />;
}

export { badgeVariants };
