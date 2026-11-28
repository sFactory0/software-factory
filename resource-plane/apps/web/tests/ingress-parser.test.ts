import test from "node:test";
import assert from "node:assert/strict";
import {
	caddyfileImportsSites,
	classifyConfFile,
	enforceRawSafetyGates,
	extractClaimedHosts,
	normalizeDomainToken,
	normalizeUpstream,
	parseCaddyRoutes,
	parseWildcardSiteSummary,
	renderStructuredStandaloneSiteRoute,
	renderStructuredWildcardAppRoute,
	sanitizeRouteSlug,
	validateConfRelPath,
	validateStructuredRouteDomainRules,
} from "../services/ingress/_parser";
import type { CaddyConfFile, HostedAppOwnership } from "../services/ingress/_types";

test("Host Ingress Parser & Safety Gates", async (t) => {
	await t.test("validateConfRelPath enforces strict conf/ containment and rejects transient names", () => {
		assert.strictEqual(validateConfRelPath("conf/Caddyfile"), "conf/Caddyfile");
		assert.strictEqual(
			validateConfRelPath("conf/sites/custom.caddy"),
			"conf/sites/custom.caddy",
		);
		assert.strictEqual(
			validateConfRelPath("conf/snippets/common/headers.caddy"),
			"conf/snippets/common/headers.caddy",
		);

		for (const bad of [
			"",
			"/opt/caddy/conf/Caddyfile",
			"../.env",
			"conf/../.env",
			".env",
			"docker-compose.override.yml",
			"conf/",
			"conf\\sites\\a.caddy",
			"conf/sites/a.caddy.bak",
			"conf/sites/.gitkeep",
			"conf/sites/bad\nname.caddy",
		]) {
			assert.throws(() => validateConfRelPath(bad), /Invalid|Refusing|Path must be relative/);
		}
	});

	await t.test("classifyConfFile identifies Factory Core, Hosted App, and Custom origins", () => {
		const registry = new Map<string, HostedAppOwnership>([
			[
				"notes-app",
				{
					version: 1,
					repo_name: "notes-app",
					owner: "acme",
					app_slug: "notes-app",
					remote_dir: "/root/notes-app",
					container_name: "notes-app-web",
				},
			],
		]);

		const core = classifyConfFile(
			"conf/apps/resource-plane.caddy",
			"@app_resource_plane host resources.apps.example.com",
			registry,
		);
		assert.strictEqual(core.origin, "factory_core");
		assert.strictEqual(core.isProtected, true);
		assert.strictEqual(core.canDelete, true);

		const caddyfile = classifyConfFile("conf/Caddyfile", "{\n}\n", registry);
		assert.strictEqual(caddyfile.origin, "factory_core");
		assert.strictEqual(caddyfile.canDelete, false);

		const hostedInline = classifyConfFile(
			"conf/apps/billing.caddy",
			'# Managed by deploy-app (app: billing)\n# Hosted App ownership: {"app_slug":"billing","container_name":"billing-web","owner":"acme","remote_dir":"/root/billing","repo_name":"billing-api","version":1}\n@app_billing host billing.apps.example.com\nhandle @app_billing {\n\treverse_proxy billing-web:3000\n}\n',
			registry,
		);
		assert.strictEqual(hostedInline.origin, "hosted_app");
		assert.strictEqual(hostedInline.originLabel, "Hosted App (acme/billing-api)");
		assert.strictEqual(hostedInline.ownership?.container_name, "billing-web");

		const hostedRegistry = classifyConfFile(
			"conf/apps/notes-app.caddy",
			"@app_notes_app host notes.apps.example.com\nhandle @app_notes_app {\n\treverse_proxy notes-app-web:3000\n}\n",
			registry,
		);
		assert.strictEqual(hostedRegistry.origin, "hosted_app");
		assert.strictEqual(hostedRegistry.originLabel, "Hosted App (acme/notes-app)");

		const custom = classifyConfFile(
			"conf/sites/custom-blog.caddy",
			"blog.example.com {\n\treverse_proxy blog:8080\n}\n",
			registry,
		);
		assert.strictEqual(custom.origin, "custom");
		assert.strictEqual(custom.isProtected, false);
	});

	await t.test("parseCaddyRoutes parses wildcard, hosted app, custom structured, and raw-only routes", () => {
		const files: CaddyConfFile[] = [
			{
				relPath: "conf/sites/apps-wildcard.caddy",
				category: "site",
				origin: "factory_core",
				originLabel: "Factory Core (Wildcard Ingress)",
				ownership: null,
				isProtected: true,
				canDelete: true,
				sizeBytes: 0,
				content: `# Managed
apps.example.com, *.apps.example.com {
	tls {
		dns cloudflare {env.CLOUDFLARE_DNS_API_TOKEN}
	}
	import /etc/caddy/apps/*.caddy
	@sandbox_dashboard_cli {
		host apps.example.com
		path /launch /snapshot
	}
	handle @sandbox_dashboard_cli {
		reverse_proxy https://backend.modal.run {
			flush_interval -1
		}
	}
	@sandbox_dashboard host apps.example.com
	handle @sandbox_dashboard {
		reverse_proxy sandbox-dashboard-web:3000 {
			flush_interval -1
		}
	}
}
`,
			},
			{
				relPath: "conf/apps/billing.caddy",
				category: "app",
				origin: "hosted_app",
				originLabel: "Hosted App (acme/billing)",
				ownership: null,
				isProtected: true,
				canDelete: true,
				sizeBytes: 0,
				content:
					"@app_billing host billing.apps.example.com\nhandle @app_billing {\n\treverse_proxy billing-web:3000\n}\n",
			},
			{
				relPath: "conf/apps/custom-preview.caddy",
				category: "app",
				origin: "custom",
				originLabel: "Custom",
				ownership: null,
				isProtected: false,
				canDelete: true,
				sizeBytes: 0,
				content: renderStructuredWildcardAppRoute({
					slug: "custom-preview",
					domains: ["preview.apps.example.com"],
					upstream: "preview:3000",
					flushIntervalZero: true,
				}),
			},
			{
				relPath: "conf/sites/custom-api.caddy",
				category: "site",
				origin: "custom",
				originLabel: "Custom",
				ownership: null,
				isProtected: false,
				canDelete: true,
				sizeBytes: 0,
				content: renderStructuredStandaloneSiteRoute({
					domains: ["api.custom.org"],
					upstream: "api-svc:8080",
					tlsInternal: true,
				}),
			},
			{
				relPath: "conf/sites/complex.caddy",
				category: "site",
				origin: "custom",
				originLabel: "Custom",
				ownership: null,
				isProtected: false,
				canDelete: true,
				sizeBytes: 0,
				content:
					"complex.example.com {\n\theader X-Custom 1\n\treverse_proxy svc:9000\n}\n",
			},
		];

		const summary = parseWildcardSiteSummary(files);
		assert.strictEqual(summary.present, true);
		assert.strictEqual(summary.baseDomain, "apps.example.com");
		assert.strictEqual(summary.apexCliUpstream, "https://backend.modal.run");
		assert.strictEqual(summary.apexWebUpstream, "sandbox-dashboard-web:3000");

		const routes = parseCaddyRoutes(files);
		assert.strictEqual(routes.length, 5);

		const wildcard = routes.find((r) => r.filePath === "conf/sites/apps-wildcard.caddy");
		assert.strictEqual(wildcard?.editableStructured, false);

		const hosted = routes.find((r) => r.filePath === "conf/apps/billing.caddy");
		assert.strictEqual(hosted?.editableStructured, false);
		assert.deepStrictEqual(hosted?.domains, ["billing.apps.example.com"]);

		const customApp = routes.find((r) => r.filePath === "conf/apps/custom-preview.caddy");
		assert.strictEqual(customApp?.editableStructured, true);
		assert.strictEqual(customApp?.flushIntervalZero, true);
		assert.strictEqual(customApp?.upstream, "preview:3000");

		const customSite = routes.find((r) => r.filePath === "conf/sites/custom-api.caddy");
		assert.strictEqual(customSite?.editableStructured, true);
		assert.strictEqual(customSite?.tlsMode, "internal");

		const complexSite = routes.find((r) => r.filePath === "conf/sites/complex.caddy");
		assert.strictEqual(complexSite?.editableStructured, false);
	});

	await t.test("collision detection and reserved subdomains block conflicts", () => {
		const existingFiles: CaddyConfFile[] = [
			{
				relPath: "conf/apps/billing.caddy",
				category: "app",
				origin: "hosted_app",
				originLabel: "Hosted App (acme/billing)",
				ownership: null,
				isProtected: true,
				canDelete: true,
				sizeBytes: 0,
				content: "@app_billing host billing.apps.example.com\n",
			},
			{
				relPath: "conf/sites/extra.caddy",
				category: "site",
				origin: "custom",
				originLabel: "Custom",
				ownership: null,
				isProtected: false,
				canDelete: true,
				sizeBytes: 0,
				content: "blog.example.com {\n\treverse_proxy blog:80\n}\n",
			},
		];

		const claimed = extractClaimedHosts(existingFiles);
		assert.deepStrictEqual(claimed.get("billing.apps.example.com"), [
			"conf/apps/billing.caddy",
		]);
		assert.deepStrictEqual(claimed.get("blog.example.com"), [
			"conf/sites/extra.caddy",
		]);

		assert.throws(
			() =>
				validateStructuredRouteDomainRules({
					routeKind: "wildcard_app",
					domains: ["resources.apps.example.com"],
					wildcardBaseDomain: "apps.example.com",
					existingFiles,
				}),
			/reserved for Factory infrastructure/,
		);

		assert.throws(
			() =>
				validateStructuredRouteDomainRules({
					routeKind: "wildcard_app",
					domains: ["billing.apps.example.com"],
					wildcardBaseDomain: "apps.example.com",
					existingFiles,
				}),
			/already configured/,
		);

		const ok = validateStructuredRouteDomainRules({
			routeKind: "standalone_site",
			domains: ["blog.example.com"],
			wildcardBaseDomain: "apps.example.com",
			existingFiles,
			excludeRelPath: "conf/sites/extra.caddy",
		});
		assert.deepStrictEqual(ok, ["blog.example.com"]);
	});

	await t.test("enforceRawSafetyGates protects Caddyfile, sites import, and Factory Core files", () => {
		const files: CaddyConfFile[] = [
			{
				relPath: "conf/Caddyfile",
				category: "caddyfile",
				origin: "factory_core",
				originLabel: "Factory Core (Root Caddyfile)",
				ownership: null,
				isProtected: true,
				canDelete: false,
				sizeBytes: 0,
				content: "{\n}\nimport /etc/caddy/sites/*.caddy\n",
			},
			{
				relPath: "conf/sites/apps-wildcard.caddy",
				category: "site",
				origin: "factory_core",
				originLabel: "Factory Core (Wildcard Ingress)",
				ownership: null,
				isProtected: true,
				canDelete: true,
				sizeBytes: 0,
				content: "apps.example.com {}",
			},
		];

		assert.strictEqual(caddyfileImportsSites("import /etc/caddy/sites/*.caddy\n"), true);
		assert.strictEqual(caddyfileImportsSites("# import /etc/caddy/sites/*.caddy\n"), false);

		assert.throws(
			() =>
				enforceRawSafetyGates({
					relPath: "conf/Caddyfile",
					action: "delete",
					existingFiles: files,
					confirmProtected: true,
				}),
			/forbidden/,
		);

		assert.throws(
			() =>
				enforceRawSafetyGates({
					relPath: "conf/Caddyfile",
					action: "write",
					nextContent: "{\n}\n",
					existingFiles: files,
					confirmProtected: false,
				}),
			/import \/etc\/caddy\/sites\/\*\.caddy/,
		);

		assert.doesNotThrow(() =>
			enforceRawSafetyGates({
				relPath: "conf/Caddyfile",
				action: "write",
				nextContent: "{\n}\n",
				existingFiles: files,
				confirmProtected: true,
			}),
		);

		assert.throws(
			() =>
				enforceRawSafetyGates({
					relPath: "conf/sites/apps-wildcard.caddy",
					action: "write",
					nextContent: "changed {}",
					existingFiles: files,
					confirmProtected: false,
				}),
			/requires explicit confirmation/,
		);
	});

	await t.test("normalizeDomainToken, normalizeUpstream, and sanitizeRouteSlug sanitize inputs", () => {
		assert.strictEqual(
			normalizeDomainToken("https://API.Example.com/"),
			"api.example.com",
		);
		assert.strictEqual(normalizeUpstream("http://svc:3000/"), "http://svc:3000");
		assert.strictEqual(normalizeUpstream("db-host-web:3000"), "db-host-web:3000");
		assert.throws(() => normalizeUpstream("app:3000; bad"), /forbidden|not allowed/);
		assert.strictEqual(sanitizeRouteSlug("My App Preview!"), "my-app-preview");
	});
});

test("raw Hosted App edits require confirmation before replacing managed routes", () => {
	const relPath = "conf/apps/billing.caddy";
	const content = "# Managed by deploy-app (app: billing)\n@app_billing host billing.example.com\nhandle @app_billing {\n\treverse_proxy billing-web:3000\n}\n";
	const existing: CaddyConfFile = {
		relPath, content, sizeBytes: Buffer.byteLength(content),
		...classifyConfFile(relPath, content, new Map()),
	};
	const input = { relPath, action: "write" as const, nextContent: "replacement", existingFiles: [existing] };
	assert.throws(() => enforceRawSafetyGates({ ...input, confirmProtected: false }), /requires explicit confirmation/);
	assert.doesNotThrow(() => enforceRawSafetyGates({ ...input, confirmProtected: true }));
});
