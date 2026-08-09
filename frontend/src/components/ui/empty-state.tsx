import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

/**
 * Единый вид пустых состояний: что это, почему пусто и что сделать.
 *
 * Иконка лежит на тихом жёлтом фоне (уровень 900 акцентной шкалы) с текстом
 * `fg-subtle` — так подсказка заметна, но жёлтый не занимает площадь.
 * Заголовок — H5 по типографике DS.
 */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center px-4 py-12 text-center sm:px-6 sm:py-16">
      <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-lg border border-yellow-700 bg-yellow-900 text-yellow-fg-subtle">
        <Icon className="h-6 w-6" />
      </div>
      <h3 className="h5 text-foreground">{title}</h3>
      <p className="mt-2 max-w-sm text-14 text-muted-foreground">{description}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}
