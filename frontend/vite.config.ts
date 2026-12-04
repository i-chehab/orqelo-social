/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

const backend = process.env.BACKEND_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [vue()],
  // Served under /social/ when embedded in Orqelo; override with VITE_BASE.
  base: process.env.VITE_BASE ?? "/",
  server: {
    port: 5173,
    proxy: {
      "/api": backend,
      "/oauth": backend,
    },
  },
  test: {
    environment: "jsdom",
  },
});
