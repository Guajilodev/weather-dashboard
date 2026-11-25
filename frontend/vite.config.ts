import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In the container nginx serves the build and proxies /api and /ws, so the
// browser always talks to a single origin. This proxy exists only for the
// optional `pnpm dev` workflow outside Docker.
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
    // Declared, not hidden: Ant Design alone is ~1.1 MB minified (347 kB gzip)
    // because it ships every component's styles. It is split into its own
    // long-lived chunk, so a change to the dashboard does not re-download it.
    // Making it smaller means importing per-component styles or dropping to a
    // lighter UI kit, which is a product decision, not a build tweak.
    chunkSizeWarningLimit: 1200,
    rollupOptions: {
      output: {
        // Without this the whole app ships as one 1.6 MB chunk. Splitting by
        // vendor keeps the UI kit and the chart library in long-lived caches
        // that survive changes to our own code.
        //
        // A function-based split by package path was tried and produced
        // "Circular chunk: antd -> vendor -> antd", so the grouping is explicit
        // instead: two vendor chunks, no cycles. React rides along in the antd
        // chunk; it changes as rarely as the UI kit does.
        manualChunks: {
          antd: ["antd", "@ant-design/icons"],
          charts: ["recharts"],
        },
      },
    },
  },
});
