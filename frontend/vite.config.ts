import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

function demoAssets(mode: string) {
  return {
    name: "gridloom-demo-assets",
    apply: "build" as const,
    generateBundle(this: { emitFile: (file: { type: "asset"; fileName: string; source: Buffer }) => void }) {
      if (mode !== "demo") return;
      const root = resolve(__dirname, "public-demo");
      const walk = (directory: string) => {
        for (const entry of readdirSync(directory)) {
          const path = join(directory, entry);
          if (statSync(path).isDirectory()) walk(path);
          else {
            this.emitFile({
              type: "asset",
              fileName: relative(root, path).replaceAll("\\", "/"),
              source: readFileSync(path),
            });
          }
        }
      };
      walk(root);
    },
  };
}

export default defineConfig(({ mode }) => ({
  plugins: [react(), demoAssets(mode)],
  resolve: {
    alias: {
      "@wasm-engine": resolve(
        __dirname,
        mode === "demo" ? "src/engine/wasmDuckdbStatic.ts" : "src/engine/wasmDuckdb.ts",
      ),
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: true } },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom"],
          charts: ["echarts/core", "echarts/charts", "echarts/components", "echarts/renderers"],
          flow: ["@xyflow/react"],
          table: ["@tanstack/react-table"],
        },
      },
    },
  },
}));
