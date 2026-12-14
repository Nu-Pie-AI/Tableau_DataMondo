import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"
import react from "@vitejs/plugin-react"
import { defineConfig, type Plugin } from "vite"

const here = (path: string) => fileURLToPath(new URL(path, import.meta.url))
// The agent kit's web part, checked out next to this folder (see docs/platform.md).
const KIT = process.env.AGENT_KIT_WEB ?? "../../datamondo-agent-kit/web/src/index.ts"
// Locally the dev server sends API calls to the platform stand-in, as DataMondo would.
const platform = process.env.PLATFORM_ORIGIN ?? "http://127.0.0.1:8090"

// Development only: /dev-host plays DataMondo's /agents/tableau-builder page around the screen's frame,
// and serves what DataMondo's own domain serves every agent screen (its font and live theme).
const devHost: Plugin = {
  name: "datamondo-dev-host",
  apply: "serve",
  configureServer(server) {
    const file = (type: string, path: string) => (_req: unknown, res: { setHeader(k: string, v: string): void; end(b: string | Buffer): void }) => {
      res.setHeader("Content-Type", type)
      res.end(readFileSync(here(path)))
    }
    server.middlewares.use("/dev-host", file("text/html; charset=utf-8", "./dev-host/index.html"))
    server.middlewares.use("/assets/Inter.ttf", file("font/ttf", "./dev-host/assets/Inter.ttf"))
    server.middlewares.use("/agent-kit/theme.css", file("text/css; charset=utf-8", "./dev-host/theme.css"))
  },
}

export default defineConfig({
  base: "/agent-apps/tableau-builder/",
  plugins: [react(), devHost],
  resolve: { alias: [{ find: /^@datamondo\/agent-kit$/, replacement: here(KIT) }] },
  server: {
    port: 4480,
    strictPort: true,
    proxy: { "/api": platform },
  },
  build: { outDir: "dist", sourcemap: true },
})
