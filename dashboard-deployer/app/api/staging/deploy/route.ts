import { proxyControlPlaneRequest } from "@/lib/control-plane";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/**
 * Submits a Staging Factory deploy of main. The browser sends only the testing-worker and
 * explicit supersede options; Deployment Backend pins the commit itself.
 */
export async function POST(request: Request) {
  const body = (await request.json().catch(() => null)) as {
    with_testing_worker?: unknown;
    supersede?: unknown;
  } | null;
  const payload: { with_testing_worker: boolean; supersede?: true } = {
    with_testing_worker: body?.with_testing_worker === true,
  };
  if (body?.supersede === true) payload.supersede = true;
  return proxyControlPlaneRequest("/api/staging/deploy", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: request.signal,
  });
}
