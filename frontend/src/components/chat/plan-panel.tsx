"use client";

/**
 * Живой план работы Alex — прямой аналог todo-листа агентных инструментов.
 * Пользователь видит, что уже сделано, что делается и что впереди.
 */

import { Check, Circle, Loader2, MinusCircle } from "lucide-react";

import type { PlanItem } from "@/lib/types";
import { cn } from "@/lib/utils";

export function PlanPanel({ items }: { items: PlanItem[] }) {
  if (items.length === 0) return null;

  const done = items.filter((item) => item.status === "done").length;

  return (
    <div className="my-3 rounded-xl border border-brand-200 bg-brand-50/60 p-4 dark:border-brand-900/50 dark:bg-brand-900/10">
      <div className="mb-3 flex items-center justify-between">
        <span className="text-[13px] font-semibold text-ink-800 dark:text-ink-100">
          План работы
        </span>
        <span className="text-xs font-medium text-ink-500 dark:text-ink-400">
          {done} из {items.length}
        </span>
      </div>

      <ol className="space-y-2">
        {items.map((item) => (
          <li key={item.id} className="flex items-start gap-2.5 text-[13px]">
            <PlanIcon status={item.status} />
            <span
              className={cn(
                "leading-snug",
                item.status === "done" && "text-ink-400 line-through dark:text-ink-500",
                item.status === "in_progress" && "font-medium text-ink-900 dark:text-white",
                item.status === "pending" && "text-ink-600 dark:text-ink-300",
                item.status === "skipped" && "text-ink-400 dark:text-ink-500",
              )}
            >
              {item.title}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

function PlanIcon({ status }: { status: PlanItem["status"] }) {
  const className = "mt-0.5 h-3.5 w-3.5 shrink-0";
  if (status === "done") return <Check className={cn(className, "text-success")} />;
  if (status === "in_progress")
    return <Loader2 className={cn(className, "animate-spin text-brand-600")} />;
  if (status === "skipped") return <MinusCircle className={cn(className, "text-ink-300")} />;
  return <Circle className={cn(className, "text-ink-300")} />;
}
