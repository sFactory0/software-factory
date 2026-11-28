import { getIngressSummary } from "@/services/ingress";

export const dynamic = "force-dynamic";

export async function GET() {
	const summary = await getIngressSummary();
	return Response.json(summary);
}
