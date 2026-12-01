import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The service serves the build under /ui from the package's static data, so the wheel and the image carry it.
export default defineConfig({
  base: "/ui/",
  plugins: [react()],
  build: {
    outDir: "../src/glineage/ui",
    emptyOutDir: true,
    assetsDir: "assets",
    // The Content Security Policy allows no inline script, so every script is a file.
    assetsInlineLimit: 0,
  },
  server: {
    proxy: { "/api": process.env.GLINEAGE_URL ?? "http://127.0.0.1:8000" },
  },
});
