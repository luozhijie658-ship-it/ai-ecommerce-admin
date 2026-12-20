import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import { tanstackRouter } from "@tanstack/router-plugin/vite"
import react from "@vitejs/plugin-react-swc"
import { defineConfig } from "vite"

const frontendDir = path.resolve(import.meta.dirname, "../backend/app/frontend")

export default defineConfig(({ command }) => ({
  define: command === "build" ? { "import.meta.env.VITE_API_URL": '""' } : {},
  build: {
    outDir: frontendDir,
    emptyOutDir: true,
  },
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "./src"),
    },
  },
  plugins: [
    {
      name: "check-frontend-output",
      apply: "build",
      configResolved({ root, build }) {
        if (path.resolve(root, build.outDir) !== frontendDir) {
          throw new Error(
            "生产构建只允许输出到 backend/app/frontend/，请移除 --outDir 参数。",
          )
        }
      },
    },
    tanstackRouter({
      target: "react",
      autoCodeSplitting: true,
    }),
    react(),
    tailwindcss(),
  ],
}))
