import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = process.env.BENCH2PAPER_API_ORIGIN ?? "http://127.0.0.1:8000";
const proxy = {
  "/jobs": api,
  "/artifacts": api,
  "/health": api,
  "/demo-files": api,
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy },
  preview: { proxy },
});
