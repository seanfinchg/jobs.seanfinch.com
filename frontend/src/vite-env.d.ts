/// <reference types="vite/client" />

/** Injected at build time by vite.config.ts (scripts/build-info.ts). */
declare const __BUILD_INFO__: {
  version: string | null;
  commit: string | null;
  context: string;
  branch: string | null;
  label: string;
  builtAt: string;
};
