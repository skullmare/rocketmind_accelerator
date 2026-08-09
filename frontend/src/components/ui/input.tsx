import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * Поля ввода по разделам 6.2 и 6.2.1 дизайн-системы Rocketmind.
 *
 * Высоты совпадают с кнопками, поэтому инпут и кнопку можно поставить в одну
 * строку без подгонки. Фон — тихая поверхность `--rm-gray-1`, бордер
 * `--border`. Фокус меняет только цвет бордера на `--ring`: никаких теней,
 * колец и свечения.
 */
const fieldBase = cn(
  "w-full rounded-sm border border-border bg-rm-gray-1 text-foreground",
  "placeholder:text-muted-foreground",
  "transition-colors duration-fast ease-standard",
  "focus:border-ring focus:outline-none focus-visible:ring-0",
  "disabled:cursor-not-allowed disabled:opacity-40",
  "aria-[invalid=true]:border-destructive",
);

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <input ref={ref} className={cn(fieldBase, "h-10 px-4 text-14", className)} {...props} />
  ),
);
Input.displayName = "Input";

export const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.TextareaHTMLAttributes<HTMLTextAreaElement>
>(({ className, ...props }, ref) => (
  <textarea ref={ref} className={cn(fieldBase, "px-4 py-2.5 text-14", className)} {...props} />
));
Textarea.displayName = "Textarea";

/**
 * Выпадающий список. Нативный `<select>`, приведённый к тем же токенам,
 * что Input, — форма не должна распадаться на разные визуальные системы.
 */
export const Select = React.forwardRef<
  HTMLSelectElement,
  React.SelectHTMLAttributes<HTMLSelectElement>
>(({ className, ...props }, ref) => (
  <select ref={ref} className={cn(fieldBase, "h-10 px-4 text-14", className)} {...props} />
));
Select.displayName = "Select";

/**
 * Подпись к полю — категория Label: Loos Condensed, uppercase,
 * tracking 0.08em, цвет `--muted-foreground` (структура поля из раздела 6.2).
 */
export function Label({ className, ...props }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return (
    <label
      className={cn(
        "mb-1.5 block font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground",
        className,
      )}
      {...props}
    />
  );
}

/** Текст ошибки под полем — категория Copy, цвет `--destructive`. */
export function FieldError({ className, ...props }: React.HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn("mt-1.5 text-12 text-destructive", className)} {...props} />;
}
