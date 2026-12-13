import type { NextConfig } from "next";
import { loadWorkspaceEnv } from "./lib/env";

loadWorkspaceEnv();

const nextConfig: NextConfig = {
  // Vercel builds its own server bundle; standalone output is for the Factory Host image.
  output: process.env.VERCEL ? undefined : "standalone",
};

export default nextConfig;
