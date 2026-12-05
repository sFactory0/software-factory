"use client";

import { ProjectsPage } from "@/components/projects-page";
import { useProjects } from "@/hooks/use-projects";

export default function ProjectsRoute() {
  const { projects, error } = useProjects();
  return <ProjectsPage projects={projects} error={error} />;
}
