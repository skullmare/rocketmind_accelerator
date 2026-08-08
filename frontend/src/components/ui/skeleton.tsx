import { cn } from "@/lib/utils";

/** Каркас загрузки: показывает форму будущего контента, а не спиннер. */
export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("skeleton", className)} />;
}
