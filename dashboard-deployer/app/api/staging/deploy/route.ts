import { proxyControlPlaneRequest, readSupersedeFlag } from "@/lib/control-plane";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/**
 * Submits a Preview Factory deploy of main. The browser sends only the explicit supersede
 * option; Deployment Backend pins the commit itself.
 */
export async function POST(request: Request) {
  const supersede = await readSupersedeFlag(request);
  return proxyControlPlaneRequest("/api/staging/deploy", {
    method: "POST",
    body: supersede ? JSON.stringify({ supersede: true }) : undefined,
    signal: request.signal,
  });
}
