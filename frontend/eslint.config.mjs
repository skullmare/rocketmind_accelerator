import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

/**
 * Конфигурация ESLint (flat config).
 * `core-web-vitals` — правила App Router и доступности, где нарушения Core
 * Web Vitals считаются ошибками. Правила TypeScript лежат в отдельном
 * экспорте: без него плагин `@typescript-eslint` не подключается.
 */
const config = [
  ...nextVitals,
  ...nextTypescript,
  {
    rules: {
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
    },
  },
  { ignores: [".next/**", "node_modules/**", "next-env.d.ts"] },
];

export default config;
