import { proxyControlPlaneRequest, readSupersedeFlag } from "@/lib/control-plane";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function POST(request: Request) {
  const supersede = await readSupersedeFlag(request);
  return proxyControlPlaneRequest("/api/dashboard/deploy", {
    method: "POST",
    body: JSON.stringify(supersede ? { target: "apex", supersede: true } : { target: "apex" }),
    signal: request.signal,
  });
}
