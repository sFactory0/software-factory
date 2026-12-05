"use client";

import { useEffect, useState } from "react";
import type { Project } from "@dashboard/types";
import { fetchProjects } from "@/lib/projects";

interface ProjectsState {
  projects: Project[] | null;
  error: string | null;
}

/** The connected Factory Projects, or null until the first load finishes. */
export function useProjects(): ProjectsState {
  const [state, setState] = useState<ProjectsState>({ projects: null, error: null });
  useEffect(() => {
    const controller = new AbortController();
    fetchProjects(controller.signal).then(
      (projects) => setState({ projects, error: null }),
      (error) => {
        if (controller.signal.aborted) return;
        setState({ projects: null, error: error instanceof Error ? error.message : String(error) });
      },
    );
    return () => controller.abort();
  }, []);
  return state;
}
