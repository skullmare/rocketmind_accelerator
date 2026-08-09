import { resolveAssetUrl } from "@/lib/api";
import { cn, initials } from "@/lib/utils";

/**
 * Аватарка агента по разделу 6.3.4 дизайн-системы Rocketmind.
 *
 * Лицо агента — главное, что отличает одного специалиста от другого, поэтому
 * картинка показывается без подложки: ни серого круга, ни фирменной заливки
 * под ней нет, и изображение вписывается целиком (`object-contain`), а не
 * обрезается по кругу. Заливка и бордер остаются только у запасного варианта
 * с инициалами — там без поверхности читать нечего.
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
    xs: "h-8 w-8 text-12",
    sm: "h-10 w-10 text-14",
    md: "h-12 w-12 text-16",
    lg: "h-16 w-16 text-18",
  } as const;

  // Картинку отдаёт API, а он присылает путь без домена — достраиваем.
  // Если «думающая» аватарка не загружена, показываем обычную: пропадать
  // на время работы агента лицо не должно.
  const source = resolveAssetUrl(thinking ? (thinkingUrl ?? avatarUrl) : avatarUrl);

  return (
    <div
      className={cn(
        "relative flex shrink-0 items-center justify-center rounded-full",
        sizes[size],
        source
          ? "bg-transparent"
          : "overflow-hidden border border-border bg-rm-gray-1 font-mono uppercase text-muted-foreground",
        thinking && "animate-pulse-ring",
        thinking && !source && "ring-1 ring-primary",
      )}
      // Фирменный цвет агента задаётся в админке и красит только подложку
      // инициалов: под картинкой заливки быть не должно.
      style={
        accentColor && !source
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
        <img src={source} alt={name} className="h-full w-full object-contain" />
      ) : (
        initials(name)
      )}
    </div>
  );
}
