import { cn } from "@/lib/utils";

/**
 * Каркас загрузки по разделу 6.3.6 дизайн-системы Rocketmind.
 *
 * Не спиннер: элемент сразу занимает место будущего контента, поэтому при
 * подстановке данных ничего не прыгает. Форма скелетона должна повторять
 * форму реального содержимого — круглый аватар и круглый скелетон.
 *
 * Анимация shimmer и её отключение при `prefers-reduced-motion` живут в
 * классе `.skeleton` (globals.css).
 */
export function Skeleton({
  className,
  shape = "block",
}: {
  className?: string;
  /** line — строка текста, block — прямоугольник, circle — аватар. */
  shape?: "line" | "block" | "circle";
}) {
  return (
    <div
      className={cn(
        "skeleton",
        shape === "block" && "rounded-lg",
        shape === "circle" && "rounded-full",
        className,
      )}
    />
  );
}
