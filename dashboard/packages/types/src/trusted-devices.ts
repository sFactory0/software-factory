import { z } from "zod";

export const TrustedDeviceStatusSchema = z.enum(["pending", "installing", "ready", "offline", "mismatch", "error"]);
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

export const TrustedDeviceTailscaleSchema = z
  .object({
    device_id: z.string().nullable(),
    name: z.string().nullable(),
    addresses: z.array(z.string()),
  })
  .strict();

export const TrustedDeviceConnectionSchema = z
  .object({
    reachable: z.boolean(),
    latency_ms: z.number().nullable(),
    route: z.enum(["direct", "relay", "unknown"]),
    relay: z.string().nullable(),
    t3_version: z.string().nullable(),
    environment_id: z.string().nullable(),
    error: z.string().nullable(),
    checked_at: z.string(),
  })
  .strict();

export const TrustedDeviceOpenShellSchema = z
  .object({
    ready: z.boolean(),
    docker: z.boolean(),
    docker_running: z.boolean(),
    cli: z.boolean(),
    landlock: z.boolean().optional().default(true),
    tailscale_ssh: z.boolean().optional().default(false),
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
      openshell: { ready: false, docker: false, docker_running: false, cli: false, landlock: false, tailscale_ssh: false, reason: "OpenShell readiness is not reported." },
    }),
    status: TrustedDeviceStatusSchema,
    access_state: TrustedDeviceAccessStateSchema,
    error: z.string().nullable(),
    tailscale: TrustedDeviceTailscaleSchema.nullable().optional().default(null),
    connection: TrustedDeviceConnectionSchema.nullable().optional().default(null),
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

export const TailscaleHostSchema = z
  .object({
    installed: z.boolean(),
    connected: z.boolean(),
    id: z.string().nullable(),
    hostname: z.string().nullable(),
    dns_name: z.string().nullable(),
    os: z.string().nullable(),
    addresses: z.array(z.string()),
    version: z.string().nullable(),
    tailnet: z.string().nullable(),
    tags: z.array(z.string()),
    key_expiry: z.string().nullable(),
    auth_url: z.string().nullable(),
    backend_state: z.string().nullable(),
    error: z.string().nullable(),
    checked_at: z.string().nullable(),
  })
  .strict();

export const TailscaleStatusSchema = z
  .object({
    host: TailscaleHostSchema,
    scanned_at: z.string().nullable(),
  })
  .strict();

export const TailscaleDeviceStatusSchema = z.enum(["connected", "ready", "offline"]);

export const TailscaleDeviceSchema = z
  .object({
    id: z.string(),
    node_id: z.string(),
    name: z.string(),
    hostname: z.string(),
    dns_name: z.string().nullable(),
    os: z.string().nullable(),
    addresses: z.array(z.string()),
    tags: z.array(z.string()),
    user: z.string().nullable(),
    last_seen: z.string().nullable(),
    expired: z.boolean(),
    key_expiry: z.string().nullable(),
    online: z.boolean(),
    route: z.enum(["direct", "relay", "unknown"]),
    relay: z.string().nullable(),
    is_factory_host: z.boolean(),
    trusted_device_id: z.string().nullable(),
    status: TailscaleDeviceStatusSchema,
  })
  .strict();

export const TailscaleScanSchema = z
  .object({
    host: TailscaleHostSchema,
    devices: z.array(TailscaleDeviceSchema),
    scanned_at: z.string().nullable(),
  })
  .strict();

export type TrustedDeviceStatus = z.infer<typeof TrustedDeviceStatusSchema>;
export type TrustedDeviceAccessState = z.infer<typeof TrustedDeviceAccessStateSchema>;
export type TrustedDeviceAccess = z.infer<typeof TrustedDeviceAccessSchema>;
export type TrustedDeviceLastAction = z.infer<typeof TrustedDeviceLastActionSchema>;
export type TrustedDeviceTailscale = z.infer<typeof TrustedDeviceTailscaleSchema>;
export type TrustedDeviceConnection = z.infer<typeof TrustedDeviceConnectionSchema>;
export type TrustedDeviceOpenShell = z.infer<typeof TrustedDeviceOpenShellSchema>;
export type TrustedDeviceWorkstation = z.infer<typeof TrustedDeviceWorkstationSchema>;
export type TrustedDevice = z.infer<typeof TrustedDeviceSchema>;
export type TrustedDeviceAvailable = z.infer<typeof TrustedDeviceAvailableSchema>;
export type TrustedDevicesResponse = z.infer<typeof TrustedDevicesResponseSchema>;
export type TrustedDeviceProbe = z.infer<typeof TrustedDeviceProbeSchema>;
export type TrustedDeviceRemoval = z.infer<typeof TrustedDeviceRemovalSchema>;
export type TailscaleHost = z.infer<typeof TailscaleHostSchema>;
export type TailscaleStatus = z.infer<typeof TailscaleStatusSchema>;
export type TailscaleDeviceStatus = z.infer<typeof TailscaleDeviceStatusSchema>;
export type TailscaleDevice = z.infer<typeof TailscaleDeviceSchema>;
export type TailscaleScan = z.infer<typeof TailscaleScanSchema>;
