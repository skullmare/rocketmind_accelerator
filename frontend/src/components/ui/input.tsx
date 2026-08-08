import * as React from "react";

import { cn } from "@/lib/utils";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <input
      ref={ref}
      className={cn(
        "flex h-10 w-full rounded-lg border border-ink-200 bg-white px-3 py-2 text-sm",
        "placeholder:text-ink-400 focus-visible:border-brand focus-visible:outline-none",
        "disabled:cursor-not-allowed disabled:opacity-50",
        "dark:border-ink-700 dark:bg-ink-900 dark:text-white",
        className,
      )}
      {...props}
    />
  ),
);
Input.displayName = "Input";

export const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.TextareaHTMLAttributes<HTMLTextAreaElement>
>(({ className, ...props }, ref) => (
  <textarea
    ref={ref}
    className={cn(
      "flex w-full rounded-lg border border-ink-200 bg-white px-3 py-2 text-sm",
      "placeholder:text-ink-400 focus-visible:border-brand focus-visible:outline-none",
      "disabled:cursor-not-allowed disabled:opacity-50",
      "dark:border-ink-700 dark:bg-ink-900 dark:text-white",
      className,
    )}
    {...props}
  />
));
Textarea.displayName = "Textarea";

export function Label({ className, ...props }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return (
    <label
      className={cn("mb-1.5 block text-sm font-medium text-ink-700 dark:text-ink-200", className)}
      {...props}
    />
  );
}
