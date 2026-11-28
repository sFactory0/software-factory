import { getIngressSnapshot } from "@/services/ingress";
import IngressClient from "./ingress-client";

export const dynamic = "force-dynamic";

export default async function IngressPage() {
	const snapshot = await getIngressSnapshot();
	return <IngressClient initialSnapshot={snapshot} />;
}
