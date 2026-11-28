import { getServicesHealth } from "@/services/bootstrap";

export const dynamic = "force-dynamic";

export async function GET() {
  const health = await getServicesHealth();
  return Response.json({
    ...health,
    resources_commit: process.env.NEXT_PUBLIC_RESOURCES_COMMIT?.trim() || null,
  });
}
