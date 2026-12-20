import { proxyControlPlaneRequest } from "@/lib/control-plane";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/**
 * Submits a Staging Factory deploy of main. The browser sends only the explicit supersede
 * option; Deployment Backend pins the commit itself.
 */
export async function POST(request: Request) {
  const body = (await request.json().catch(() => null)) as { supersede?: unknown } | null;
  const payload: { supersede?: true } = {};
  if (body?.supersede === true) payload.supersede = true;
  return proxyControlPlaneRequest("/api/staging/deploy", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: request.signal,
  });
}
