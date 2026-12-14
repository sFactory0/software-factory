import { z } from "zod";

export const ScratchpadSectionSchema = z.enum(["raw"]);
export type ScratchpadSection = z.infer<typeof ScratchpadSectionSchema>;

export const ScratchpadNoteSummaryViewSchema = z.object({
  section: ScratchpadSectionSchema.optional().default("raw"),
  filename: z.string(),
  slug: z.string(),
  path: z.string(),
  title: z.string(),
  sha: z.string(),
  size: z.number().int().optional().default(0),
});
export type ScratchpadNoteSummaryView = z.infer<typeof ScratchpadNoteSummaryViewSchema>;

/** The Raw Notes in the Factory Config Store (ADR 0210); there is no cached catalog to refresh. */
export const ScratchpadCatalogResponseSchema = z.object({
  raw_directory: z.string().optional().default("raw"),
  raw: z.array(ScratchpadNoteSummaryViewSchema).optional().default([]),
});
export type ScratchpadCatalogResponse = z.infer<typeof ScratchpadCatalogResponseSchema>;

export const ScratchpadNoteDetailViewSchema = z.object({
  section: ScratchpadSectionSchema.optional().default("raw"),
  filename: z.string(),
  slug: z.string(),
  path: z.string(),
  title: z.string(),
  content: z.string(),
  sha: z.string(),
});
export type ScratchpadNoteDetailView = z.infer<typeof ScratchpadNoteDetailViewSchema>;

export const ScratchpadSaveResponseSchema = z.object({
  section: ScratchpadSectionSchema.optional().default("raw"),
  filename: z.string(),
  slug: z.string(),
  path: z.string(),
  title: z.string(),
  sha: z.string(),
  content: z.string(),
  size: z.number().int().optional().default(0),
});
export type ScratchpadSaveResponse = z.infer<typeof ScratchpadSaveResponseSchema>;

export const ScratchpadDeleteResponseSchema = z.object({
  section: ScratchpadSectionSchema,
  filename: z.string(),
  path: z.string(),
  deleted: z.boolean(),
});
export type ScratchpadDeleteResponse = z.infer<typeof ScratchpadDeleteResponseSchema>;
