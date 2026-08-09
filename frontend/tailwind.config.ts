import type { Config } from "tailwindcss";
import animate from "tailwindcss-animate";

/**
 * Дизайн-система Rocketmind, применённая к R-Accelerator.
 *
 * Источник правды — `resources/design/design-system.md` в репозитории
 * Rocketmind. Здесь только маппинг токенов на utility-классы Tailwind:
 * реальные значения живут в CSS-переменных (`src/app/globals.css`) и
 * переключаются вместе с темой, поэтому в компонентах не нужен `dark:`.
 *
 * Ключевые отличия от прежней локальной палитры:
 *   * нейтральная шкала — `rm-gray-{1..4}` с ролями (поверхность, hover,
 *     бордер, hover-бордер) вместо десятиступенчатой `ink`;
 *   * цвет задаётся ролью (`bg-card`, `text-muted-foreground`), а не оттенком;
 *   * акцентные шкалы из 5 уровней + 2 текстовых токена на каждый цвет;
 *   * скругления small-first (4/8/12px), тени отключены — стиль flat.
 *
 * Модификаторы прозрачности (`bg-primary/10`) к токенам-переменным не
 * применяются: для полупрозрачных подложек есть `rm-gray-alpha-*`, для
 * цветных фонов — уровни `900/700/500` акцентных шкал.
 */

/** Акцентная шкала: 5 уровней фона + 2 токена текста поверх них. */
const accentScale = (name: string) => ({
  100: `var(--rm-${name}-100)`,
  300: `var(--rm-${name}-300)`,
  500: `var(--rm-${name}-500)`,
  700: `var(--rm-${name}-700)`,
  900: `var(--rm-${name}-900)`,
  fg: `var(--rm-${name}-fg)`,
  "fg-subtle": `var(--rm-${name}-fg-subtle)`,
});

const config: Config = {
  darkMode: ["class"],
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Семантические токены shadcn — основной способ красить интерфейс.
        background: "var(--background)",
        foreground: "var(--foreground)",
        card: { DEFAULT: "var(--card)", foreground: "var(--card-foreground)" },
        popover: { DEFAULT: "var(--popover)", foreground: "var(--popover-foreground)" },
        primary: {
          DEFAULT: "var(--primary)",
          foreground: "var(--primary-foreground)",
          hover: "var(--primary-hover)",
          active: "var(--primary-active)",
        },
        secondary: { DEFAULT: "var(--secondary)", foreground: "var(--secondary-foreground)" },
        muted: { DEFAULT: "var(--rm-gray-1)", foreground: "var(--muted-foreground)" },
        accent: { DEFAULT: "var(--rm-gray-2)", foreground: "var(--accent-foreground)" },
        destructive: {
          DEFAULT: "var(--destructive)",
          foreground: "var(--destructive-foreground)",
        },
        border: "var(--border)",
        input: "var(--input)",
        ring: "var(--ring)",

        // Нейтральная шкала: уровень = роль, а не оттенок.
        "rm-gray": {
          1: "var(--rm-gray-1)",
          2: "var(--rm-gray-2)",
          3: "var(--rm-gray-3)",
          4: "var(--rm-gray-4)",
          "fg-sub": "var(--rm-gray-fg-sub)",
          "fg-main": "var(--rm-gray-fg-main)",
          "alpha-100": "var(--rm-gray-alpha-100)",
          "alpha-200": "var(--rm-gray-alpha-200)",
          "alpha-400": "var(--rm-gray-alpha-400)",
          "alpha-600": "var(--rm-gray-alpha-600)",
          "alpha-800": "var(--rm-gray-alpha-800)",
        },

        // Акцентные шкалы. Жёлтый — единственный брендовый акцент,
        // остальные категориальные: статусы, теги, графики.
        yellow: accentScale("yellow"),
        violet: accentScale("violet"),
        terracotta: accentScale("terracotta"),
        sky: accentScale("sky"),
        pink: accentScale("pink"),
        blue: accentScale("blue"),
        red: accentScale("red"),
        green: accentScale("green"),

        sidebar: {
          DEFAULT: "var(--sidebar)",
          foreground: "var(--sidebar-foreground)",
          primary: "var(--sidebar-primary)",
          "primary-foreground": "var(--sidebar-primary-foreground)",
          accent: "var(--sidebar-accent)",
          "accent-foreground": "var(--sidebar-accent-foreground)",
          border: "var(--sidebar-border)",
          ring: "var(--sidebar-ring)",
        },
      },

      fontFamily: {
        // Roboto Condensed uppercase — заголовки H1–H5.
        heading: ["var(--font-heading)", "sans-serif"],
        // Loos Condensed uppercase — однострочные UI-лейблы: кнопки,
        // навигация, бейджи, табы. Только control-текст, не абзацы.
        mono: ["var(--font-label)", "sans-serif"],
        // Roboto Mono — код, технические подписи, токены.
        caption: ["var(--font-caption)", "monospace"],
        // Roboto — весь читаемый текст.
        sans: ["var(--font-body)", "system-ui", "sans-serif"],
        body: ["var(--font-body)", "system-ui", "sans-serif"],
      },

      // Размерная шкала DS (золотое сечение от 12px). Произвольных
      // размеров вне шкалы в интерфейсе быть не должно.
      fontSize: {
        10: ["0.625rem", { lineHeight: "1.4" }],
        12: ["0.75rem", { lineHeight: "1.4" }],
        14: ["0.875rem", { lineHeight: "1.5" }],
        16: ["1rem", { lineHeight: "1.618" }],
        18: ["1.125rem", { lineHeight: "1.2" }],
        19: ["1.1875rem", { lineHeight: "1.5" }],
        20: ["1.25rem", { lineHeight: "1.32" }],
        24: ["1.5rem", { lineHeight: "1.2" }],
        25: ["1.5625rem", { lineHeight: "1.32" }],
        28: ["1.75rem", { lineHeight: "1.16" }],
        30: ["1.875rem", { lineHeight: "1.05" }],
        32: ["2rem", { lineHeight: "1.1" }],
        40: ["2.5rem", { lineHeight: "1.0" }],
        52: ["3.25rem", { lineHeight: "1.05" }],
        80: ["5rem", { lineHeight: "1.0" }],
      },

      lineHeight: {
        none: "1",
        tight: "1.05",
        snug: "1.1",
        normal: "1.2",
        relaxed: "1.3",
        copy: "1.5",
        body: "1.618",
      },

      // Small-first: контролы 4px, поверхности 8px, крупные карточки 12px.
      borderRadius: {
        none: "0",
        sm: "0.25rem",
        DEFAULT: "0.25rem",
        md: "0.25rem",
        lg: "0.5rem",
        xl: "0.75rem",
        "2xl": "0.75rem",
        "3xl": "1rem",
        full: "624.9375rem",
      },

      // Flat-стиль: глубина передаётся фоном, бордером и отступами.
      boxShadow: {
        none: "none",
        sm: "none",
        DEFAULT: "none",
        md: "none",
        lg: "none",
        xl: "none",
        "2xl": "none",
        // Единственный допустимый эффект — акцентное свечение
        // на интерактивных состояниях.
        "glow-yellow": "var(--glow-yellow)",
        "glow-violet": "var(--glow-violet)",
        "glow-subtle": "var(--glow-subtle)",
      },

      transitionDuration: {
        instant: "50ms",
        fast: "100ms",
        base: "200ms",
        smooth: "300ms",
        enter: "400ms",
      },

      transitionTimingFunction: {
        standard: "cubic-bezier(0.4, 0, 0.2, 1)",
        enter: "cubic-bezier(0, 0, 0.2, 1)",
        exit: "cubic-bezier(0.4, 0, 1, 1)",
        spring: "cubic-bezier(0.34, 1.56, 0.64, 1)",
      },

      keyframes: {
        "fade-in": {
          from: { opacity: "0", transform: "translateY(4px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        "pulse-ring": {
          "0%": { boxShadow: "0 0 0 0 rgba(255, 204, 0, 0.5)" },
          "70%": { boxShadow: "0 0 0 10px rgba(255, 204, 0, 0)" },
          "100%": { boxShadow: "0 0 0 0 rgba(255, 204, 0, 0)" },
        },
        shimmer: {
          from: { backgroundPosition: "200% 0" },
          to: { backgroundPosition: "-200% 0" },
        },
      },

      animation: {
        "fade-in": "fade-in 0.2s cubic-bezier(0, 0, 0.2, 1)",
        "pulse-ring": "pulse-ring 2s infinite",
        shimmer: "shimmer 1.5s ease-in-out infinite",
      },
    },
  },
  plugins: [animate],
};

export default config;
