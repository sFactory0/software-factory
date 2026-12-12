import { z } from "zod";

export const TrustedDeviceStatusSchema = z.enum(["pending", "installing", "ready", "offline", "error"]);
export const TrustedDeviceAccessStateSchema = z.enum(["pending", "partial", "installed", "removing", "removed"]);

export const TrustedDeviceAccessSchema = z
  .object({
    factory_host: z.boolean(),
    github: z.boolean(),
    organization: z.string().nullable(),
    host: z.string().nullable(),
    user: z.string().nullable(),
    port: z.number().nullable(),
  })
  .strict();

export const TrustedDeviceLastActionSchema = z
  .object({
    action: z.string(),
    status: z.string(),
    detail: z.string(),
    at: z.string(),
  })
  .strict();

export const TrustedDeviceOpenShellSchema = z
  .object({
    ready: z.boolean(),
    docker: z.boolean(),
    docker_running: z.boolean(),
    cli: z.boolean(),
    landlock: z.boolean().optional().default(true),
    reason: z.string().nullable(),
  })
  .strict();

export const TrustedDeviceWorkstationSchema = z
  .object({
    kind: z.literal("trusted-device"),
    openshell: TrustedDeviceOpenShellSchema,
  })
  .strict();

export const TrustedDeviceSchema = z
  .object({
    id: z.string(),
    name: z.string(),
    environment_id: z.string(),
    platform: z
      .object({
        os: z.string().nullable(),
        arch: z.string().nullable(),
        server_version: z.string().nullable(),
        hostname: z.string().nullable(),
      })
      .strict(),
    workstation: TrustedDeviceWorkstationSchema.optional().default({
      kind: "trusted-device",
      openshell: { ready: false, docker: false, docker_running: false, cli: false, landlock: false, reason: "OpenShell readiness is not reported." },
    }),
    status: TrustedDeviceStatusSchema,
    access_state: TrustedDeviceAccessStateSchema,
    error: z.string().nullable(),
    access: TrustedDeviceAccessSchema,
    last_checked_at: z.string().nullable(),
    last_action: TrustedDeviceLastActionSchema.nullable(),
    created_at: z.string(),
    updated_at: z.string(),
  })
  .strict();

export const TrustedDeviceAvailableSchema = z
  .object({
    factory_host: z.boolean(),
    github: z.boolean(),
    organization: z.string().nullable(),
    host: z.string().nullable(),
    user: z.string().nullable(),
    port: z.number().nullable(),
    public_origin: z.string().nullable(),
  })
  .strict();

export const TrustedDevicesResponseSchema = z
  .object({
    devices: z.array(TrustedDeviceSchema),
    available: TrustedDeviceAvailableSchema,
  })
  .strict();

export const TrustedDeviceProbeSchema = z
  .object({
    device: TrustedDeviceSchema,
    available: TrustedDeviceAvailableSchema,
  })
  .strict();

export const TrustedDeviceRemovalSchema = z
  .object({
    removed: z.boolean(),
    detail: z.string(),
  })
  .strict();

export type TrustedDeviceStatus = z.infer<typeof TrustedDeviceStatusSchema>;
export type TrustedDeviceAccessState = z.infer<typeof TrustedDeviceAccessStateSchema>;
export type TrustedDeviceAccess = z.infer<typeof TrustedDeviceAccessSchema>;
export type TrustedDeviceLastAction = z.infer<typeof TrustedDeviceLastActionSchema>;
export type TrustedDeviceOpenShell = z.infer<typeof TrustedDeviceOpenShellSchema>;
export type TrustedDeviceWorkstation = z.infer<typeof TrustedDeviceWorkstationSchema>;
export type TrustedDevice = z.infer<typeof TrustedDeviceSchema>;
export type TrustedDeviceAvailable = z.infer<typeof TrustedDeviceAvailableSchema>;
export type TrustedDevicesResponse = z.infer<typeof TrustedDevicesResponseSchema>;
export type TrustedDeviceProbe = z.infer<typeof TrustedDeviceProbeSchema>;
export type TrustedDeviceRemoval = z.infer<typeof TrustedDeviceRemovalSchema>;
