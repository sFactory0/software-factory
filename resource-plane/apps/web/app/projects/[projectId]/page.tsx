import { getProject } from "@/services/projects";
import { listDatabases } from "@/services/databases";
import { listObjectStorages } from "@/services/storage";
import { resolveDefaultS3Endpoint } from "@/lib/runtime-constants";
import ProjectDetailPage from "./project-detail-client";
import { notFound } from "next/navigation";

export const dynamic = "force-dynamic";

export default async function ProjectPage({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  const project = await getProject(projectId);
  if (!project) {
    notFound();
  }
  const databases = await listDatabases(project.id).catch(() => []);
  const storages = await listObjectStorages(project.id).catch(() => []);
  const s3Endpoint = resolveDefaultS3Endpoint(process.env);

  return (
    <ProjectDetailPage
      project={project}
      initialDatabases={databases}
      initialStorages={storages}
      s3Endpoint={s3Endpoint}
    />
  );
}
