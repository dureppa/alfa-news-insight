import react from "@vitejs/plugin-react";
import { configDefaults, defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        timeout: 600_000,
        proxyTimeout: 600_000,
      },
    },
  },
  test: {
    exclude: [...configDefaults.exclude, "**/tests/e2e/**"],
    environment: "jsdom",
    setupFiles: "./tests/setup.ts",
  },
});
