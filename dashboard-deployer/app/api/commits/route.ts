import { proxyControlPlaneRequest } from "@/lib/control-plane";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/** Reads the saved Commit Comparison. This route never causes a GitHub request. */
export async function GET(request: Request) {
  return proxyControlPlaneRequest("/api/commits", { signal: request.signal });
}
