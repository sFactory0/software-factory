import { listProjects } from "@/services/projects";
import { getIngressSummary } from "@/services/ingress";
import DashboardHome from "./dashboard-home";

export const dynamic = "force-dynamic";

export default async function Page() {
  const [projects, ingressSummary] = await Promise.all([
    listProjects().catch(() => []),
    getIngressSummary().catch(() => null),
  ]);
  return (
    <DashboardHome
      initialProjects={projects}
      initialIngressSummary={ingressSummary}
    />
  );
}
