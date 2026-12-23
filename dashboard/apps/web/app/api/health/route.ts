import { NextResponse } from "next/server";
import type { HealthCheckResponse } from "@dashboard/types";
import { loadWorkspaceEnv } from "@/lib/env";
import { resolveInstanceRole } from "@/lib/instance-role";

export const dynamic = "force-dynamic";

export async function GET() {
  loadWorkspaceEnv();
  // No role default (ADR 0184): an unset role is an error with no instance_role, never a claimed Live Factory.
  const instanceRole = resolveInstanceRole();
  const payload: HealthCheckResponse = {
    status: instanceRole ? "ok" : "error",
    uptime: process.uptime(),
    timestamp: new Date().toISOString(),
    environment: process.env.NODE_ENV ?? "development",
    apps_base_domain: process.env.APPS_BASE_DOMAIN?.trim() || null,
    dashboard_commit:
      process.env.FACTORY_RELEASE_COMMIT?.trim() ||
      process.env.NEXT_PUBLIC_DASHBOARD_COMMIT?.trim() ||
      null,
    ...(instanceRole ? { instance_role: instanceRole } : {}),
  };
  return NextResponse.json(payload, { status: instanceRole ? 200 : 503 });
}
