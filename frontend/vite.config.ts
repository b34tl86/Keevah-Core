/// <reference types="vitest/config" />
import { readFileSync } from "node:fs";
import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// FastAPI serves the built files from frontend/dist on the same origin, so the session
// cookies, CSRF cookie and SSE stream work unchanged. In dev, Vite proxies to it instead.
const BACKEND = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

// The dashboard's own version, shown on About Keevah (src/app-version.d.ts). The server is released with the same
// number, so this is the installed version without asking the server.
const APP_VERSION = (JSON.parse(readFileSync(path.resolve(__dirname, "package.json"), "utf8")) as { version: string }).version;

export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: { __APP_VERSION__: JSON.stringify(APP_VERSION) },
  resolve: {
    alias: { "@": path.resolve(__dirname, "src") },
  },
  server: {
    host: "0.0.0.0",
    port: 5173,
    proxy: {
      "/api": { target: BACKEND, changeOrigin: false },
      "/auth": { target: BACKEND, changeOrigin: false },
      // An organisation's sign-in look and files (#22); the sign-in pages themselves stay Vite's.
      "^/o/[^/]+/(?:theme\\.css|look\\.json|logo/|font/)": { target: BACKEND, changeOrigin: false },
    },
  },
  build: {
    outDir: "dist",
    target: "es2022",
    sourcemap: false,
    // The CSP allows only same-origin scripts; the preload polyfill would be an inline script.
    modulePreload: { polyfill: false },
    // Font files stay files, however small: the CSP's font-src 'self' refuses data: URLs.
    assetsInlineLimit: (file) => (/\.woff2?$/.test(file) ? false : undefined),
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    // No stylesheets in tests, except ?url imports (src/theme/fonts.ts), so those give their URL rather than "".
    css: { include: [/\.css\?url$/] },
    restoreMocks: true,
  },
});
