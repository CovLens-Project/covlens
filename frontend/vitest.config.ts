import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// jsdom for component tests; automatic JSX so test files need no React import.
export default defineConfig({
  // The workspace package points "main" at a .ts file, which vite does not resolve by itself.
  resolve: { alias: { "@covlens/contracts": fileURLToPath(new URL("../packages/contracts/src/index.ts", import.meta.url)) } },
  esbuild: { jsx: "automatic" },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"], setupFiles: ["src/mocks/test-setup.ts"] },
});
