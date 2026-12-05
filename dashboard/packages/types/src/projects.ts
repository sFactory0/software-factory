import { z } from "zod";

/** One verified Factory Feature of a connected project, from `GET /api/projects`. */
export const ProjectFeatureSchema = z.object({
  id: z.string(),
  version: z.string(),
  verified_commit: z.string(),
});

/** A connected Factory Project and its recorded feature inventory. */
export const ProjectSchema = z.object({
  repo: z.string(),
  features: z.array(ProjectFeatureSchema),
});

export const ProjectsSchema = z.array(ProjectSchema);

export type ProjectFeature = z.infer<typeof ProjectFeatureSchema>;
export type Project = z.infer<typeof ProjectSchema>;
