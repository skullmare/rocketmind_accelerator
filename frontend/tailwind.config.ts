import type { Config } from "tailwindcss";
import animate from "tailwindcss-animate";

/**
 * Дизайн-система R-Accelerator.
 *
 * Палитра строится на трёх корпоративных цветах: #fc0 (акцент), чёрный и белый.
 * Производные оттенки заданы шкалами `brand` и `ink`, чтобы интерфейс оставался
 * узнаваемым, но не превращался в жёлтое пятно: акцент используется точечно —
 * действия, активные состояния, индикаторы работы агентов.
 */
const config: Config = {
  darkMode: ["class"],
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Корпоративный акцент и его производные.
        brand: {
          50: "#fffbeb",
          100: "#fff4c2",
          200: "#ffe985",
          300: "#ffdd47",
          400: "#ffd414",
          DEFAULT: "#ffcc00",
          500: "#ffcc00",
          600: "#d9ad00",
          700: "#a68400",
          800: "#735c00",
          900: "#403300",
        },
        // Нейтральная шкала от белого к чёрному.
        ink: {
          50: "#f7f7f8",
          100: "#ededf0",
          200: "#d8d8de",
          300: "#b8b8c2",
          400: "#8c8c99",
          500: "#6b6b78",
          600: "#4e4e59",
          700: "#3a3a42",
          800: "#232328",
          900: "#141417",
          950: "#0a0a0c",
        },
        success: "#16a34a",
        warning: "#f59e0b",
        danger: "#dc2626",
        info: "#2563eb",
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "monospace"],
      },
      borderRadius: {
        lg: "0.75rem",
        xl: "1rem",
        "2xl": "1.25rem",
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
          "100%": { transform: "translateX(100%)" },
        },
      },
      animation: {
        "fade-in": "fade-in 0.25s ease-out",
        "pulse-ring": "pulse-ring 2s infinite",
        shimmer: "shimmer 1.6s infinite",
      },
    },
  },
  plugins: [animate],
};

export default config;
