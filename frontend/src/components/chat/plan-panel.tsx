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
    <div className="my-3 rounded-lg border border-yellow-700 bg-yellow-900 p-4">
      <div className="mb-3 flex items-center justify-between">
        <span className="font-mono text-12 uppercase tracking-[0.08em] text-yellow-fg-subtle">
          План работы
        </span>
        <span className="font-caption text-12 text-yellow-fg-subtle">
          {done} из {items.length}
        </span>
      </div>

      <ol className="space-y-2">
        {items.map((item) => (
          <li key={item.id} className="flex items-start gap-2.5 text-14">
            <PlanIcon status={item.status} />
            <span
              className={cn(
                "leading-copy",
                item.status === "done" && "text-muted-foreground line-through",
                item.status === "in_progress" && "font-medium text-foreground",
                item.status === "pending" && "text-foreground",
                item.status === "skipped" && "text-muted-foreground",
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
  if (status === "done") return <Check className={cn(className, "text-green-fg-subtle")} />;
  if (status === "in_progress")
    return <Loader2 className={cn(className, "animate-spin text-yellow-fg-subtle")} />;
  if (status === "skipped") return <MinusCircle className={cn(className, "text-rm-gray-4")} />;
  return <Circle className={cn(className, "text-rm-gray-4")} />;
}
