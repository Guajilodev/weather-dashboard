import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In the container nginx serves the build and proxies /api and /ws, so the
// browser always talks to a single origin. This proxy exists only for the
// optional `npm run dev` workflow outside Docker.
export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": { target: "http://localhost:8000", changeOrigin: true },
      "/ws": { target: "ws://localhost:8000", ws: true },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    chunkSizeWarningLimit: 1200,
  },
});
