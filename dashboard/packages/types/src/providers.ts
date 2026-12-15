import { z } from "zod";

/** One Provider of the Provider Registry, as served by `GET /api/providers` (ADR 0149). Structural facts only. */
export const ProviderManifestEntrySchema = z.object({
  id: z.string(),
  title: z.string(),
  sharing: z.enum(["exclusive", "shared"]),
  quota: z.boolean(),
  automation: z.boolean(),
  /** Optional while older Factory Backends and checked-in fixtures are still supported. */
  device_signin: z.boolean().optional(),
});

export const ProviderManifestSchema = z.array(ProviderManifestEntrySchema);

export type ProviderManifestEntry = z.infer<typeof ProviderManifestEntrySchema>;
