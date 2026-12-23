/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The build lands inside the Python package, so `gisele serve` serves it.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../api/src/gisele/api/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 2000,
  },
  server: {
    proxy: { "/api": "http://127.0.0.1:8765" },
  },
});
