import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The FastAPI backend (backend/: `.venv/bin/uvicorn app.main:app`) listens on 127.0.0.1:8000.
// All browser calls use relative /api URLs and are proxied, so no CORS configuration is needed.
const API_TARGET = "http://127.0.0.1:8000";

const apiProxy = {
  "/api": { target: API_TARGET, changeOrigin: false },
};

export default defineConfig({
  plugins: [react()],
  server: {
    host: "localhost",
    port: 5173,
    strictPort: true,
    proxy: apiProxy,
  },
  preview: {
    host: "localhost",
    port: 4173,
    strictPort: true,
    proxy: apiProxy,
  },
  build: {
    outDir: "dist",
    sourcemap: false,
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    restoreMocks: true,
    unstubGlobals: true,
    include: ["src/**/*.test.{ts,tsx}"],
    // Deterministic local time zone for date formatting (tests that need others pass timeZone explicitly).
    env: { TZ: "Asia/Kolkata" },
  },
});
