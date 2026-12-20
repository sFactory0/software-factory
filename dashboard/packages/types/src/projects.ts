import { z } from "zod";
import { FactoryAppViewSchema } from "./apps";
import { VercelHostingSchema } from "./vercel";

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

export const CatalogFeatureSchema = z.object({
  id: z.string(),
  version: z.string(),
  package: z.string().nullable().optional(),
  requires: z.array(z.string()).optional().default([]),
  detectable: z.boolean().optional().default(false),
  provisionable: z.boolean().optional().default(false),
  verifiable: z.boolean().optional().default(false),
});

export const DetectedServiceSchema = z.object({
  feature: z.string(),
  adopted: z.boolean(),
  libraries: z.array(z.string()),
  files: z.array(z.string()),
});

export const UnrecognizedLibrarySchema = z.object({
  library: z.string(),
  suggested_feature: z.string().nullable().optional(),
  files: z.array(z.string()),
});

export const ProjectAdoptedEntrySchema = z.object({
  feature: z.string(),
  version: z.string(),
  verified_commit: z.string(),
  latest: z.string(),
  behind: z.boolean(),
});

export const ProjectStaleEntrySchema = z.object({
  feature: z.string(),
  version: z.string(),
  verified_commit: z.string(),
});

export const ProjectBehindEntrySchema = z.object({
  feature: z.string(),
  recorded: z.string(),
  latest: z.string(),
});

export const ProjectDetectionSchema = z.object({
  repository: z.string(),
  connected: z.boolean(),
  default_branch: z.string().nullable().optional(),
  commit: z.string().nullable().optional(),
  services: z.array(DetectedServiceSchema).optional().default([]),
  adopted: z.array(ProjectAdoptedEntrySchema).optional().default([]),
  stale: z.array(ProjectStaleEntrySchema).optional().default([]),
  behind: z.array(ProjectBehindEntrySchema).optional().default([]),
  unrecognized_libraries: z.array(UnrecognizedLibrarySchema).optional().default([]),
  legacy_entries: z.array(z.string()).optional().default([]),
  unknown_entries: z.array(z.string()).optional().default([]),
  feature_catalog: z.array(CatalogFeatureSchema).optional().default([]),
});

export const PlannedResourceSchema = z.object({
  feature: z.string(),
  kind: z.string(),
  name: z.string(),
  env_keys: z.string(),
});

export const AdoptionPreviewSchema = z.object({
  repo: z.string(),
  requested_features: z.array(z.string()),
  dependencies: z.array(z.string()),
  all_features: z.array(z.string()),
  provisionable_features: z.array(z.string()),
  unverified_features: z.array(z.string()),
  signup_emails: z.array(z.string()),
  signup_open: z.boolean().optional().default(true),
  resources: z.array(PlannedResourceSchema),
  exact_text: z.string(),
  sha256: z.string(),
});

export const ProjectResourceOutcomeSchema = z.object({
  feature: z.string(),
  kind: z.string(),
  name: z.string(),
  created: z.boolean(),
});

export const ProjectProvisionResultSchema = z.object({
  repo: z.string(),
  confirmed_features: z.array(z.string()),
  resource_plane_project: z.string(),
  resources: z.array(ProjectResourceOutcomeSchema).optional().default([]),
  added_keys: z.array(z.string()).optional().default([]),
  kept_keys: z.array(z.string()).optional().default([]),
  replaced_keys: z.array(z.string()).optional().default([]),
  wrote_staging_env: z.boolean(),
});

export const ProvisionReadinessSchema = z.object({
  ready: z.boolean(),
  missing: z.array(z.string()).optional().default([]),
});

export const ComparisonAreaSchema = z.object({
  area: z.string(),
  verdict: z.string(),
  reason: z.string(),
});

export const ComparisonProposalSchema = z.object({
  id: z.string(),
  area: z.string(),
  title: z.string(),
  criterion: z.string(),
  status: z.string(),
  issue_url: z.string().nullable().optional(),
});

export const ProjectComparisonSchema = z.object({
  compared_commit: z.string(),
  areas: z.array(ComparisonAreaSchema).optional().default([]),
  proposals: z.array(ComparisonProposalSchema).optional().default([]),
});

export const ComparisonLeakCheckSchema = z.object({
  passed: z.boolean(),
  refusals: z.array(z.string()).optional().default([]),
  warnings: z.array(z.string()).optional().default([]),
  notes: z.array(z.string()).optional().default([]),
});

export const ComparisonProposalPreviewSchema = z.object({
  repo: z.string(),
  proposal_id: z.string(),
  exact_text: z.string(),
  sha256: z.string(),
  leak_check: ComparisonLeakCheckSchema,
});

export const ProjectEnvironmentVariableSchema = z.object({
  name: z.string(),
  masked_value: z.string(),
});

export const ProjectEnvironmentSchema = z.object({
  name: z.string(),
  variables: z.array(ProjectEnvironmentVariableSchema).optional().default([]),
  error: z.string().nullable().optional(),
});

export const ProjectStatusSectionSchema = z.object({
  key: z.string(),
  title: z.string(),
  source: z.string(),
  state: z.string(),
  lines: z.array(z.string()).optional().default([]),
  error: z.string().nullable().optional(),
  facts: z.record(z.string(), z.unknown()).optional().default({}),
});

export const ProjectStatusSchema = z.object({
  repo: z.string(),
  sections: z.array(ProjectStatusSectionSchema).optional().default([]),
  next_action: z.string(),
});

export const ProjectDetailSchema = z.object({
  repo: z.string(),
  features: z.array(ProjectFeatureSchema),
  feature_catalog: z.array(CatalogFeatureSchema).optional().default([]),
  integration_apps: z.array(FactoryAppViewSchema).optional().default([]),
  provision_readiness: ProvisionReadinessSchema,
  comparison: ProjectComparisonSchema.nullable().optional(),
  environments: z.array(ProjectEnvironmentSchema).optional().default([]),
  vercel: VercelHostingSchema.nullable().optional(),
});

export const WorkflowStepSchema = z.object({
  id: z.string(),
  number: z.number(),
  title: z.string(),
  summary: z.string(),
  writes: z.string(),
  runs_in: z.string(),
});

export const ProjectWorkflowSchema = z.object({
  steps: z.array(WorkflowStepSchema),
  diagram: z.string(),
});

export const AdoptProjectSkillSchema = z.object({
  markdown: z.string(),
  sha256: z.string(),
  source_url: z.string(),
});

export type WorkflowStep = z.infer<typeof WorkflowStepSchema>;
export type ProjectWorkflow = z.infer<typeof ProjectWorkflowSchema>;
export type AdoptProjectSkill = z.infer<typeof AdoptProjectSkillSchema>;

export type ProjectFeature = z.infer<typeof ProjectFeatureSchema>;
export type Project = z.infer<typeof ProjectSchema>;
export type CatalogFeature = z.infer<typeof CatalogFeatureSchema>;
export type DetectedService = z.infer<typeof DetectedServiceSchema>;
export type UnrecognizedLibrary = z.infer<typeof UnrecognizedLibrarySchema>;
export type ProjectDetection = z.infer<typeof ProjectDetectionSchema>;
export type PlannedResource = z.infer<typeof PlannedResourceSchema>;
export type AdoptionPreview = z.infer<typeof AdoptionPreviewSchema>;
export type ProjectResourceOutcome = z.infer<typeof ProjectResourceOutcomeSchema>;
export type ProjectProvisionResult = z.infer<typeof ProjectProvisionResultSchema>;
export type ProvisionReadiness = z.infer<typeof ProvisionReadinessSchema>;
export type ComparisonArea = z.infer<typeof ComparisonAreaSchema>;
export type ComparisonProposal = z.infer<typeof ComparisonProposalSchema>;
export type ComparisonLeakCheck = z.infer<typeof ComparisonLeakCheckSchema>;
export type ComparisonProposalPreview = z.infer<typeof ComparisonProposalPreviewSchema>;
export type ProjectComparison = z.infer<typeof ProjectComparisonSchema>;
export type ProjectEnvironmentVariable = z.infer<typeof ProjectEnvironmentVariableSchema>;
export type ProjectEnvironment = z.infer<typeof ProjectEnvironmentSchema>;
export type ProjectStatusSection = z.infer<typeof ProjectStatusSectionSchema>;
export type ProjectStatus = z.infer<typeof ProjectStatusSchema>;
export type ProjectDetail = z.infer<typeof ProjectDetailSchema>;
