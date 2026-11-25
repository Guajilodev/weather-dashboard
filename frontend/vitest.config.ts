import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/**
 * Test config for the frontend.
 *
 * `node` is the environment on purpose: no component here needs a real DOM. The chat
 * assertions render through react-dom/server, which is the same code path React runs
 * on the client for the markup itself, and it keeps the suite free of a browser
 * emulation layer (jsdom is not installed and is not needed). Interaction-only rules —
 * Enter to send, focus, scroll position — are therefore not covered here, and the
 * suite does not claim they are.
 *
 * No aliases are declared because vite.config.ts declares none either: the app imports
 * by relative path. The React plugin is repeated rather than inherited so JSX in the
 * app's .tsx sources is transformed exactly the way the build transforms it, and the
 * build's manualChunks/proxy settings stay out of the test run.
 */
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "node",
    include: ["tests/**/*.test.ts"],
    // Each file gets a fresh module registry: the api tests replace globals, and a
    // shared module instance would leak one file's fetch stub into another's.
    isolate: true,
  },
});
