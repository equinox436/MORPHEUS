import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Port 5183 matches the sidecar's CORS allow-list for the dev origin.
// fs.allow covers the repo root so the orb can import the dashboard's
// voice module (speak.js) instead of duplicating it.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5183,
    strictPort: true,
    fs: { allow: [".."] },
    // tauri dev's own watcher handles src-tauri; vite must not watch cargo's
    // target/ (locked .exe writes crash chokidar with EBUSY on Windows).
    watch: { ignored: ["**/src-tauri/**"] },
  },
  build: { outDir: "dist", target: "es2021" },
});
