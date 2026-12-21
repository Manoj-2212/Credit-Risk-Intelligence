import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the API runs separately (python -m cri serve) and is proxied.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
  build: { outDir: "dist", chunkSizeWarningLimit: 1200 },
});
