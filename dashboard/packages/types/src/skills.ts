import { z } from "zod";

/** One file in a Shared Agent Skill under `config/skills/`; binary files are listed but not editable. */
export const SkillFileSchema = z.object({
  path: z.string(),
  name: z.string(),
  content: z.string().nullable(),
  binary: z.boolean(),
  size: z.number().int().nonnegative(),
});
export type SkillFile = z.infer<typeof SkillFileSchema>;

export const SkillSchema = z.object({
  name: z.string(),
  files: z.array(SkillFileSchema),
});
export type Skill = z.infer<typeof SkillSchema>;

/** The operator-only Shared Agent Skills view from one GitHub `config` repository snapshot. */
export const SkillsViewSchema = z.object({
  repository: z.string(),
  path: z.string(),
  branch: z.string(),
  head_sha: z.string(),
  seeded: z.boolean(),
  validation_errors: z.array(z.string()),
  skills: z.array(SkillSchema),
});
export type SkillsView = z.infer<typeof SkillsViewSchema>;

export const SkillsCommitChangeSchema = z.object({
  path: z.string(),
  content: z.string().nullable(),
  deleted: z.boolean(),
});
export type SkillsCommitChange = z.infer<typeof SkillsCommitChangeSchema>;

export const SkillsCommitRequestSchema = z.object({
  skill: z.string(),
  message: z.string(),
  expected_head_sha: z.string(),
  changes: z.array(SkillsCommitChangeSchema),
});
export type SkillsCommitRequest = z.infer<typeof SkillsCommitRequestSchema>;
