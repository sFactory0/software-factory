import { proxyControlPlaneRequest } from "@/lib/control-plane";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/**
 * Submits a Staging Factory deploy of main. Deployment Backend pins the commit itself,
 * so the browser sends no body and cannot choose what is deployed.
 */
export async function POST(request: Request) {
  return proxyControlPlaneRequest("/api/staging/deploy", {
    method: "POST",
    signal: request.signal,
  });
}
