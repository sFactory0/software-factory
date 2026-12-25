import { z } from "zod";

/**
 * One stored Modal Profile as `/api/host-config/modal-profiles` returns it (ADR 0130, decision 15).
 * The token ID and secret are write-only: only masked hints come back.
 */
export const StoredModalProfileSchema = z.object({
  name: z.string(),
  environment: z.string(),
  default: z.boolean(),
  source: z.enum(["imported", "saved"]),
  token_id_hint: z.string(),
  token_secret_hint: z.string(),
  updated_at: z.string(),
});
export type StoredModalProfile = z.infer<typeof StoredModalProfileSchema>;

export const StoredModalProfilesViewSchema = z.object({
  profiles: z.array(StoredModalProfileSchema),
  default: z.string().nullable(),
});
export type StoredModalProfilesView = z.infer<typeof StoredModalProfilesViewSchema>;

/**
 * One browser sign-in attempt as `/api/host-config/modal-profiles/login` returns it. The token pair never
 * appears: only the modal.com URL, the short confirmation code and a fixed status do. `user_code` defaults to
 * null, so a response from a Factory Backend that predates the code still parses.
 */
export const ModalLoginAttemptSchema = z.object({
  id: z.string(),
  name: z.string(),
  mode: z.enum(["add", "replace"]),
  status: z.enum(["starting", "waiting", "saving", "success", "error", "cancelled", "expired"]),
  url: z.string().nullable(),
  error: z.string().nullable(),
  expires_at: z.string(),
  workspace: z.string().nullable(),
  user_code: z.string().nullable().default(null),
});
export type ModalLoginAttempt = z.infer<typeof ModalLoginAttemptSchema>;
