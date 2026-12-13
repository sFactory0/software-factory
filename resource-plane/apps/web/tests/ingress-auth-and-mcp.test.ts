import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import React from "react";
import { renderToString } from "react-dom/server";
import { NextRequest } from "next/server";
import { middleware } from "../middleware";
import { isExemptFromBasicAuth } from "../lib/auth-middleware";
import IngressClient from "../app/ingress/ingress-client";
import type { IngressSnapshot } from "../services/ingress/_types";

test("Host Ingress Auth Boundary, MCP Exclusion, and UI SSR", async (t) => {
	const origUser = process.env.WEB_UI_USERNAME;
	const origPass = process.env.WEB_UI_PASSWORD;
	const origEnv = process.env.NODE_ENV;

	t.after(() => {
		if (origUser === undefined) delete process.env.WEB_UI_USERNAME;
		else process.env.WEB_UI_USERNAME = origUser;
		if (origPass === undefined) delete process.env.WEB_UI_PASSWORD;
		else process.env.WEB_UI_PASSWORD = origPass;
		;(process.env as Record<string, string | undefined>).NODE_ENV = origEnv;
	});

	await t.test("/ingress and /api/ingress/summary strictly require Basic Auth", () => {
		assert.strictEqual(isExemptFromBasicAuth("/ingress"), false);
		assert.strictEqual(isExemptFromBasicAuth("/api/ingress/summary"), false);

		;(process.env as Record<string, string | undefined>).NODE_ENV = "production";
		process.env.WEB_UI_USERNAME = "operator";
		process.env.WEB_UI_PASSWORD = "strong-password";

		assert.strictEqual(
			middleware(new NextRequest("http://localhost:3000/ingress")).status,
			401,
		);
		assert.strictEqual(
			middleware(new NextRequest("http://localhost:3000/api/ingress/summary")).status,
			401,
		);

		const authHeader =
			"Basic " + Buffer.from("operator:strong-password").toString("base64");
		assert.strictEqual(
			middleware(
				new NextRequest("http://localhost:3000/ingress", {
					headers: { Authorization: authHeader },
				}),
			).status,
			200,
		);
		assert.strictEqual(
			middleware(
				new NextRequest("http://localhost:3000/api/ingress/summary", {
					headers: { Authorization: authHeader },
				}),
			).status,
			200,
		);
	});

	await t.test("middleware enforces WEB_UI_* strictly with zero fallback and fails closed in production", () => {
		const saved: Record<string, string | undefined> = {};
		const names = [
			"WEB_UI_USERNAME",
			"WEB_UI_PASSWORD",
			"BASIC_AUTH_USERNAME",
			"BASIC_AUTH_PASSWORD",
			"CONTROL_PLANE_USERNAME",
			"CONTROL_PLANE_PASSWORD",
		];
		for (const name of names) {
			saved[name] = process.env[name];
			delete process.env[name];
		}
		try {
			;(process.env as Record<string, string | undefined>).NODE_ENV = "production";
			process.env.BASIC_AUTH_USERNAME = "legacy-admin";
			process.env.BASIC_AUTH_PASSWORD = "legacy-password";
			process.env.CONTROL_PLANE_USERNAME = "legacy-cp";
			process.env.CONTROL_PLANE_PASSWORD = "legacy-cp-password";

			// Missing WEB_UI_* in production fails closed with 500 even when legacy env vars exist
			const misconfigured = middleware(new NextRequest("http://localhost:3000/"));
			assert.strictEqual(misconfigured.status, 500);

			// Exempt routes still bypass Basic Auth in production
			assert.strictEqual(middleware(new NextRequest("http://localhost:3000/api/health")).status, 200);
			assert.strictEqual(middleware(new NextRequest("http://localhost:3000/api/ca.crt")).status, 200);
			assert.strictEqual(middleware(new NextRequest("http://localhost:3000/api/mcp")).status, 200);
			assert.strictEqual(middleware(new NextRequest("http://localhost:3000/mcp")).status, 200);

			process.env.WEB_UI_USERNAME = "operator";
			process.env.WEB_UI_PASSWORD = "shared-password";

			const unauth = middleware(new NextRequest("http://localhost:3000/"));
			assert.strictEqual(unauth.status, 401);
			assert.strictEqual(
				unauth.headers.get("WWW-Authenticate"),
				'Basic realm="Resources Dashboard", charset="UTF-8"',
			);

			const legacyAttempt = Buffer.from("legacy-admin:legacy-password").toString("base64");
			assert.strictEqual(
				middleware(
					new NextRequest("http://localhost:3000/projects", {
						headers: { Authorization: `Basic ${legacyAttempt}` },
					}),
				).status,
				401,
			);

			const validAttempt = Buffer.from("operator:shared-password").toString("base64");
			assert.strictEqual(
				middleware(
					new NextRequest("http://localhost:3000/projects", {
						headers: { Authorization: `Basic ${validAttempt}` },
					}),
				).status,
				200,
			);
		} finally {
			for (const name of names) {
				if (saved[name] === undefined) delete process.env[name];
				else process.env[name] = saved[name];
			}
		}
	});

	await t.test("MCP server registers zero Caddy or Host Ingress tools", () => {
		const mcpSource = fs.readFileSync(
			path.resolve(process.cwd(), "mcp/server.ts"),
			"utf8",
		);
		assert.strictEqual(/caddy|host_ingress|ingress/i.test(mcpSource), false);
	});

	await t.test("IngressClient renders not-detected state and detected state cleanly", () => {
		const notDetectedSnap: IngressSnapshot = {
			detected: false,
			caddyDir: "/opt/caddy",
			diagnostics: {
				detected: false,
				caddyDir: "/opt/caddy",
				containerName: "caddy",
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

		const notDetectedHtml = renderToString(
			React.createElement(IngressClient, { initialSnapshot: notDetectedSnap }),
		);
		assert.ok(notDetectedHtml.includes("Host Ingress Proxy (Caddy)"));
		assert.ok(notDetectedHtml.includes("Host Ingress Proxy not detected"));

		const detectedSnap: IngressSnapshot = {
			detected: true,
			caddyDir: "/opt/caddy",
			diagnostics: {
				...notDetectedSnap.diagnostics,
				detected: true,
				dockerConnected: true,
				containerRunning: true,
				containerStatus: "running",
				hasCloudflareModule: true,
				cloudflareTokenConfigured: true,
				networks: ["dbhost-network"],
			},
			files: [
				{
					relPath: "conf/Caddyfile",
					category: "caddyfile",
					origin: "factory_core",
					originLabel: "Factory Core (Root Caddyfile)",
					ownership: null,
					isProtected: true,
					canDelete: false,
					content: "{\n}\nimport /etc/caddy/sites/*.caddy\n",
					sizeBytes: 38,
				},
			],
			routes: [
				{
					id: "conf/apps/resource-plane.caddy#0",
					filePath: "conf/apps/resource-plane.caddy",
					routeKind: "wildcard_app",
					origin: "factory_core",
					originLabel: "Factory Core (Resources Dashboard)",
					ownership: null,
					domains: ["resources.apps.example.com"],
					upstream: "db-host-web:3000",
					flushIntervalZero: false,
					tlsMode: "cloudflare",
					editableStructured: false,
					rawSnippet: "",
				},
			],
			wildcardSite: {
				present: true,
				baseDomain: "apps.example.com",
				apexConfigured: true,
				apexCliUpstream: null,
				apexWebUpstream: "sandbox-dashboard-web:3000",
			},
			upstreamCandidates: [],
			validation: { valid: true, message: "Valid" },
			pendingRecoveryNotice: null,
		};

		const detectedHtml = renderToString(
			React.createElement(IngressClient, { initialSnapshot: detectedSnap }),
		);
		assert.ok(detectedHtml.includes("resources.apps.example.com"));
		assert.ok(detectedHtml.includes("db-host-web:3000"));
		assert.ok(detectedHtml.includes("Factory Core (Resources Dashboard)"));
	});
});
