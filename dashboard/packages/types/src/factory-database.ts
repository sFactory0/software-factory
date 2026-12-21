import { z } from "zod";

/** The text the Factory Backend puts in place of every credential value (ADR 0229, ADR 0130). */
export const FACTORY_DATABASE_MASK = "[masked]";

export const FactoryDatabaseCellKindSchema = z.enum([
  "null",
  "integer",
  "real",
  "text",
  "json",
  "blob",
  "masked",
]);

export const FactoryDatabaseOverviewSchema = z.object({
  database: z.string(),
  tables: z.array(
    z.object({
      name: z.string(),
      row_count: z.number().int().nonnegative(),
    }),
  ),
  limits: z.object({
    rows_per_page: z.number().int().positive(),
    preview_chars: z.number().int().positive(),
    detail_window_bytes: z.number().int().positive(),
    response_bytes: z.number().int().positive(),
  }),
});

export const FactoryDatabaseColumnSchema = z.object({
  name: z.string(),
  type: z.string(),
  primary_key: z.boolean(),
  masked: z.boolean(),
});

/** One value of a table page: a short preview, never the whole value. Blobs and credentials carry no preview. */
export const FactoryDatabaseCellSchema = z.object({
  kind: FactoryDatabaseCellKindSchema,
  value: z.union([z.string(), z.number()]).nullable().optional(),
  bytes: z.number().int().nonnegative().nullable().optional(),
  truncated: z.boolean().optional(),
});

export const FactoryDatabaseRowSchema = z.object({
  rowid: z.number().int(),
  cells: z.array(FactoryDatabaseCellSchema),
});

export const FactoryDatabaseTablePageSchema = z.object({
  table: z.string(),
  row_count: z.number().int().nonnegative(),
  columns: z.array(FactoryDatabaseColumnSchema),
  rows: z.array(FactoryDatabaseRowSchema),
  offset: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  next_offset: z.number().int().nonnegative().nullable(),
});

/** A whole value (`json` view: the masked structure) or one window of its text (`text` view). */
export const FactoryDatabaseCellDetailSchema = z.object({
  table: z.string(),
  rowid: z.number().int(),
  column: z.string(),
  kind: FactoryDatabaseCellKindSchema,
  view: z.enum(["json", "text", "value"]).nullable(),
  value: z.unknown().optional(),
  text: z.string().optional(),
  bytes: z.number().int().nonnegative().nullable(),
  offset: z.number().int().nonnegative(),
  next_offset: z.number().int().nonnegative().nullable(),
});

export type FactoryDatabaseOverview = z.infer<typeof FactoryDatabaseOverviewSchema>;
export type FactoryDatabaseColumn = z.infer<typeof FactoryDatabaseColumnSchema>;
export type FactoryDatabaseCell = z.infer<typeof FactoryDatabaseCellSchema>;
export type FactoryDatabaseRow = z.infer<typeof FactoryDatabaseRowSchema>;
export type FactoryDatabaseTablePage = z.infer<typeof FactoryDatabaseTablePageSchema>;
export type FactoryDatabaseCellDetail = z.infer<typeof FactoryDatabaseCellDetailSchema>;
