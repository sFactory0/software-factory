import type { NextConfig } from "next";
import { parseAllowedDevOrigins } from "./lib/dev-origins";
import { loadWorkspaceEnv } from "./lib/env";

loadWorkspaceEnv();

const nextConfig: NextConfig = {
  output: "standalone",
  // Remote sandboxes and tunnels reach the dev server by a hostname other than
  // localhost; list those hostnames in NEXT_ALLOWED_DEV_ORIGINS.
  allowedDevOrigins: parseAllowedDevOrigins(process.env.NEXT_ALLOWED_DEV_ORIGINS),
};

export default nextConfig;
