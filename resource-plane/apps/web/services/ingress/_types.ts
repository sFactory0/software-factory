import { z } from "zod";

export type IngressOrigin = "factory_core" | "hosted_app" | "custom";

export type RouteKind = "wildcard_app" | "standalone_site";

export interface HostedAppOwnership {
	version: number;
	repo_name: string;
	owner: string | null;
	app_slug: string;
	remote_dir: string;
	container_name: string;
}

export interface ParsedCaddyRoute {
	id: string;
	filePath: string;
	routeKind: RouteKind;
	origin: IngressOrigin;
	originLabel: string;
	ownership: HostedAppOwnership | null;
	domains: string[];
	upstream: string;
	flushIntervalZero: boolean;
	tlsMode: "acme" | "internal" | "cloudflare" | null;
	editableStructured: boolean;
	readOnlyReason?: string;
	rawSnippet: string;
}

export interface CaddyConfFile {
	relPath: string;
	category: "caddyfile" | "site" | "app" | "other";
	origin: IngressOrigin;
	originLabel: string;
	ownership: HostedAppOwnership | null;
	isProtected: boolean;
	canDelete: boolean;
	content: string;
	sizeBytes: number;
}

export interface CaddyDiagnostics {
	detected: boolean;
	caddyDir: string;
	containerName: string;
	dockerConnected: boolean;
	containerRunning: boolean;
	containerStatus: string;
	image: string | null;
	startedAt: string | null;
	ports: string[];
	networks: string[];
	caddyVersion: string | null;
	hasCloudflareModule: boolean;
	modulesCount: number;
	cloudflareTokenConfigured: boolean;
	pendingRecovery: boolean;
	composeOverride: string | null;
	recentLogs: string[];
	error?: string;
}

export interface WildcardSiteSummary {
	present: boolean;
	baseDomain: string | null;
	apexConfigured: boolean;
	apexCliUpstream: string | null;
	apexWebUpstream: string | null;
}

export interface DockerUpstreamCandidate {
	containerName: string;
	image: string;
	networks: string[];
	ports: number[];
	suggestedUpstreams: string[];
}

export interface IngressSummary {
	detected: boolean;
	caddyDir: string;
	containerName: string;
	containerRunning: boolean;
	routeCount: number;
	pendingRecovery: boolean;
}

export interface IngressSnapshot {
	detected: boolean;
	caddyDir: string;
	diagnostics: CaddyDiagnostics;
	files: CaddyConfFile[];
	routes: ParsedCaddyRoute[];
	wildcardSite: WildcardSiteSummary | null;
	upstreamCandidates: DockerUpstreamCandidate[];
	validation: {
		valid: boolean;
		message: string;
	} | null;
	pendingRecoveryNotice: string | null;
}

export interface IngressMutationResult {
	success: boolean;
	changed: boolean;
	rolledBack: boolean;
	validated: boolean;
	reloaded: boolean;
	message: string;
	errorDetail?: string;
	backupReminder: boolean;
	relPath?: string;
}

export const SaveStructuredRouteSchema = z.object({
	existingRelPath: z.string().optional(),
	routeKind: z.enum(["wildcard_app", "standalone_site"]),
	slug: z.string().min(1).max(63).optional(),
	domains: z.array(z.string().min(1)).min(1),
	upstream: z.string().min(1),
	flushIntervalZero: z.boolean().optional().default(false),
	tlsInternal: z.boolean().optional().default(false),
});

export type SaveStructuredRouteInput = z.input<typeof SaveStructuredRouteSchema>;

export const SaveRawConfFileSchema = z.object({
	relPath: z.string().min(1),
	content: z.string(),
	confirmProtected: z.boolean().optional().default(false),
});

export type SaveRawConfFileInput = z.input<typeof SaveRawConfFileSchema>;

export const CreateRawConfFileSchema = z.object({
	relPath: z.string().min(1),
	content: z.string(),
});

export type CreateRawConfFileInput = z.input<typeof CreateRawConfFileSchema>;

export const DeleteConfFileSchema = z.object({
	relPath: z.string().min(1),
	confirmProtected: z.boolean().optional().default(false),
});

export type DeleteConfFileInput = z.input<typeof DeleteConfFileSchema>;
