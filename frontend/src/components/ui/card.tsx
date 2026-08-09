import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * Карточка по разделу 6.3 дизайн-системы Rocketmind.
 *
 * Поверхность с контентом внутри — скругление 8px (`rounded-lg`), фон `--card`,
 * бордер `--border`. Теней нет: иерархия строится на разнице фонов карточки и
 * страницы, бордере и отступах.
 *
 * `interactive` включает hover-состояние — только для карточек, которые
 * действительно ведут куда-то по клику.
 */
export function Card({
  className,
  interactive = false,
  ...props
}: React.HTMLAttributes<HTMLDivElement> & { interactive?: boolean }) {
  return (
    <div
      className={cn(
        "rounded-lg border border-border bg-card text-card-foreground",
        interactive &&
          "cursor-pointer transition-colors duration-fast ease-standard hover:border-muted-foreground",
        className,
      )}
      {...props}
    />
  );
}

export function CardHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("border-b border-border p-5", className)} {...props} />;
}

/** Заголовок карточки — H4 по типографике DS: Roboto Condensed, uppercase. */
export function CardTitle({ className, ...props }: React.HTMLAttributes<HTMLHeadingElement>) {
  return (
    <h3
      className={cn(
        "font-heading text-18 font-bold uppercase tracking-[-0.01em] text-foreground",
        className,
      )}
      {...props}
    />
  );
}

export function CardDescription({ className, ...props }: React.HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn("mt-1 text-14 text-muted-foreground", className)} {...props} />;
}

export function CardContent({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("p-5", className)} {...props} />;
}
