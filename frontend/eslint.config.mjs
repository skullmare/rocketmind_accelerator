import next from "eslint-config-next";

/**
 * Конфигурация ESLint (flat config).
 * `eslint-config-next` в 16-й версии экспортирует готовый набор правил
 * для App Router, TypeScript и правил доступности.
 */
const config = [
  ...next,
  {
    rules: {
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
    },
  },
  { ignores: [".next/**", "node_modules/**", "next-env.d.ts"] },
];

export default config;
