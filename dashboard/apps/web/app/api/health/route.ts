import { NextResponse } from "next/server";
import type { HealthCheckResponse } from "@dashboard/types";
import { loadWorkspaceEnv } from "@/lib/env";

export const dynamic = "force-dynamic";

export async function GET() {
  loadWorkspaceEnv();
  const instanceRole =
    process.env.FACTORY_INSTANCE_ROLE?.trim().toLowerCase() === "staging"
      ? "staging"
      : "live";
  const payload: HealthCheckResponse = {
    status: "ok",
    uptime: process.uptime(),
    timestamp: new Date().toISOString(),
    environment: process.env.NODE_ENV ?? "development",
    apps_base_domain: process.env.APPS_BASE_DOMAIN?.trim() || null,
    dashboard_commit:
      process.env.FACTORY_RELEASE_COMMIT?.trim() ||
      process.env.NEXT_PUBLIC_DASHBOARD_COMMIT?.trim() ||
      null,
    instance_role: instanceRole,
  };
  return NextResponse.json(payload);
}
