import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

const SONNER_ENTRY_PATTERN = /(?:^|[\\/])sonner[\\/]dist[\\/]index\.mjs$/;
const SONNER_INSERT_CSS_PATTERN = /__insertCSS\("[\s\S]*?"\);/;

/**
 * 生产构建停用 Sonner 的运行时 `<style>` 注入：
 * 样式已在 `src/kit/styles/index.css` 中按 `@import "sonner/dist/styles.css" layer(components)` 静态引入，
 * 去掉重复的运行时注入后既节省包体，也不触发严格 `style-src 'self'` CSP 拦截。
 */
function stripSonnerRuntimeStyle(): Plugin {
  return {
    name: "strip-sonner-runtime-style",
    apply: "build",
    transform(code, id) {
      const cleanId = id.split("?", 1)[0];
      if (!SONNER_ENTRY_PATTERN.test(cleanId)) return null;
      if (!SONNER_INSERT_CSS_PATTERN.test(code)) {
        throw new Error(
          `sonner 运行时样式注入模式已变化（${cleanId}），请核对静态样式配置`,
        );
      }
      return {
        code: code.replace(SONNER_INSERT_CSS_PATTERN, ""),
        map: null,
      };
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), stripSonnerRuntimeStyle()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  cacheDir: "Temp/vite-cache",
  clearScreen: false,
  server: {
    host: "localhost",
    port: 17430,
    strictPort: true,
    watch: { ignored: ["**/src-tauri/**", "**/Temp/**"] },
  },
  build: { outDir: "Temp/web-dist" },
  test: {
    css: { include: [/\/src\/kit\/.*\.css\?raw$/] },
    environment: "happy-dom",
    // 关闭模块文件缓存，避免 import.meta.glob 沿用旧文件清单。
    fsModuleCache: false,
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/app/test-setup.ts"],
    coverage: { reportsDirectory: "Temp/coverage" },
  },
});
