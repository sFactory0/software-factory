import { proxyControlPlaneRequest } from "@/lib/control-plane";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function POST(request: Request, context: { params: Promise<{ deployId: string }> }) {
  const { deployId } = await context.params;
  if (!/^[A-Za-z0-9_-]+$/.test(deployId)) {
    return Response.json({ detail: "Invalid deploy ID." }, { status: 400 });
  }
  return proxyControlPlaneRequest(`/api/dashboard/deploy/${encodeURIComponent(deployId)}/retry`, {
    method: "POST", signal: request.signal,
  });
}
