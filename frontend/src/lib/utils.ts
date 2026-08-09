import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

/** Объединяет классы Tailwind, разрешая конфликты в пользу последнего. */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

/** Человекочитаемый размер файла. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} КБ`;
  return `${(bytes / 1024 ** 2).toFixed(1)} МБ`;
}

/** Относительное время: «только что», «5 мин назад», «12 марта». */
export function formatRelative(iso: string): string {
  const date = new Date(iso);
  const diffMs = Date.now() - date.getTime();
  const minutes = Math.floor(diffMs / 60_000);

  if (minutes < 1) return "только что";
  if (minutes < 60) return `${minutes} мин назад`;

  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} ч назад`;

  const days = Math.floor(hours / 24);
  if (days < 7) return `${days} дн назад`;

  return date.toLocaleDateString("ru-RU", { day: "numeric", month: "long" });
}

/** Длительность в секундах → «1 мин 20 с». */
export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(0)} с`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} мин ${Math.round(seconds % 60)} с`;
}

/** Стоимость в долларах с разумной точностью. */
export function formatCost(usd: number): string {
  if (usd < 0.01) return "< $0.01";
  return `$${usd.toFixed(2)}`;
}

/**
 * Сумма в рублях.
 *
 * Точность подбирается под величину: баланс и пополнения показываются до
 * копеек, а стоимость одного вызова модели бывает меньше копейки — округлив
 * её до копеек, мы показали бы пользователю сплошные нули.
 */
export function formatRub(amount: number): string {
  const fractionDigits = Math.abs(amount) > 0 && Math.abs(amount) < 1 ? 4 : 2;
  return `${amount.toLocaleString("ru-RU", {
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  })} ₽`;
}

/** Количество токенов с разделителями разрядов. */
export function formatTokens(tokens: number): string {
  return tokens.toLocaleString("ru-RU");
}

/** Дата и время в местном формате — для журналов биллинга. */
export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Инициалы для аватарки-заглушки. */
export function initials(value: string): string {
  return value
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
}
