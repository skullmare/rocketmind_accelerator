import type { Metadata, Viewport } from "next";
import { Roboto, Roboto_Condensed, Roboto_Mono } from "next/font/google";
import localFont from "next/font/local";

import { Providers } from "@/components/providers";

import "./globals.css";

/**
 * Шрифты дизайн-системы Rocketmind (раздел 2.1).
 *
 * Роли разведены жёстко: Roboto Condensed — заголовки, Loos Condensed —
 * однострочные UI-лейблы (кнопки, навигация, бейджи), Roboto — читаемый
 * текст, Roboto Mono — код и технические подписи.
 */
const roboto = Roboto({
  subsets: ["latin", "cyrillic"],
  weight: ["400", "500"],
  variable: "--font-roboto",
  display: "swap",
});

const robotoCondensed = Roboto_Condensed({
  subsets: ["latin", "cyrillic"],
  weight: ["400", "700", "800"],
  variable: "--font-roboto-condensed",
  display: "swap",
});

const robotoMono = Roboto_Mono({
  subsets: ["latin", "cyrillic"],
  weight: ["400"],
  variable: "--font-roboto-mono",
  display: "swap",
});

/**
 * Loos Condensed поставляется файлом (не Google Fonts) — он лежит рядом,
 * в `src/fonts`. Fallback на Roboto Condensed задан в `--font-label`.
 */
const loosCondensed = localFont({
  src: "../fonts/LoosCond-Medium.woff2",
  weight: "500",
  style: "normal",
  variable: "--font-loos",
  display: "swap",
});

export const metadata: Metadata = {
  title: "R-Accelerator — AI-команда для развития бизнеса",
  description:
    "Alex и команда специализированных AI-агентов помогают запускать и развивать бизнес: от идеи и анализа рынка до финансовой модели и плана действий.",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  // Масштабирование не ограничиваем: запрет зума ломает доступность.
  // Цвет системной панели браузера следует за темой — иначе на телефоне
  // тёмный интерфейс обрамляла бы светлая полоса.
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#fafafa" },
    { media: "(prefers-color-scheme: dark)", color: "#0a0a0a" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="ru"
      className={`${roboto.variable} ${robotoCondensed.variable} ${robotoMono.variable} ${loosCondensed.variable}`}
      suppressHydrationWarning
    >
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
