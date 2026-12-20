import fs from "node:fs";
import path from "node:path";
import {
	CLOUDFLARE_DNS_API_TOKEN_ENV,
	DEFAULT_CADDY_DIR,
} from "../../lib/runtime-constants";
import {
	execInContainer,
	getContainerLogs,
	inspectContainer,
	isContainerRunning,
	listContainers,
	pingDocker,
} from "../docker";
import {
	assertNoPendingRecovery,
	assertSafeConfTargetPath,
	captureSnapshot,
	hasPendingRecovery,
	restoreSnapshot,
	updateActiveStamp,
	validateAndReloadCaddy,
	withIngressLock,
	writeFilePreservingInode,
} from "./_lock_and_fs";
import {
	classifyConfFile,
	enforceRawSafetyGates,
	isTransientCaddyFilename,
	normalizeUpstream,
	parseCaddyRoutes,
	parseWildcardSiteSummary,
	renderStructuredStandaloneSiteRoute,
	renderStructuredWildcardAppRoute,
	sanitizeRouteSlug,
	validateConfRelPath,
	validateStructuredRouteDomainRules,
} from "./_parser";
import {
	CreateRawConfFileSchema,
	DeleteConfFileSchema,
	SaveRawConfFileSchema,
	SaveStructuredRouteSchema,
	type CaddyConfFile,
	type CaddyDiagnostics,
	type CreateRawConfFileInput,
	type DeleteConfFileInput,
	type DockerUpstreamCandidate,
	type HostedAppOwnership,
	type IngressMutationResult,
	type IngressSnapshot,
	type IngressSummary,
	type SaveRawConfFileInput,
	type SaveStructuredRouteInput,
} from "./_types";

export function resolveCaddyDir(): string {
	return process.env.CADDY_DIR?.trim() || DEFAULT_CADDY_DIR;
}

export function resolveCaddyContainerName(): string {
	return process.env.CADDY_CONTAINER_NAME?.trim() || "caddy";
}

export function isCaddyDirectoryDetected(caddyDir: string): boolean {
	const confDir = path.join(caddyDir, "conf");
	if (!fs.existsSync(caddyDir) || !fs.existsSync(confDir)) {
		return false;
	}
	try {
		if (!fs.statSync(confDir).isDirectory()) return false;
	} catch {
		return false;
	}
	return (
		fs.existsSync(path.join(confDir, "Caddyfile")) ||
		fs.existsSync(path.join(caddyDir, "docker-compose.yml"))
	);
}

function hasNonEmptyEnvVar(envText: string, key: string): boolean {
	const pattern = new RegExp(`^\\s*(?:export\\s+)?${key}\\s*=\\s*(.+?)\\s*$`, "m");
	const match = envText.match(pattern);
	if (!match) return false;
	const rawVal = match[1].trim().replace(/^["']|["']$/g, "");
	return rawVal.length > 0;
}

function checkCloudflareTokenConfigured(caddyDir: string): boolean {
	const envPath = path.join(caddyDir, ".env");
	if (!fs.existsSync(envPath)) return false;
	try {
		const raw = fs.readFileSync(envPath, "utf8");
		return hasNonEmptyEnvVar(raw, CLOUDFLARE_DNS_API_TOKEN_ENV);
	} catch {
		return false;
	}
}

function readComposeOverride(caddyDir: string): string | null {
	const overridePath = path.join(caddyDir, "docker-compose.override.yml");
	if (!fs.existsSync(overridePath)) return null;
	try {
		return fs.readFileSync(overridePath, "utf8");
	} catch {
		return null;
	}
}

function readHostedAppOwnershipRegistry(
	caddyDir: string,
): Map<string, HostedAppOwnership> {
	const registry = new Map<string, HostedAppOwnership>();
	const registryDir = path.join(caddyDir, ".factory-apps");
	if (!fs.existsSync(registryDir)) return registry;
	try {
		for (const entry of fs.readdirSync(registryDir, { withFileTypes: true })) {
			if (!entry.isFile() || !entry.name.endsWith(".json")) continue;
			try {
				const raw = fs.readFileSync(path.join(registryDir, entry.name), "utf8");
				const parsed = JSON.parse(raw) as Partial<HostedAppOwnership>;
				if (
					parsed &&
					typeof parsed.repo_name === "string" &&
					typeof parsed.app_slug === "string" &&
					typeof parsed.container_name === "string"
				) {
					registry.set(parsed.app_slug, {
						version: typeof parsed.version === "number" ? parsed.version : 1,
						repo_name: parsed.repo_name,
						owner: typeof parsed.owner === "string" ? parsed.owner : null,
						app_slug: parsed.app_slug,
						remote_dir: typeof parsed.remote_dir === "string" ? parsed.remote_dir : "",
						container_name: parsed.container_name,
					});
				}
			} catch {
				// Skip malformed ownership metadata file
			}
		}
	} catch {
		// Ignore unreadable directory
	}
	return registry;
}

export function readConfFiles(caddyDir: string): CaddyConfFile[] {
	const confDir = path.join(caddyDir, "conf");
	if (!fs.existsSync(confDir)) return [];
	const ownershipRegistry = readHostedAppOwnershipRegistry(caddyDir);
	const files: CaddyConfFile[] = [];

	const walk = (dirPath: string, prefix: string) => {
		const entries = fs.readdirSync(dirPath, { withFileTypes: true });
		for (const entry of entries) {
			if (isTransientCaddyFilename(entry.name)) continue;
			const full = path.join(dirPath, entry.name);
			const relPath = `${prefix}/${entry.name}`;
			try {
				const lstat = fs.lstatSync(full);
				if (lstat.isSymbolicLink()) continue;
				if (lstat.isDirectory()) {
					walk(full, relPath);
				} else if (lstat.isFile()) {
					const content = fs.readFileSync(full, "utf8");
					const meta = classifyConfFile(relPath, content, ownershipRegistry);
					files.push({
						relPath,
						category: meta.category,
						origin: meta.origin,
						originLabel: meta.originLabel,
						ownership: meta.ownership,
						isProtected: meta.isProtected,
						canDelete: meta.canDelete,
						content,
						sizeBytes: Buffer.byteLength(content, "utf8"),
					});
				}
			} catch {
				// Skip unreadable entries
			}
		}
	};

	walk(confDir, "conf");

	const categoryRank: Record<CaddyConfFile["category"], number> = {
		caddyfile: 0,
		site: 1,
		app: 2,
		other: 3,
	};

	return files.sort((a, b) => {
		const rankDiff = categoryRank[a.category] - categoryRank[b.category];
		if (rankDiff !== 0) return rankDiff;
		return a.relPath.localeCompare(b.relPath);
	});
}

function scrubLogLine(line: string): string {
	return line.replace(
		/(CLOUDFLARE_(?:DNS_)?API_TOKEN|ADMIN_TOKEN|WEB_UI_PASSWORD)\s*=\s*\S+/gi,
		"$1=[redacted]",
	);
}

async function listUpstreamCandidates(
	caddyContainerName: string,
): Promise<DockerUpstreamCandidate[]> {
	try {
		const containers = await listContainers(false);
		const candidates: DockerUpstreamCandidate[] = [];
		for (const container of containers) {
			const rawName = (container.Names?.[0] ?? container.Id.slice(0, 12)).replace(
				/^\//,
				"",
			);
			if (!rawName || rawName === caddyContainerName) continue;
			const networks = Object.keys(container.NetworkSettings?.Networks ?? {}).sort();
			const ports = Array.from(
				new Set(
					(container.Ports ?? [])
						.filter((p) => p.Type === "tcp" && p.PrivatePort > 0)
						.map((p) => p.PrivatePort),
				),
			).sort((a, b) => a - b);
			const suggestedUpstreams =
				ports.length > 0
					? ports.map((port) => `${rawName}:${port}`)
					: [`${rawName}:3000`];
			candidates.push({
				containerName: rawName,
				image: container.Image,
				networks,
				ports,
				suggestedUpstreams,
			});
		}
		return candidates.sort((a, b) =>
			a.containerName.localeCompare(b.containerName),
		);
	} catch {
		return [];
	}
}

export async function getIngressSummary(): Promise<IngressSummary> {
	const caddyDir = resolveCaddyDir();
	const containerName = resolveCaddyContainerName();
	const detected = isCaddyDirectoryDetected(caddyDir);
	if (!detected) {
		return {
			detected: false,
			caddyDir,
			containerName,
			containerRunning: false,
			routeCount: 0,
			pendingRecovery: false,
		};
	}

	const files = readConfFiles(caddyDir);
	const routes = parseCaddyRoutes(files);
	const running = await isContainerRunning(containerName).catch(() => false);
	return {
		detected: true,
		caddyDir,
		containerName,
		containerRunning: running,
		routeCount: routes.length,
		pendingRecovery: hasPendingRecovery(caddyDir),
	};
}

export async function getIngressSnapshot(): Promise<IngressSnapshot> {
	const caddyDir = resolveCaddyDir();
	const containerName = resolveCaddyContainerName();
	const detected = isCaddyDirectoryDetected(caddyDir);

	if (!detected) {
		return {
			detected: false,
			caddyDir,
			diagnostics: {
				detected: false,
				caddyDir,
				containerName,
				dockerConnected: false,
				containerRunning: false,
				containerStatus: "not_detected",
				image: null,
				startedAt: null,
				ports: [],
				networks: [],
				caddyVersion: null,
				hasCloudflareModule: false,
				modulesCount: 0,
				cloudflareTokenConfigured: false,
				pendingRecovery: false,
				composeOverride: null,
				recentLogs: [],
			},
			files: [],
			routes: [],
			wildcardSite: null,
			upstreamCandidates: [],
			validation: null,
			pendingRecoveryNotice: null,
		};
	}

	const files = readConfFiles(caddyDir);
	const routes = parseCaddyRoutes(files);
	const wildcardSite = parseWildcardSiteSummary(files);
	const cloudflareTokenConfigured = checkCloudflareTokenConfigured(caddyDir);
	const composeOverride = readComposeOverride(caddyDir);
	const pendingRecovery = hasPendingRecovery(caddyDir);
	const pendingRecoveryNotice = pendingRecovery
		? "An interrupted CLI ingress update left .factory-ingress-pending on disk. Dashboard writes are paused until CLI recovery completes (modal-sandbox infra caddy --check-only)."
		: null;

	const dockerConnected = await pingDocker();
	let diagnostics: CaddyDiagnostics = {
		detected: true,
		caddyDir,
		containerName,
		dockerConnected,
		containerRunning: false,
		containerStatus: dockerConnected ? "stopped" : "docker_unreachable",
		image: null,
		startedAt: null,
		ports: [],
		networks: [],
		caddyVersion: null,
		hasCloudflareModule: false,
		modulesCount: 0,
		cloudflareTokenConfigured,
		pendingRecovery,
		composeOverride,
		recentLogs: [],
		error: dockerConnected ? undefined : "Docker socket is not reachable.",
	};
	let upstreamCandidates: DockerUpstreamCandidate[] = [];
	let validation: IngressSnapshot["validation"] = null;

	if (dockerConnected) {
		upstreamCandidates = await listUpstreamCandidates(containerName);
		const inspected = await inspectContainer(containerName);
		if (inspected) {
			const running = Boolean(inspected.State?.Running);
			const portStrings: string[] = [];
			for (const [containerPort, bindings] of Object.entries(
				inspected.NetworkSettings?.Ports ?? {},
			)) {
				if (bindings && bindings.length > 0) {
					for (const b of bindings) {
						portStrings.push(`${b.HostIp || "0.0.0.0"}:${b.HostPort}->${containerPort}`);
					}
				} else {
					portStrings.push(containerPort);
				}
			}
			const networks = Object.keys(
				inspected.NetworkSettings?.Networks ?? {},
			).sort();

			diagnostics = {
				...diagnostics,
				containerRunning: running,
				containerStatus: inspected.State?.Status || (running ? "running" : "stopped"),
				image: inspected.Config?.Image ?? null,
				startedAt: inspected.State?.StartedAt ?? null,
				ports: portStrings.sort(),
				networks,
			};

			if (running) {
				const [verRes, modRes, valRes, logs] = await Promise.all([
					execInContainer(containerName, ["caddy", "version"]).catch(() => null),
					execInContainer(containerName, ["caddy", "list-modules"]).catch(() => null),
					execInContainer(containerName, [
						"caddy",
						"validate",
						"--config",
						"/etc/caddy/Caddyfile",
					]).catch(() => null),
					getContainerLogs(containerName, 80).catch(() => []),
				]);

				if (verRes && verRes.exitCode === 0) {
					diagnostics.caddyVersion = verRes.stdout.trim().split(/\r?\n/)[0] || null;
				}
				if (modRes && modRes.exitCode === 0) {
					const moduleLines = modRes.stdout
						.split(/\r?\n/)
						.map((l) => l.trim().split(/\s+/)[0])
						.filter((l) => Boolean(l) && !l.startsWith("Standard") && !l.startsWith("Non-standard"));
					diagnostics.modulesCount = moduleLines.length;
					diagnostics.hasCloudflareModule = modRes.stdout
						.split(/\r?\n/)
						.some((line) => line.trim().split(/\s+/)[0] === "dns.providers.cloudflare");
				}
				if (valRes) {
					validation = {
						valid: valRes.exitCode === 0,
						message:
							valRes.exitCode === 0
								? "Caddyfile configuration is valid."
								: valRes.stderr.trim() ||
									valRes.stdout.trim() ||
									`Validation exited with code ${valRes.exitCode}`,
					};
				}
				diagnostics.recentLogs = logs.map(scrubLogLine);
			}
		} else {
			diagnostics.containerStatus = "missing";
		}
	}

	return {
		detected: true,
		caddyDir,
		diagnostics,
		files,
		routes,
		wildcardSite,
		upstreamCandidates,
		validation,
		pendingRecoveryNotice,
	};
}

export async function validateCurrentIngress(): Promise<{
	valid: boolean;
	message: string;
}> {
	const caddyDir = resolveCaddyDir();
	const containerName = resolveCaddyContainerName();
	if (!isCaddyDirectoryDetected(caddyDir)) {
		return {
			valid: false,
			message: `Host Ingress Proxy not detected at ${caddyDir}.`,
		};
	}
	const running = await isContainerRunning(containerName);
	if (!running) {
		return {
			valid: false,
			message: `Caddy container '${containerName}' is not running.`,
		};
	}
	const res = await execInContainer(containerName, [
		"caddy",
		"validate",
		"--config",
		"/etc/caddy/Caddyfile",
	]);
	if (res.exitCode === 0) {
		return {
			valid: true,
			message: res.stdout.trim() || "Caddy configuration validated.",
		};
	}
	return {
		valid: false,
		message:
			res.stderr.trim() ||
			res.stdout.trim() ||
			`caddy validate exited with code ${res.exitCode}`,
	};
}

export async function reloadCurrentIngress(): Promise<IngressMutationResult> {
	const caddyDir = resolveCaddyDir();
	const containerName = resolveCaddyContainerName();
	if (!isCaddyDirectoryDetected(caddyDir)) {
		return {
			success: false,
			changed: false,
			rolledBack: false,
			validated: false,
			reloaded: false,
			message: `Host Ingress Proxy not detected at ${caddyDir}.`,
			backupReminder: false,
		};
	}

	return withIngressLock(caddyDir, async () => {
		assertNoPendingRecovery(caddyDir);
		const running = await isContainerRunning(containerName);
		if (!running) {
			return {
				success: false,
				changed: false,
				rolledBack: false,
				validated: false,
				reloaded: false,
				message: `Caddy container '${containerName}' is not running.`,
				backupReminder: false,
			};
		}

		const activation = await validateAndReloadCaddy(containerName);
		if (!activation.validated || !activation.reloaded) {
			return {
				success: false,
				changed: false,
				rolledBack: false,
				validated: activation.validated,
				reloaded: activation.reloaded,
				message:
					activation.errorStage === "validate"
						? "Caddy validation failed; reload aborted."
						: "Caddy reload failed.",
				errorDetail: activation.errorMessage,
				backupReminder: false,
			};
		}

		await updateActiveStamp(caddyDir, containerName).catch(() => {});
		return {
			success: true,
			changed: true,
			rolledBack: false,
			validated: true,
			reloaded: true,
			message: `Validated and reloaded Caddy container '${containerName}'.`,
			backupReminder: false,
		};
	});
}

async function applyLockedConfChange(params: {
	relPath: string;
	mode: "write" | "delete";
	nextContent?: string;
	beforeWriteCheck?: (files: CaddyConfFile[]) => void;
	successMessage: (relPath: string) => string;
}): Promise<IngressMutationResult> {
	const caddyDir = resolveCaddyDir();
	const containerName = resolveCaddyContainerName();
	const relPath = validateConfRelPath(params.relPath);

	if (!isCaddyDirectoryDetected(caddyDir)) {
		return {
			success: false,
			changed: false,
			rolledBack: false,
			validated: false,
			reloaded: false,
			message: `Host Ingress Proxy not detected at ${caddyDir}.`,
			backupReminder: false,
			relPath,
		};
	}

	return withIngressLock(caddyDir, async () => {
		assertNoPendingRecovery(caddyDir);

		const running = await isContainerRunning(containerName);
		if (!running) {
			return {
				success: false,
				changed: false,
				rolledBack: false,
				validated: false,
				reloaded: false,
				message: `Caddy container '${containerName}' is not running. Start/bootstrap Caddy via CLI before making live configuration edits.`,
				backupReminder: false,
				relPath,
			};
		}

		const existingFiles = readConfFiles(caddyDir);
		if (params.beforeWriteCheck) {
			params.beforeWriteCheck(existingFiles);
		}

		const targetPath = assertSafeConfTargetPath(caddyDir, relPath);
		const snapshot = captureSnapshot(targetPath);

		if (params.mode === "write") {
			const content = params.nextContent ?? "";
			if (snapshot.existed && snapshot.previousContent === content) {
				return {
					success: true,
					changed: false,
					rolledBack: false,
					validated: true,
					reloaded: false,
					message: `No changes detected in ${relPath}; reload skipped.`,
					backupReminder: false,
					relPath,
				};
			}
			writeFilePreservingInode(targetPath, content);
		} else {
			if (!snapshot.existed) {
				return {
					success: true,
					changed: false,
					rolledBack: false,
					validated: true,
					reloaded: false,
					message: `${relPath} is already absent.`,
					backupReminder: false,
					relPath,
				};
			}
			fs.rmSync(targetPath, { force: true });
		}

		const activation = await validateAndReloadCaddy(containerName);
		if (!activation.validated || !activation.reloaded) {
			restoreSnapshot(snapshot);
			if (activation.errorStage === "reload") {
				await validateAndReloadCaddy(containerName).catch(() => {});
			}
			return {
				success: false,
				changed: false,
				rolledBack: true,
				validated: activation.validated,
				reloaded: false,
				message:
					activation.errorStage === "validate"
						? `Caddy validation failed for ${relPath}; changes were automatically rolled back.`
						: `Caddy reload failed for ${relPath}; previous configuration was automatically restored.`,
				errorDetail: activation.errorMessage,
				backupReminder: false,
				relPath,
			};
		}

		await updateActiveStamp(caddyDir, containerName).catch(() => {});
		return {
			success: true,
			changed: true,
			rolledBack: false,
			validated: true,
			reloaded: true,
			message: params.successMessage(relPath),
			backupReminder: true,
			relPath,
		};
	});
}

export async function saveStructuredRoute(
	rawInput: SaveStructuredRouteInput,
): Promise<IngressMutationResult> {
	const input = SaveStructuredRouteSchema.parse(rawInput);
	const upstream = normalizeUpstream(input.upstream);
	const caddyDir = resolveCaddyDir();
	if (!isCaddyDirectoryDetected(caddyDir)) {
		return {
			success: false,
			changed: false,
			rolledBack: false,
			validated: false,
			reloaded: false,
			message: `Host Ingress Proxy not detected at ${caddyDir}.`,
			backupReminder: false,
		};
	}

	const existingRelPath = input.existingRelPath
		? validateConfRelPath(input.existingRelPath)
		: undefined;
	const slugSeed =
		input.slug?.trim() || input.domains[0]?.replace(/^\*\./, "") || "route";
	const cleanSlug = sanitizeRouteSlug(slugSeed);
	const targetRelPath =
		existingRelPath ??
		(input.routeKind === "wildcard_app"
			? `conf/apps/${cleanSlug}.caddy`
			: `conf/sites/${cleanSlug}.caddy`);

	let renderedContent = "";

	return applyLockedConfChange({
		relPath: targetRelPath,
		mode: "write",
		beforeWriteCheck: (files) => {
			const wildcard = parseWildcardSiteSummary(files);
			if (input.routeKind === "wildcard_app" && !wildcard.present) {
				throw new Error(
					"Wildcard ingress (conf/sites/apps-wildcard.caddy) is not configured on this host; create a Standalone Site Route instead.",
				);
			}
			if (existingRelPath) {
				const routes = parseCaddyRoutes(files);
				const matched = routes.find((r) => r.filePath === existingRelPath);
				if (!matched) {
					throw new Error(`Route file ${existingRelPath} no longer exists.`);
				}
				if (!matched.editableStructured) {
					throw new Error(
						matched.readOnlyReason ||
							`Route ${existingRelPath} can only be edited in the Raw Editor.`,
					);
				}
				if (matched.routeKind !== input.routeKind) {
					throw new Error(
						"Changing between Wildcard App and Standalone Site requires creating a new route.",
					);
				}
			} else if (files.some((f) => f.relPath === targetRelPath)) {
				throw new Error(
					`Route file '${targetRelPath}' already exists. Choose a different route slug or edit the existing route.`,
				);
			}

			const normalizedDomains = validateStructuredRouteDomainRules({
				routeKind: input.routeKind,
				domains: input.domains,
				wildcardBaseDomain: wildcard.baseDomain,
				existingFiles: files,
				excludeRelPath: existingRelPath,
			});

			renderedContent =
				input.routeKind === "wildcard_app"
					? renderStructuredWildcardAppRoute({
							slug: cleanSlug,
							domains: normalizedDomains,
							upstream,
							flushIntervalZero: input.flushIntervalZero,
						})
					: renderStructuredStandaloneSiteRoute({
							domains: normalizedDomains,
							upstream,
							flushIntervalZero: input.flushIntervalZero,
							tlsInternal: input.tlsInternal,
						});
		},
		get nextContent() {
			return renderedContent;
		},
		successMessage: (p) =>
			existingRelPath
				? `Updated route ${p}, validated Caddyfile, and reloaded Caddy.`
				: `Created route ${p}, validated Caddyfile, and reloaded Caddy.`,
	});
}

export async function deleteStructuredRoute(
	rawRelPath: string,
): Promise<IngressMutationResult> {
	const relPath = validateConfRelPath(rawRelPath);
	return applyLockedConfChange({
		relPath,
		mode: "delete",
		beforeWriteCheck: (files) => {
			const existing = files.find((f) => f.relPath === relPath);
			if (!existing) {
				throw new Error(`Route file ${relPath} does not exist.`);
			}
			if (existing.origin !== "custom") {
				throw new Error(
					`Protected route '${relPath}' (${existing.originLabel}) cannot be deleted from structured view; use Raw Editor if you intentionally need to remove it.`,
				);
			}
		},
		successMessage: (p) => `Deleted custom route ${p} and reloaded Caddy.`,
	});
}

export async function saveRawConfFile(
	rawInput: SaveRawConfFileInput,
): Promise<IngressMutationResult> {
	const input = SaveRawConfFileSchema.parse(rawInput);
	const relPath = validateConfRelPath(input.relPath);
	return applyLockedConfChange({
		relPath,
		mode: "write",
		nextContent: input.content,
		beforeWriteCheck: (files) => {
			if (!files.some((f) => f.relPath === relPath)) {
				throw new Error(`Configuration file '${relPath}' does not exist.`);
			}
			enforceRawSafetyGates({
				relPath,
				action: "write",
				nextContent: input.content,
				existingFiles: files,
				confirmProtected: input.confirmProtected ?? false,
			});
		},
		successMessage: (p) =>
			`Saved ${p}, validated Caddyfile, and reloaded Caddy.`,
	});
}

export async function createRawConfFile(
	rawInput: CreateRawConfFileInput,
): Promise<IngressMutationResult> {
	const input = CreateRawConfFileSchema.parse(rawInput);
	const relPath = validateConfRelPath(input.relPath);
	return applyLockedConfChange({
		relPath,
		mode: "write",
		nextContent: input.content,
		beforeWriteCheck: (files) => {
			if (files.some((f) => f.relPath === relPath)) {
				throw new Error(`Configuration file '${relPath}' already exists.`);
			}
		},
		successMessage: (p) =>
			`Created ${p}, validated Caddyfile, and reloaded Caddy.`,
	});
}

export async function deleteRawConfFile(
	rawInput: DeleteConfFileInput,
): Promise<IngressMutationResult> {
	const input = DeleteConfFileSchema.parse(rawInput);
	const relPath = validateConfRelPath(input.relPath);
	return applyLockedConfChange({
		relPath,
		mode: "delete",
		beforeWriteCheck: (files) => {
			enforceRawSafetyGates({
				relPath,
				action: "delete",
				existingFiles: files,
				confirmProtected: input.confirmProtected ?? false,
			});
		},
		successMessage: (p) => `Deleted ${p} and reloaded Caddy.`,
	});
}
