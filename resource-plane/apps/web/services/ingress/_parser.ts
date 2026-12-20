import path from "node:path";
import { DEFAULT_CADDY_DIR } from "../../lib/runtime-constants";
import type {
	CaddyConfFile,
	HostedAppOwnership,
	IngressOrigin,
	ParsedCaddyRoute,
	RouteKind,
	WildcardSiteSummary,
} from "./_types";

export const TRANSIENT_SUFFIXES = [".bak", ".tmp", ".swp", "~"] as const;
export const TRANSIENT_NAMES = new Set([".gitkeep", ".DS_Store"]);

export const FACTORY_CORE_FILES: Record<string, string> = {
	"conf/Caddyfile": "Factory Core (Root Caddyfile)",
	"conf/sites/apps-wildcard.caddy": "Factory Core (Wildcard Ingress)",
	"conf/sites/resource-plane.caddy": "Factory Core (Resource Plane)",
	"conf/apps/resource-plane.caddy": "Factory Core (Resources Dashboard)",
	"conf/apps/dashboard-deployer.caddy": "Factory Core (Deployment Dashboard)",
};

export const RESERVED_APP_SUBDOMAINS = new Set(["deploy", "docs", "resources"]);

const DNS_LABEL_RE = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const SITES_IMPORT_RE =
	/^\s*import\s+(?:\/etc\/caddy\/)?sites\/\*\.caddy(?:\s*(?:#.*)?)?$/m;

export function isTransientCaddyFilename(filename: string): boolean {
	if (TRANSIENT_NAMES.has(filename)) return true;
	return TRANSIENT_SUFFIXES.some((sfx) => filename.endsWith(sfx));
}

export function validateConfRelPath(rawPath: string): string {
	const cleaned = rawPath.trim();
	if (
		!cleaned ||
		cleaned.includes("\\") ||
		cleaned.includes("\0") ||
		cleaned.includes("\n") ||
		cleaned.includes("\r")
	) {
		throw new Error(`Invalid Host Ingress Proxy file path: ${JSON.stringify(rawPath)}`);
	}
	if (cleaned.startsWith("/")) {
		throw new Error(`Path must be relative to ${DEFAULT_CADDY_DIR}: ${cleaned}`);
	}
	const normalized = path.posix.normalize(cleaned);
	const parts = normalized.split("/");
	if (
		normalized !== cleaned ||
		parts.includes("..") ||
		parts.includes(".") ||
		!normalized.startsWith("conf/") ||
		normalized === "conf/"
	) {
		throw new Error(`Invalid Host Ingress Proxy conf path: ${cleaned}`);
	}
	const fileName = parts[parts.length - 1] ?? "";
	if (!fileName || isTransientCaddyFilename(fileName)) {
		throw new Error(`Refusing transient or empty filename under conf/: ${cleaned}`);
	}
	return normalized;
}

export function sanitizeRouteSlug(raw: string): string {
	const cleaned = raw
		.trim()
		.toLowerCase()
		.replace(/[^a-z0-9-]+/g, "-")
		.replace(/-{2,}/g, "-")
		.replace(/^-+|-+$/g, "");
	return (cleaned.slice(0, 63).replace(/^-+|-+$/g, "") || "route");
}

export function normalizeDomainToken(raw: string): string {
	let cleaned = raw.trim().toLowerCase();
	if (!cleaned) {
		throw new Error("Domain must not be empty.");
	}
	if (/[\s{};"'\\]/.test(cleaned)) {
		throw new Error(`Invalid domain '${raw}': contains forbidden characters.`);
	}
	if (cleaned.includes("://")) {
		const parsed = new URL(cleaned);
		cleaned = parsed.host.toLowerCase();
	}
	cleaned = cleaned.split("/", 1)[0].replace(/\.+$/, "");
	if (!cleaned) {
		throw new Error(`Invalid domain '${raw}'.`);
	}
	const hostPart = cleaned.startsWith("*.") ? cleaned.slice(2) : cleaned;
	const withoutPort = hostPart.replace(/:\d+$/, "");
	const labels = withoutPort.split(".");
	if (
		labels.length === 0 ||
		labels.some((lbl) => !DNS_LABEL_RE.test(lbl))
	) {
		throw new Error(`Invalid hostname '${raw}'.`);
	}
	if (cleaned.includes(":")) {
		const portStr = cleaned.slice(cleaned.lastIndexOf(":") + 1);
		const port = Number(portStr);
		if (!Number.isInteger(port) || port < 1 || port > 65535) {
			throw new Error(`Invalid port in domain '${raw}'.`);
		}
	}
	return cleaned;
}

export function normalizeUpstream(raw: string): string {
	const cleaned = raw.trim();
	if (!cleaned) {
		throw new Error("Upstream target must not be empty.");
	}
	if (/[\s{};"'\\]/.test(cleaned)) {
		throw new Error(`Invalid upstream '${raw}': whitespace or block characters are not allowed.`);
	}
	if (cleaned.includes("://")) {
		const parsed = new URL(cleaned);
		if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
			throw new Error(`Unsupported upstream protocol in '${raw}'. Use http://, https://, or host:port.`);
		}
		if ((parsed.pathname && parsed.pathname !== "/") || parsed.search || parsed.hash) {
			throw new Error(`Upstream '${raw}' must not include a path, query, or hash.`);
		}
		return `${parsed.protocol}//${parsed.host}`;
	}
	return cleaned;
}

export function stripCaddyComments(content: string): string {
	return content
		.split(/\r?\n/)
		.map((line) => {
			let inQuotes = false;
			let escaped = false;
			for (let i = 0; i < line.length; i += 1) {
				const ch = line[i];
				if (escaped) {
					escaped = false;
					continue;
				}
				if (ch === "\\") {
					escaped = true;
					continue;
				}
				if (ch === '"') {
					inQuotes = !inQuotes;
					continue;
				}
				if (ch === "#" && !inQuotes && (i === 0 || /\s/.test(line[i - 1]))) {
					return line.slice(0, i);
				}
			}
			return line;
		})
		.join("\n");
}

export function caddyfileImportsSites(content: string): boolean {
	return SITES_IMPORT_RE.test(stripCaddyComments(content));
}

export function extractHostedAppOwnershipFromContent(
	content: string,
): HostedAppOwnership | null {
	const match = content.match(/^#\s*Hosted App ownership:\s*(\{.*\})\s*$/m);
	if (!match) return null;
	try {
		const parsed = JSON.parse(match[1]) as Partial<HostedAppOwnership>;
		if (
			parsed &&
			typeof parsed.repo_name === "string" &&
			typeof parsed.app_slug === "string" &&
			typeof parsed.container_name === "string"
		) {
			return {
				version: typeof parsed.version === "number" ? parsed.version : 1,
				repo_name: parsed.repo_name,
				owner: typeof parsed.owner === "string" ? parsed.owner : null,
				app_slug: parsed.app_slug,
				remote_dir: typeof parsed.remote_dir === "string" ? parsed.remote_dir : "",
				container_name: parsed.container_name,
			};
		}
	} catch {
		return null;
	}
	return null;
}

export function classifyConfFile(
	relPath: string,
	content: string,
	ownershipRegistry: Map<string, HostedAppOwnership>,
): {
	category: CaddyConfFile["category"];
	origin: IngressOrigin;
	originLabel: string;
	ownership: HostedAppOwnership | null;
	isProtected: boolean;
	canDelete: boolean;
} {
	const category: CaddyConfFile["category"] =
		relPath === "conf/Caddyfile"
			? "caddyfile"
			: relPath.startsWith("conf/sites/")
				? "site"
				: relPath.startsWith("conf/apps/")
					? "app"
					: "other";

	const factoryLabel = FACTORY_CORE_FILES[relPath];
	if (factoryLabel) {
		return {
			category,
			origin: "factory_core",
			originLabel: factoryLabel,
			ownership: null,
			isProtected: true,
			canDelete: relPath !== "conf/Caddyfile",
		};
	}

	if (category === "app") {
		const slug = path.posix.basename(relPath, ".caddy");
		const inlineOwnership = extractHostedAppOwnershipFromContent(content);
		const registryOwnership = ownershipRegistry.get(slug) ?? null;
		const ownership = inlineOwnership ?? registryOwnership;
		const isDeployAppManaged =
			Boolean(ownership) || /^#\s*Managed by deploy-app\b/m.test(content);
		if (isDeployAppManaged) {
			const repoLabel = ownership
				? ownership.owner
					? `${ownership.owner}/${ownership.repo_name}`
					: ownership.repo_name
				: slug;
			return {
				category,
				origin: "hosted_app",
				originLabel: `Hosted App (${repoLabel})`,
				ownership,
				isProtected: true,
				canDelete: true,
			};
		}
	}

	return {
		category,
		origin: "custom",
		originLabel: "Custom",
		ownership: null,
		isProtected: false,
		canDelete: true,
	};
}

interface TopLevelBlock {
	header: string;
	body: string;
	raw: string;
}

function splitTopLevelBlocks(strippedContent: string): {
	blocks: TopLevelBlock[];
	hasLooseDirectives: boolean;
} {
	const blocks: TopLevelBlock[] = [];
	const lines = strippedContent.split(/\r?\n/);
	let depth = 0;
	let currentHeader = "";
	let currentBody: string[] = [];
	let currentRaw: string[] = [];
	let hasLooseDirectives = false;

	for (const line of lines) {
		const trimmed = line.trim();
		if (depth === 0) {
			if (!trimmed) continue;
			if (trimmed.endsWith("{")) {
				currentHeader = trimmed.slice(0, -1).trim();
				currentBody = [];
				currentRaw = [line];
				depth = 1;
				continue;
			}
			// Lines outside `{ ... }` like `import ...` or `@matcher host ...`
			hasLooseDirectives = true;
			continue;
		}

		currentRaw.push(line);
		const openCount = (trimmed.match(/\{/g) ?? []).length;
		const closeCount = (trimmed.match(/\}/g) ?? []).length;
		const nextDepth = depth + openCount - closeCount;

		if (nextDepth <= 0) {
			blocks.push({
				header: currentHeader,
				body: currentBody.join("\n").trim(),
				raw: currentRaw.join("\n"),
			});
			depth = 0;
			currentHeader = "";
			currentBody = [];
			currentRaw = [];
		} else {
			currentBody.push(line);
			depth = nextDepth;
		}
	}

	return { blocks, hasLooseDirectives };
}

function parseSimpleReverseProxyBody(body: string): {
	simple: boolean;
	upstream: string;
	flushIntervalZero: boolean;
	tlsInternal: boolean;
	tlsCloudflare: boolean;
} {
	const cleanedLines = body
		.split(/\r?\n/)
		.map((l) => l.trim())
		.filter((l) => l.length > 0);

	let upstream = "";
	let flushIntervalZero = false;
	let tlsInternal = false;
	let tlsCloudflare = false;
	let simple = true;

	for (let i = 0; i < cleanedLines.length; i += 1) {
		const line = cleanedLines[i];
		if (line === "tls internal") {
			tlsInternal = true;
			continue;
		}
		if (line.startsWith("tls ")) {
			simple = false;
			if (body.includes("dns cloudflare")) tlsCloudflare = true;
			continue;
		}
		const singleProxy = line.match(/^reverse_proxy\s+(\S+)$/);
		if (singleProxy && !upstream) {
			upstream = singleProxy[1];
			continue;
		}
		const blockProxy = line.match(/^reverse_proxy\s+(\S+)\s+\{$/);
		if (blockProxy && !upstream) {
			upstream = blockProxy[1];
			let subDepth = 1;
			let onlyFlush = true;
			while (i + 1 < cleanedLines.length && subDepth > 0) {
				i += 1;
				const sub = cleanedLines[i];
				if (sub === "}") {
					subDepth -= 1;
					continue;
				}
				if (sub.includes("{")) subDepth += 1;
				if (sub === "flush_interval -1") {
					flushIntervalZero = true;
				} else {
					onlyFlush = false;
				}
			}
			if (!onlyFlush) simple = false;
			continue;
		}
		simple = false;
	}

	return {
		simple: simple && Boolean(upstream),
		upstream,
		flushIntervalZero,
		tlsInternal,
		tlsCloudflare,
	};
}

export function parseWildcardSiteSummary(
	files: CaddyConfFile[],
): WildcardSiteSummary {
	const wildcardFile = files.find(
		(f) => f.relPath === "conf/sites/apps-wildcard.caddy",
	);
	if (!wildcardFile) {
		return {
			present: false,
			baseDomain: null,
			apexConfigured: false,
			apexCliUpstream: null,
			apexWebUpstream: null,
		};
	}
	const stripped = stripCaddyComments(wildcardFile.content);
	let baseDomain: string | null = null;
	const headerMatch = stripped.match(/^\s*([^\n{]+)\s*\{/m);
	if (headerMatch) {
		const tokens = headerMatch[1]
			.split(/[\s,]+/)
			.map((t) => t.trim().toLowerCase())
			.filter(Boolean);
		const starToken = tokens.find((t) => t.startsWith("*."));
		if (starToken) {
			baseDomain = starToken.slice(2);
		} else if (tokens[0]) {
			baseDomain = tokens[0];
		}
	}
	const cliMatch = stripped.match(
		/@sandbox_dashboard_cli\b[\s\S]*?handle\s+@sandbox_dashboard_cli\s*\{[\s\S]*?reverse_proxy\s+(\S+)/,
	);
	const webMatch = stripped.match(
		/@sandbox_dashboard\s+host\s+\S+[\s\S]*?handle\s+@sandbox_dashboard\s*\{[\s\S]*?reverse_proxy\s+(\S+)/,
	);
	return {
		present: true,
		baseDomain,
		apexConfigured: Boolean(cliMatch || webMatch),
		apexCliUpstream: cliMatch ? cliMatch[1] : null,
		apexWebUpstream: webMatch ? webMatch[1] : null,
	};
}

function parseAppSnippetFile(file: CaddyConfFile): ParsedCaddyRoute[] {
	const stripped = stripCaddyComments(file.content);
	const matcherMap = new Map<string, string[]>();
	for (const match of stripped.matchAll(/^\s*(@[A-Za-z0-9_.-]+)\s+host\s+(.+)$/gm)) {
		const hosts = match[2]
			.trim()
			.split(/\s+/)
			.map((h) => h.trim().toLowerCase())
			.filter(Boolean);
		matcherMap.set(match[1], hosts);
	}

	const { blocks } = splitTopLevelBlocks(stripped);
	const handleBlocks = blocks.filter((b) => b.header.startsWith("handle "));
	const routes: ParsedCaddyRoute[] = [];

	if (handleBlocks.length === 0) {
		// Fallback if file uses direct directives without `handle`
		const allHosts = Array.from(matcherMap.values()).flat();
		const proxyMatch = stripped.match(/reverse_proxy\s+(\S+)/);
		if (allHosts.length > 0 || proxyMatch) {
			routes.push({
				id: `${file.relPath}#0`,
				filePath: file.relPath,
				routeKind: "wildcard_app",
				origin: file.origin,
				originLabel: file.originLabel,
				ownership: file.ownership,
				domains: allHosts,
				upstream: proxyMatch ? proxyMatch[1] : "(custom)",
				flushIntervalZero: stripped.includes("flush_interval -1"),
				tlsMode: "cloudflare",
				editableStructured: false,
				readOnlyReason:
					file.origin === "custom"
						? "Custom syntax cannot be edited safely in structured mode; use Raw Editor."
						: `Managed by ${file.originLabel}; use Raw Editor to inspect or hotfix.`,
				rawSnippet: file.content,
			});
		}
		return routes;
	}

	const nonHandleLines = stripped
		.replace(
			/^\s*@[A-Za-z0-9_.-]+\s+host\s+.+$/gm,
			"",
		)
		.replace(/handle\s+@[A-Za-z0-9_.-]+\s*\{[\s\S]*?\n\}/g, "")
		.trim();

	handleBlocks.forEach((block, idx) => {
		const matcherName = block.header.replace(/^handle\s+/, "").trim();
		const domains = matcherMap.get(matcherName) ?? [matcherName];
		const parsedBody = parseSimpleReverseProxyBody(block.body);
		const singleCleanCustom =
			file.origin === "custom" &&
			handleBlocks.length === 1 &&
			matcherMap.size === 1 &&
			nonHandleLines.length === 0 &&
			parsedBody.simple &&
			!parsedBody.tlsInternal;

		routes.push({
			id: `${file.relPath}#${idx}`,
			filePath: file.relPath,
			routeKind: "wildcard_app",
			origin: file.origin,
			originLabel: file.originLabel,
			ownership: file.ownership,
			domains,
			upstream: parsedBody.upstream || "(custom)",
			flushIntervalZero: parsedBody.flushIntervalZero,
			tlsMode: "cloudflare",
			editableStructured: singleCleanCustom,
			readOnlyReason: singleCleanCustom
				? undefined
				: file.origin !== "custom"
					? `Managed by ${file.originLabel}; use Raw Editor to inspect or hotfix.`
					: "Contains multiple handles or custom directives; open in Raw Editor.",
			rawSnippet: file.content,
		});
	});

	return routes;
}

function parseSiteFile(file: CaddyConfFile): ParsedCaddyRoute[] {
	const stripped = stripCaddyComments(file.content);
	if (file.relPath === "conf/sites/apps-wildcard.caddy") {
		const summary = parseWildcardSiteSummary([file]);
		const routes: ParsedCaddyRoute[] = [];
		const baseLabel = summary.baseDomain
			? [summary.baseDomain, `*.${summary.baseDomain}`]
			: ["*"];
		routes.push({
			id: `${file.relPath}#wildcard`,
			filePath: file.relPath,
			routeKind: "standalone_site",
			origin: file.origin,
			originLabel: file.originLabel,
			ownership: null,
			domains: baseLabel,
			upstream: summary.apexWebUpstream
				? `Apex -> ${summary.apexWebUpstream} (CLI -> ${summary.apexCliUpstream ?? "none"})`
				: summary.apexCliUpstream
					? `CLI -> ${summary.apexCliUpstream} (404 browser)`
					: "Wildcard TLS container (imports conf/apps/*.caddy)",
			flushIntervalZero: false,
			tlsMode: "cloudflare",
			editableStructured: false,
			readOnlyReason:
				"Managed by Factory Core (wildcard TLS entrypoint); open in Raw Editor to inspect or hotfix.",
			rawSnippet: file.content,
		});
		return routes;
	}

	const { blocks, hasLooseDirectives } = splitTopLevelBlocks(stripped);
	const siteBlocks = blocks.filter((b) => b.header.length > 0);
	const routes: ParsedCaddyRoute[] = [];

	siteBlocks.forEach((block, idx) => {
		const domains = block.header
			.split(/[\s,]+/)
			.map((d) => d.trim().toLowerCase())
			.filter(Boolean);
		const parsedBody = parseSimpleReverseProxyBody(block.body);
		const singleCleanCustom =
			file.origin === "custom" &&
			siteBlocks.length === 1 &&
			!hasLooseDirectives &&
			parsedBody.simple;

		routes.push({
			id: `${file.relPath}#${idx}`,
			filePath: file.relPath,
			routeKind: "standalone_site",
			origin: file.origin,
			originLabel: file.originLabel,
			ownership: file.ownership,
			domains,
			upstream: parsedBody.upstream || "(custom)",
			flushIntervalZero: parsedBody.flushIntervalZero,
			tlsMode: parsedBody.tlsInternal
				? "internal"
				: parsedBody.tlsCloudflare
					? "cloudflare"
					: "acme",
			editableStructured: singleCleanCustom,
			readOnlyReason: singleCleanCustom
				? undefined
				: file.origin !== "custom"
					? `Managed by ${file.originLabel}; use Raw Editor to inspect or hotfix.`
					: "Multi-block or custom directives; open in Raw Editor.",
			rawSnippet: block.raw,
		});
	});

	return routes;
}

export function parseCaddyRoutes(files: CaddyConfFile[]): ParsedCaddyRoute[] {
	const routes: ParsedCaddyRoute[] = [];
	for (const file of files) {
		if (file.category === "app") {
			routes.push(...parseAppSnippetFile(file));
		} else if (file.category === "site") {
			routes.push(...parseSiteFile(file));
		}
	}
	return routes;
}

export function extractClaimedHosts(
	files: CaddyConfFile[],
	excludeRelPath?: string,
): Map<string, string[]> {
	const claimed = new Map<string, string[]>();
	const addHost = (host: string, relPath: string) => {
		const clean = host.trim().toLowerCase().replace(/\.+$/, "");
		if (!clean || clean.startsWith("*.")) return;
		const existing = claimed.get(clean) ?? [];
		if (!existing.includes(relPath)) existing.push(relPath);
		claimed.set(clean, existing);
	};

	for (const file of files) {
		if (excludeRelPath && file.relPath === excludeRelPath) continue;
		const stripped = stripCaddyComments(file.content);
		if (file.category === "app") {
			for (const match of stripped.matchAll(/^\s*@\S+\s+host\s+(.+)$/gm)) {
				for (const host of match[1].trim().split(/\s+/)) {
					addHost(host, file.relPath);
				}
			}
		} else if (file.category === "site" && file.relPath !== "conf/sites/apps-wildcard.caddy") {
			const { blocks } = splitTopLevelBlocks(stripped);
			for (const block of blocks) {
				if (!block.header) continue;
				for (const addr of block.header.split(/[\s,]+/)) {
					addHost(addr, file.relPath);
				}
			}
		}
	}
	return claimed;
}

export function validateStructuredRouteDomainRules(params: {
	routeKind: RouteKind;
	domains: string[];
	wildcardBaseDomain: string | null;
	existingFiles: CaddyConfFile[];
	excludeRelPath?: string;
}): string[] {
	const normalized = Array.from(
		new Set(params.domains.map(normalizeDomainToken)),
	);
	if (normalized.length === 0) {
		throw new Error("At least one domain or hostname is required.");
	}

	if (params.routeKind === "wildcard_app" && params.wildcardBaseDomain) {
		const base = params.wildcardBaseDomain.toLowerCase();
		for (const domain of normalized) {
			if (domain === base || domain.endsWith(`.${base}`)) {
				const prefix = domain === base ? "" : domain.slice(0, -(base.length + 1));
				if (RESERVED_APP_SUBDOMAINS.has(prefix)) {
					throw new Error(
						`Subdomain '${prefix}.${base}' is reserved for Factory infrastructure (${Array.from(RESERVED_APP_SUBDOMAINS).join(", ")}).`,
					);
				}
			}
		}
	}

	const claimed = extractClaimedHosts(params.existingFiles, params.excludeRelPath);
	for (const domain of normalized) {
		const owners = claimed.get(domain);
		if (owners && owners.length > 0) {
			throw new Error(
				`Domain '${domain}' is already configured in ${owners.join(", ")}.`,
			);
		}
	}

	return normalized;
}

export function renderStructuredWildcardAppRoute(params: {
	slug: string;
	domains: string[];
	upstream: string;
	flushIntervalZero?: boolean;
}): string {
	const cleanSlug = sanitizeRouteSlug(params.slug);
	const matcherId = cleanSlug.replace(/-/g, "_");
	const hostList = params.domains.join(" ");
	const proxyBlock = params.flushIntervalZero
		? `\treverse_proxy ${params.upstream} {\n\t\tflush_interval -1\n\t}\n`
		: `\treverse_proxy ${params.upstream}\n`;
	return (
		`# Managed via Resources Dashboard (route: ${cleanSlug})\n` +
		`@app_${matcherId} host ${hostList}\n` +
		`handle @app_${matcherId} {\n` +
		proxyBlock +
		`}\n`
	);
}

export function renderStructuredStandaloneSiteRoute(params: {
	domains: string[];
	upstream: string;
	flushIntervalZero?: boolean;
	tlsInternal?: boolean;
}): string {
	const addresses = params.domains.join(", ");
	const tlsLine = params.tlsInternal ? `\ttls internal\n` : "";
	const proxyBlock = params.flushIntervalZero
		? `\treverse_proxy ${params.upstream} {\n\t\tflush_interval -1\n\t}\n`
		: `\treverse_proxy ${params.upstream}\n`;
	return (
		`# Managed via Resources Dashboard\n` +
		`${addresses} {\n` +
		tlsLine +
		proxyBlock +
		`}\n`
	);
}

export function enforceRawSafetyGates(params: {
	relPath: string;
	action: "write" | "delete";
	nextContent?: string;
	existingFiles: CaddyConfFile[];
	confirmProtected: boolean;
}): void {
	const { relPath, action, nextContent, existingFiles, confirmProtected } = params;
	const existing = existingFiles.find((f) => f.relPath === relPath);

	if (action === "delete") {
		if (relPath === "conf/Caddyfile") {
			throw new Error("Deleting conf/Caddyfile is forbidden.");
		}
		if (existing?.isProtected && !confirmProtected) {
			throw new Error(
				`Deleting protected file '${relPath}' (${existing.originLabel}) requires explicit confirmation.`,
			);
		}
		return;
	}

	if (relPath === "conf/Caddyfile") {
		const hasSitesFiles = existingFiles.some(
			(f) => f.relPath.startsWith("conf/sites/") && f.relPath.endsWith(".caddy"),
		);
		if (hasSitesFiles && !caddyfileImportsSites(nextContent ?? "") && !confirmProtected) {
			throw new Error(
				"Caddyfile no longer includes 'import /etc/caddy/sites/*.caddy'. Confirm protected change to proceed.",
			);
		}
	}

	if (existing?.isProtected && relPath !== "conf/Caddyfile" && !confirmProtected) {
		throw new Error(
			`Modifying protected file '${relPath}' (${existing.originLabel}) requires explicit confirmation.`,
		);
	}
}
