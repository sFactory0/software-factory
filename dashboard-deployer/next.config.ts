import type { NextConfig } from "next";
import { loadWorkspaceEnv } from "./lib/env";

loadWorkspaceEnv();

const nextConfig: NextConfig = {
  // Vercel builds its own server bundle; standalone output is for the Factory Host image.
  output: process.env.VERCEL ? undefined : "standalone",
  async headers() {
    return [
      {
        // Browsers revalidate this script when they check for a worker update, so a new offline-page version is not held back by HTTP caching (ADR 0213).
        source: "/sw.js",
        headers: [{ key: "Cache-Control", value: "no-cache, no-store, must-revalidate" }],
      },
    ];
  },
};

export default nextConfig;
