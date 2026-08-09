import { resolveAssetUrl } from "@/lib/api";
import { cn, initials } from "@/lib/utils";

/**
 * Аватарка агента по разделу 6.3.4 дизайн-системы Rocketmind.
 *
 * Форма круглая, всегда с бордером и всегда с fallback: если изображение не
 * задано в админ-панели, показываются инициалы на тихой поверхности — пустого
 * или битого `<img>` пользователь увидеть не должен.
 *
 * У каждого агента две картинки: обычная и для состояния работы. Пока агент
 * работает, аватар пульсирует жёлтым — это единственный индикатор активности,
 * который занимает площадь на экране.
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
  size?: "xs" | "sm" | "md" | "lg";
  accentColor?: string | null;
}) {
  const sizes = {
    xs: "h-6 w-6 text-10",
    sm: "h-8 w-8 text-12",
    md: "h-10 w-10 text-14",
    lg: "h-12 w-12 text-16",
  } as const;

  // Картинку отдаёт API, а он присылает путь без домена — достраиваем.
  // Если «думающая» аватарка не загружена, показываем обычную: пропадать
  // на время работы агента лицо не должно.
  const source = resolveAssetUrl(thinking ? (thinkingUrl ?? avatarUrl) : avatarUrl);

  return (
    <div
      className={cn(
        "relative flex shrink-0 items-center justify-center overflow-hidden rounded-full",
        "border border-border bg-rm-gray-1 font-mono uppercase text-muted-foreground",
        sizes[size],
        thinking && "animate-pulse-ring ring-1 ring-primary",
      )}
      // Фирменный цвет агента задаётся в админке; текст поверх — тёмный,
      // как того требует правило контраста на цветной заливке.
      style={
        accentColor
          ? {
              backgroundColor: accentColor,
              color: "var(--primary-foreground)",
              borderColor: accentColor,
            }
          : undefined
      }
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
