import { z } from "zod";

/**
 * One live Modal App as saved by the Factory Backend for a Modal Profile and environment. Only Apps returned by
 * `Environment.apps.list()` are listed; stopped and disabled Apps are omitted. `error` carries a fixed per-App
 * Stop failure while the App stays in the saved snapshot.
 */
export const ModalAppRowSchema = z.object({
  app_id: z.string(),
  name: z.string(),
  state: z.string(),
  created_at: z.string().nullable(),
  deployed_at: z.string().nullable(),
  functions_count: z.number().int(),
  servers_count: z.number().int(),
  error: z.string().nullable().default(null),
});
export type ModalAppRow = z.infer<typeof ModalAppRowSchema>;

/** Saved live Apps for one Modal Profile and environment, with the last success and latest attempt/error. */
export const ModalAppsGroupSchema = z.object({
  profile: z.string(),
  environment: z.string(),
  available: z.boolean(),
  apps: z.array(ModalAppRowSchema),
  refreshed_at: z.string().nullable(),
  attempted_at: z.string().nullable(),
  error: z.string().nullable(),
});
export type ModalAppsGroup = z.infer<typeof ModalAppsGroupSchema>;

export const ModalAppsViewSchema = z.object({
  groups: z.array(ModalAppsGroupSchema),
});
export type ModalAppsView = z.infer<typeof ModalAppsViewSchema>;

/** One requested App's Stop result. Failures carry fixed text and leave the row in the saved snapshot. */
export const ModalAppStopResultSchema = z.object({
  app_id: z.string(),
  ok: z.boolean(),
  error: z.string().nullable(),
});
export type ModalAppStopResult = z.infer<typeof ModalAppStopResultSchema>;

export const ModalAppsStopResponseSchema = ModalAppsViewSchema.extend({
  profile: z.string(),
  results: z.array(ModalAppStopResultSchema),
});
export type ModalAppsStopResponse = z.infer<typeof ModalAppsStopResponseSchema>;
