import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The built panel is served by the FastAPI app from server/static.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../server/static", emptyOutDir: true },
  server: { proxy: { "/api": "http://127.0.0.1:8100", "/health": "http://127.0.0.1:8100" } },
});
