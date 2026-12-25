/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The Python server (bin/motioncheck-app) serves dist/ and the /api routes. In development, `npm run dev` proxies /api
// to a server started with `bin/motioncheck-app --no-open --port 8765 --dev-token devtoken`.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false, chunkSizeWarningLimit: 2000 },
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8765" } },
  test: { environment: "node", include: ["src/**/*.test.ts", "src/**/*.test.tsx"] }, // Phase 15: the render test runs too
});
