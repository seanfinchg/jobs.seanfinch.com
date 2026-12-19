import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { dirname, resolve } from "path";
import { fileURLToPath } from "url";
import { getBuildInfo } from "./scripts/build-info.ts";

const __dirname = dirname(fileURLToPath(import.meta.url));

// Version, commit and context for the footer, also served at /version.json.
const buildInfo = getBuildInfo();

function versionJsonPlugin(): Plugin {
  return {
    name: "version-json",
    apply: "build",
    generateBundle() {
      this.emitFile({
        type: "asset",
        fileName: "version.json",
        source: `${JSON.stringify(buildInfo, null, 2)}\n`,
      });
    },
  };
}

export default defineConfig({
  define: { __BUILD_INFO__: JSON.stringify(buildInfo) },
  plugins: [versionJsonPlugin(), react(), tailwindcss()],
  resolve: {
    alias: {
      "@": resolve(__dirname, "./src"),
    },
  },
  build: {
    // Netlify builds/deploys straight from this repo (no GitHub Pages
    // /docs convention anymore) -- the default dist/ is fine, and isn't
    // committed (see .gitignore).
    outDir: resolve(__dirname, "dist"),
    emptyOutDir: true,
  },
});
