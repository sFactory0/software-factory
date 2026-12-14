import { proxyControlPlaneRequest } from "@/lib/control-plane";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/**
 * Submits a Staging Factory deploy of main. The browser sends only the testing-worker option;
 * Deployment Backend pins the commit itself, so no client value can choose what is deployed.
 */
export async function POST(request: Request) {
  const body = (await request.json().catch(() => null)) as { with_testing_worker?: unknown } | null;
  return proxyControlPlaneRequest("/api/staging/deploy", {
    method: "POST",
    body: JSON.stringify({ with_testing_worker: body?.with_testing_worker === true }),
    signal: request.signal,
  });
}
