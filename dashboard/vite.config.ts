import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// API target for `npm run dev` / `npm run preview`; override with PHANTOM_API.
const target = process.env.PHANTOM_API ?? "http://127.0.0.1:8765";

export default defineConfig({
  base: "/",
  plugins: [react()],
  server: { proxy: { "/api": { target, changeOrigin: true } } },
  preview: { proxy: { "/api": { target, changeOrigin: true } } },
  build: { outDir: "dist", assetsDir: "assets", emptyOutDir: true },
});
