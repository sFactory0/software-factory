import type { NextConfig } from "next";
import { assertVercelDashboardBuild, loadWorkspaceEnv } from "./lib/env";

loadWorkspaceEnv();
assertVercelDashboardBuild();

const nextConfig: NextConfig = {
  // Vercel builds its own server bundle; standalone output is for the Factory Host image.
  output: process.env.VERCEL ? undefined : "standalone",
  transpilePackages: ["@dashboard/types"],
  // A Test Run's prepared build names its own directory inside the app so it never replaces the `.next` of a dev server (ADR 0187).
  distDir: process.env.FACTORY_DASHBOARD_DIST_DIR || ".next",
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
