import { refreshCommitComparison } from "@/lib/control-plane";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/** Triggered only by the operator's Refresh click; this is the sole GitHub-contacting route. */
export async function POST(request: Request) {
  return refreshCommitComparison({ signal: request.signal });
}
