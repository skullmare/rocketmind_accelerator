import { cn } from "@/lib/utils";
import { initials } from "@/lib/utils";

/**
 * Аватарка агента с состоянием «думает».
 *
 * У каждого агента две аватарки: обычная и для состояния работы. Если
 * изображения не заданы, показываются инициалы — интерфейс не должен
 * ломаться из-за незаполненного поля в админ-панели.
 */
export function AgentAvatar({
  name,
  avatarUrl,
  thinkingUrl,
  thinking = false,
  size = "md",
  accentColor,
}: {
  name: string;
  avatarUrl?: string | null;
  thinkingUrl?: string | null;
  thinking?: boolean;
  size?: "sm" | "md" | "lg";
  accentColor?: string | null;
}) {
  const sizes = {
    sm: "h-7 w-7 text-[11px]",
    md: "h-9 w-9 text-xs",
    lg: "h-12 w-12 text-sm",
  } as const;

  const source = thinking ? (thinkingUrl ?? avatarUrl) : avatarUrl;

  return (
    <div
      className={cn(
        "relative flex shrink-0 items-center justify-center overflow-hidden rounded-lg font-semibold",
        "bg-ink-900 text-white dark:bg-ink-100 dark:text-ink-900",
        sizes[size],
        // Пульсация показывает, что агент прямо сейчас работает.
        thinking && "animate-pulse-ring ring-2 ring-brand",
      )}
      style={accentColor ? { backgroundColor: accentColor, color: "#141417" } : undefined}
      title={name}
    >
      {source ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={source} alt={name} className="h-full w-full object-cover" />
      ) : (
        initials(name)
      )}
    </div>
  );
}
