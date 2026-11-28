import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import {
	createRawConfFile,
	deleteRawConfFile,
	deleteStructuredRoute,
	getIngressSnapshot,
	reloadCurrentIngress,
	saveRawConfFile,
	saveStructuredRoute,
	validateCurrentIngress,
} from "../services/ingress";

interface MockDockerState {
	running: boolean;
	failValidate: boolean;
	failReload: boolean;
	failExecTransport: boolean;
	execCalls: string[][];
}

function encodeDockerFrame(streamType: 1 | 2, text: string): Buffer {
	const payload = Buffer.from(text, "utf8");
	const header = Buffer.alloc(8);
	header[0] = streamType;
	header.writeUInt32BE(payload.length, 4);
	return Buffer.concat([header, payload]);
}

function startMockDockerServer(
	socketPath: string,
	state: MockDockerState,
): Promise<http.Server> {
	const execCommands = new Map<string, string[]>();
	const execOutcomes = new Map<string, number>();
	let counter = 0;

	const server = http.createServer((req, res) => {
		const urlPath = req.url ?? "";
		const chunks: Buffer[] = [];
		req.on("data", (c: Buffer) => chunks.push(c));
		req.on("end", () => {
			const bodyStr = Buffer.concat(chunks).toString("utf8");

			if (urlPath === "/_ping") {
				res.writeHead(200);
				res.end("OK");
				return;
			}

			if (urlPath.startsWith("/containers/json")) {
				res.writeHead(200, { "Content-Type": "application/json" });
				res.end(
					JSON.stringify([
						{
							Id: "caddy-id",
							Names: ["/caddy"],
							Image: "sf-caddy-cloudflare:2-alpine",
							State: state.running ? "running" : "exited",
							Status: "Up 10 minutes",
							Ports: [{ IP: "0.0.0.0", PrivatePort: 443, PublicPort: 443, Type: "tcp" }],
							NetworkSettings: { Networks: { "dbhost-network": {} } },
						},
						{
							Id: "app-id",
							Names: ["/demo-app-web"],
							Image: "demo-app:latest",
							State: "running",
							Status: "Up 5 minutes",
							Ports: [{ PrivatePort: 3000, Type: "tcp" }],
							NetworkSettings: { Networks: { "dbhost-network": {} } },
						},
					]),
				);
				return;
			}

			if (urlPath === "/containers/caddy/json") {
				res.writeHead(200, { "Content-Type": "application/json" });
				res.end(
					JSON.stringify({
						Id: "caddy-container-123",
						Name: "/caddy",
						State: {
							Status: state.running ? "running" : "exited",
							Running: state.running,
							Paused: false,
							Restarting: false,
							Dead: false,
							ExitCode: 0,
							Error: "",
							StartedAt: "2026-11-28T00:00:00Z",
						},
						Config: { Image: "sf-caddy-cloudflare:2-alpine" },
						NetworkSettings: {
							Ports: { "443/tcp": [{ HostIp: "0.0.0.0", HostPort: "443" }] },
							Networks: { "dbhost-network": {}, shared_net: {} },
						},
						HostConfig: {},
					}),
				);
				return;
			}

			if (urlPath.startsWith("/containers/caddy/logs")) {
				res.writeHead(200);
				res.end(
					Buffer.concat([
						encodeDockerFrame(1, "2026-11-28T01:00:00Z caddy started\n"),
						encodeDockerFrame(
							1,
							"CLOUDFLARE_DNS_API_TOKEN=super-secret-value-in-logs\n",
						),
					]),
				);
				return;
			}

			if (urlPath === "/containers/caddy/exec" && req.method === "POST") {
				if (state.failExecTransport) {
					res.writeHead(503);
					res.end("Docker exec temporarily unavailable");
					return;
				}
				counter += 1;
				const id = `exec-${counter}`;
				const parsed = JSON.parse(bodyStr) as { Cmd: string[] };
				execCommands.set(id, parsed.Cmd);
				state.execCalls.push(parsed.Cmd);
				res.writeHead(201, { "Content-Type": "application/json" });
				res.end(JSON.stringify({ Id: id }));
				return;
			}

			const startMatch = urlPath.match(/^\/exec\/([^/]+)\/start$/);
			if (startMatch && req.method === "POST") {
				const id = startMatch[1];
				const cmd = execCommands.get(id) ?? [];
				const cmdStr = cmd.join(" ");
				if (cmdStr.includes("caddy version")) {
					execOutcomes.set(id, 0);
					res.writeHead(200);
					res.end(encodeDockerFrame(1, "v2.8.4 h1:abc\n"));
					return;
				}
				if (cmdStr.includes("caddy list-modules")) {
					execOutcomes.set(id, 0);
					res.writeHead(200);
					res.end(
						encodeDockerFrame(
							1,
							"http.handlers.reverse_proxy\ndns.providers.cloudflare\n",
						),
					);
					return;
				}
				if (cmdStr.includes("caddy validate")) {
					if (state.failValidate) {
						execOutcomes.set(id, 1);
						res.writeHead(200);
						res.end(
							encodeDockerFrame(
								2,
								"Error: adapting config using caddyfile: unrecognized directive 'broken'\n",
							),
						);
						return;
					}
					execOutcomes.set(id, 0);
					res.writeHead(200);
					res.end(encodeDockerFrame(1, "Valid configuration\n"));
					return;
				}
				if (cmdStr.includes("caddy reload")) {
					if (state.failReload) {
						execOutcomes.set(id, 1);
						res.writeHead(200);
						res.end(encodeDockerFrame(2, "reload failed: admin endpoint error\n"));
						return;
					}
					execOutcomes.set(id, 0);
					res.writeHead(200);
					res.end(encodeDockerFrame(1, ""));
					return;
				}
				execOutcomes.set(id, 0);
				res.writeHead(200);
				res.end();
				return;
			}

			const inspectMatch = urlPath.match(/^\/exec\/([^/]+)\/json$/);
			if (inspectMatch && req.method === "GET") {
				const id = inspectMatch[1];
				res.writeHead(200, { "Content-Type": "application/json" });
				res.end(JSON.stringify({ ExitCode: execOutcomes.get(id) ?? 0 }));
				return;
			}

			res.writeHead(404);
			res.end("Not Found");
		});
	});

	return new Promise((resolve) => {
		server.listen(socketPath, () => resolve(server));
	});
}

test("Host Ingress Service Lifecycle, Inodes, Rollback, and Secret Isolation", async (t) => {
	const origCaddyDir = process.env.CADDY_DIR;
	const origSocket = process.env.DOCKER_SOCKET_PATH;
	const origContainer = process.env.CADDY_CONTAINER_NAME;

	t.after(() => {
		if (origCaddyDir === undefined) delete process.env.CADDY_DIR;
		else process.env.CADDY_DIR = origCaddyDir;
		if (origSocket === undefined) delete process.env.DOCKER_SOCKET_PATH;
		else process.env.DOCKER_SOCKET_PATH = origSocket;
		if (origContainer === undefined) delete process.env.CADDY_CONTAINER_NAME;
		else process.env.CADDY_CONTAINER_NAME = origContainer;
	});

	await t.test("missing CADDY_DIR returns detected=false without spawning or creating files", async () => {
		const missingDir = path.join(os.tmpdir(), `missing-caddy-${Date.now()}`);
		process.env.CADDY_DIR = missingDir;
		const snap = await getIngressSnapshot();
		assert.strictEqual(snap.detected, false);
		assert.strictEqual(fs.existsSync(missingDir), false);
	});

	await t.test("full lifecycle: snapshot, secret non-leakage, inode preservation, rollback, and pending recovery block", async () => {
		const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "ingress-svc-test-"));
		const caddyDir = path.join(tmpRoot, "caddy");
		const sockPath = path.join(tmpRoot, "docker.sock");

		fs.mkdirSync(path.join(caddyDir, "conf", "sites"), { recursive: true });
		fs.mkdirSync(path.join(caddyDir, "conf", "apps"), { recursive: true });
		fs.mkdirSync(path.join(caddyDir, ".factory-apps"), { recursive: true });

		fs.writeFileSync(
			path.join(caddyDir, "conf", "Caddyfile"),
			"{\n}\n\nimport /etc/caddy/sites/*.caddy\n",
		);
		fs.writeFileSync(
			path.join(caddyDir, "conf", "sites", "apps-wildcard.caddy"),
			"apps.example.com, *.apps.example.com {\n\ttls {\n\t\tdns cloudflare {env.CLOUDFLARE_DNS_API_TOKEN}\n\t}\n\timport /etc/caddy/apps/*.caddy\n}\n",
		);
		fs.writeFileSync(
			path.join(caddyDir, "conf", "apps", "resource-plane.caddy"),
			"@app_resource_plane host resources.apps.example.com\nhandle @app_resource_plane {\n\treverse_proxy db-host-web:3000\n}\n",
		);
		fs.writeFileSync(
			path.join(caddyDir, "docker-compose.override.yml"),
			"services:\n  caddy:\n    networks:\n      - shared_net\n",
		);
		const secretToken = "cf_secret_token_never_expose_12345";
		fs.writeFileSync(
			path.join(caddyDir, ".env"),
			`CLOUDFLARE_DNS_API_TOKEN=${secretToken}\n`,
			{ mode: 0o600 },
		);

		const state: MockDockerState = {
			running: true,
			failValidate: false,
			failReload: false,
			failExecTransport: false,
			execCalls: [],
		};
		const server = await startMockDockerServer(sockPath, state);

		process.env.CADDY_DIR = caddyDir;
		process.env.DOCKER_SOCKET_PATH = sockPath;
		process.env.CADDY_CONTAINER_NAME = "caddy";

		try {
			// 1. Snapshot hides secret token and surfaces diagnostics + upstream candidates
			const snap = await getIngressSnapshot();
			assert.strictEqual(snap.detected, true);
			assert.strictEqual(snap.diagnostics.containerRunning, true);
			assert.strictEqual(snap.diagnostics.hasCloudflareModule, true);
			assert.strictEqual(snap.diagnostics.cloudflareTokenConfigured, true);
			assert.strictEqual(snap.diagnostics.caddyVersion, "v2.8.4 h1:abc");
			assert.ok(snap.diagnostics.networks.includes("dbhost-network"));
			assert.ok(snap.diagnostics.composeOverride?.includes("shared_net"));
			assert.ok(
				snap.upstreamCandidates.some((c) =>
					c.suggestedUpstreams.includes("demo-app-web:3000"),
				),
			);
			const serializedSnap = JSON.stringify(snap);
			assert.strictEqual(serializedSnap.includes(secretToken), false);
			assert.strictEqual(
				serializedSnap.includes("super-secret-value-in-logs"),
				false,
			);

			// 2. Structured route creation + active stamp
			const created = await saveStructuredRoute({
				routeKind: "wildcard_app",
				slug: "preview-ui",
				domains: ["preview.apps.example.com"],
				upstream: "demo-app-web:3000",
				flushIntervalZero: true,
			});
			assert.strictEqual(created.success, true);
			assert.strictEqual(created.changed, true);
			assert.strictEqual(created.backupReminder, true);
			const routeFile = path.join(caddyDir, "conf", "apps", "preview-ui.caddy");
			assert.strictEqual(fs.existsSync(routeFile), true);
			assert.strictEqual(
				fs.existsSync(path.join(caddyDir, ".factory-ingress-active")),
				true,
			);

			// 3. Inode preservation on existing file update (Caddyfile & route)
			const caddyfilePath = path.join(caddyDir, "conf", "Caddyfile");
			const originalInode = fs.statSync(caddyfilePath).ino;
			const updatedCaddyfile = await saveRawConfFile({
				relPath: "conf/Caddyfile",
				content: "{\n\temail ops@example.com\n}\n\nimport /etc/caddy/sites/*.caddy\n",
				confirmProtected: false,
			});
			assert.strictEqual(updatedCaddyfile.success, true);
			assert.strictEqual(fs.statSync(caddyfilePath).ino, originalInode);

			// Transport errors must restore disk state just like validation failures.
			const previousConfig = fs.readFileSync(caddyfilePath, "utf8");
			state.failExecTransport = true;
			const unavailableDocker = await saveRawConfFile({
				relPath: "conf/Caddyfile",
				content: previousConfig + "# transport failure\n",
				confirmProtected: true,
			});
			assert.strictEqual(unavailableDocker.success, false);
			assert.strictEqual(unavailableDocker.rolledBack, true);
			assert.strictEqual(fs.readFileSync(caddyfilePath, "utf8"), previousConfig);
			state.failExecTransport = false;

			// 4. Failed caddy validate rolls back existing file preserving inode
			state.failValidate = true;
			const badEdit = await saveRawConfFile({
				relPath: "conf/Caddyfile",
				content: "broken directive {\nimport /etc/caddy/sites/*.caddy\n",
				confirmProtected: true,
			});
			assert.strictEqual(badEdit.success, false);
			assert.strictEqual(badEdit.rolledBack, true);
			assert.strictEqual(badEdit.validated, false);
			assert.match(badEdit.errorDetail ?? "", /unrecognized directive/);
			assert.strictEqual(fs.statSync(caddyfilePath).ino, originalInode);
			assert.match(fs.readFileSync(caddyfilePath, "utf8"), /ops@example\.com/);

			// 5. Failed caddy validate on newly created file removes the new file on rollback
			const badCreate = await createRawConfFile({
				relPath: "conf/sites/bad-new.caddy",
				content: "bad.example.com {\n\tbroken\n}\n",
			});
			assert.strictEqual(badCreate.success, false);
			assert.strictEqual(badCreate.rolledBack, true);
			assert.strictEqual(
				fs.existsSync(path.join(caddyDir, "conf", "sites", "bad-new.caddy")),
				false,
			);

			// 6. Failed reload rolls back as well
			state.failValidate = false;
			state.failReload = true;
			const badReload = await saveStructuredRoute({
				existingRelPath: "conf/apps/preview-ui.caddy",
				routeKind: "wildcard_app",
				domains: ["preview.apps.example.com"],
				upstream: "demo-app-web:4000",
			});
			assert.strictEqual(badReload.success, false);
			assert.strictEqual(badReload.rolledBack, true);
			assert.strictEqual(badReload.validated, true);
			assert.strictEqual(badReload.reloaded, false);
			assert.match(fs.readFileSync(routeFile, "utf8"), /demo-app-web:3000/);

			// 7. Manual validate + reload
			state.failReload = false;
			const val = await validateCurrentIngress();
			assert.strictEqual(val.valid, true);
			const rel = await reloadCurrentIngress();
			assert.strictEqual(rel.success, true);

			// 8. Pending recovery blocks edits until cleared
			const pendingDir = path.join(caddyDir, ".factory-ingress-pending");
			fs.mkdirSync(pendingDir, { recursive: true });
			fs.writeFileSync(path.join(pendingDir, "ready"), "1");
			await assert.rejects(
				() => deleteStructuredRoute("conf/apps/preview-ui.caddy"),
				/factory-ingress-pending/,
			);
			fs.rmSync(pendingDir, { recursive: true, force: true });

			// 9. Symlink inside conf/ is rejected cleanly
			const symlinkPath = path.join(caddyDir, "conf", "sites", "link.caddy");
			fs.symlinkSync(path.join(caddyDir, ".env"), symlinkPath);
			await assert.rejects(
				() =>
					createRawConfFile({
						relPath: "conf/sites/link.caddy",
						content: "link.example.com {\n\treverse_proxy app:3000\n}\n",
					}),
				/symlink/,
			);
			fs.rmSync(symlinkPath, { force: true });

			// 10. OS flock contention waits cleanly until external holder releases
			const { spawn } = await import("node:child_process");
			const lockPath = path.join(caddyDir, ".factory-ingress.lock");
			const holder = spawn(
				"flock",
				[lockPath, "sh", "-c", "printf HELD; sleep 0.35"],
				{ stdio: ["ignore", "pipe", "ignore"] },
			);
			const holderExited = new Promise<void>((resolve) => {
				holder.once("exit", () => resolve());
			});
			await new Promise<void>((resolve) => {
				holder.stdout.on("data", (d: Buffer) => {
					if (d.toString().includes("HELD")) resolve();
				});
			});
			const startWait = Date.now();
			const contendedReload = await reloadCurrentIngress();
			const elapsedMs = Date.now() - startWait;
			assert.strictEqual(contendedReload.success, true);
			assert.ok(elapsedMs >= 200, `Expected flock wait >=200ms, got ${elapsedMs}ms`);
			await holderExited;

			// 10. Clean delete after pending cleared
			const del = await deleteRawConfFile({
				relPath: "conf/apps/preview-ui.caddy",
				confirmProtected: false,
			});
			assert.strictEqual(del.success, true);
			assert.strictEqual(fs.existsSync(routeFile), false);
		} finally {
			await new Promise<void>((done) => server.close(() => done()));
			fs.rmSync(tmpRoot, { recursive: true, force: true });
		}
	});
});

// Without the shared OS lock, in-process serialization cannot exclude CLI writers.
test("ingress writes refuse to proceed when flock is missing", async () => {
	const { withIngressLock } = await import("../services/ingress/_lock_and_fs");
	const root = fs.mkdtempSync(path.join(os.tmpdir(), "ingress-no-flock-"));
	const originalPath = process.env.PATH;
	let entered = false;
	try {
		process.env.PATH = root;
		await assert.rejects(() => withIngressLock(root, async () => { entered = true; }), /flock/i);
		assert.strictEqual(entered, false);
	} finally {
		if (originalPath === undefined) delete process.env.PATH;
		else process.env.PATH = originalPath;
		fs.rmSync(root, { recursive: true, force: true });
	}
});
