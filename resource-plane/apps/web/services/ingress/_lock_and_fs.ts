import { spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { execInContainer, inspectContainer } from "../docker";
import { isTransientCaddyFilename } from "./_parser";

const LOCK_TIMEOUT_MS = 30000;
const LOCK_RETRY_MS = 100;

const inProcessQueues = new Map<string, Promise<void>>();

async function withInProcessMutex<T>(key: string, fn: () => Promise<T>): Promise<T> {
	const previous = inProcessQueues.get(key) ?? Promise.resolve();
	let release!: () => void;
	const next = new Promise<void>((resolve) => {
		release = resolve;
	});
	const queued = previous.then(() => next);
	inProcessQueues.set(key, queued);
	await previous;
	try {
		return await fn();
	} finally {
		release();
		if (inProcessQueues.get(key) === queued) {
			inProcessQueues.delete(key);
		}
	}
}

async function acquireOsFlock(
	lockPath: string,
	timeoutMs = LOCK_TIMEOUT_MS,
): Promise<() => Promise<void>> {
	const deadline = Date.now() + timeoutMs;

	while (true) {
		const attempt = await new Promise<
			{ kind: "locked"; release: () => Promise<void> } | { kind: "busy" } | { kind: "no_flock" }
		>((resolve, reject) => {
			const child = spawn(
				"flock",
				["-n", lockPath, "sh", "-c", "printf 'LOCKED\\n'; read _"],
				{ stdio: ["pipe", "pipe", "pipe"] },
			);

			let settled = false;
			let stdout = "";
			let stderr = "";

			child.stdout.on("data", (chunk: Buffer) => {
				stdout += chunk.toString("utf8");
				if (!settled && stdout.includes("LOCKED\n")) {
					settled = true;
					resolve({
						kind: "locked",
						release: async () => {
							try {
								child.stdin.end();
							} catch {
								// ignore
							}
							await new Promise<void>((done) => {
								const timer = setTimeout(() => {
									try {
										child.kill("SIGKILL");
									} catch {
										// ignore
									}
									done();
								}, 1000);
								child.once("exit", () => {
									clearTimeout(timer);
									done();
								});
							});
						},
					});
				}
			});

			child.stderr.on("data", (chunk: Buffer) => {
				stderr += chunk.toString("utf8");
			});

			child.on("error", (err: NodeJS.ErrnoException) => {
				if (settled) return;
				settled = true;
				if (err.code === "ENOENT") {
					resolve({ kind: "no_flock" });
				} else {
					reject(err);
				}
			});

			child.on("exit", (code) => {
				if (settled) return;
				settled = true;
				if (code === 1 || stderr.toLowerCase().includes("resource temporarily unavailable")) {
					resolve({ kind: "busy" });
				} else {
					reject(
						new Error(
							`Failed acquiring Host Ingress lock at ${lockPath} (exit ${code}): ${stderr.trim()}`,
						),
					);
				}
			});
		});

		if (attempt.kind === "locked") {
			return attempt.release;
		}
		if (attempt.kind === "no_flock") {
			throw new Error("Host Ingress writes require flock; the shared CLI lock could not be acquired.");
		}
		if (Date.now() >= deadline) {
			throw new Error(
				"Timed out waiting for Host Ingress Proxy lock (.factory-ingress.lock). Another operation is currently updating Caddy.",
			);
		}
		await new Promise((r) => setTimeout(r, LOCK_RETRY_MS));
	}
}

export async function withIngressLock<T>(
	caddyDir: string,
	fn: () => Promise<T>,
	timeoutMs = LOCK_TIMEOUT_MS,
): Promise<T> {
	const resolvedDir = path.resolve(caddyDir);
	return withInProcessMutex(resolvedDir, async () => {
		const lockPath = path.join(resolvedDir, ".factory-ingress.lock");
		const release = await acquireOsFlock(lockPath, timeoutMs);
		try {
			return await fn();
		} finally {
			await release();
		}
	});
}

export function hasPendingRecovery(caddyDir: string): boolean {
	return fs.existsSync(
		path.join(caddyDir, ".factory-ingress-pending", "ready"),
	);
}

export function assertNoPendingRecovery(caddyDir: string): void {
	if (hasPendingRecovery(caddyDir)) {
		throw new Error(
			"An interrupted CLI Host Ingress Proxy change is awaiting recovery at .factory-ingress-pending. Run 'modal-sandbox infra caddy --check-only' or retry the CLI operation before editing from the dashboard.",
		);
	}
}

export function assertSafeConfTargetPath(caddyDir: string, relPath: string): string {
	const resolvedRoot = fs.realpathSync(caddyDir);
	const parts = relPath.split("/");
	let cursor = resolvedRoot;
	for (let i = 0; i < parts.length - 1; i += 1) {
		cursor = path.join(cursor, parts[i]);
		if (fs.existsSync(cursor)) {
			const stat = fs.lstatSync(cursor);
			if (stat.isSymbolicLink()) {
				throw new Error(`Refusing symlink directory inside Host Ingress Proxy path: ${relPath}`);
			}
			if (!stat.isDirectory()) {
				throw new Error(`Parent path is not a directory: ${parts.slice(0, i + 1).join("/")}`);
			}
		}
	}
	const targetPath = path.join(resolvedRoot, relPath);
	if (fs.existsSync(targetPath)) {
		const stat = fs.lstatSync(targetPath);
		if (stat.isSymbolicLink()) {
			throw new Error(`Managed ingress file is a symlink: ${relPath}`);
		}
		if (!stat.isFile()) {
			throw new Error(`Managed ingress path is not a regular file: ${relPath}`);
		}
	}
	return targetPath;
}

/**
 * Writes content in-place (O_WRONLY | O_CREAT | O_TRUNC) so bind-mounted
 * host file inodes (such as ./conf/Caddyfile:/etc/caddy/Caddyfile:ro) remain intact.
 */
export function writeFilePreservingInode(targetPath: string, content: string): void {
	fs.mkdirSync(path.dirname(targetPath), { recursive: true });
	const existed = fs.existsSync(targetPath);
	fs.writeFileSync(targetPath, content, { encoding: "utf8", flag: "w", mode: 0o644 });
	if (!existed) {
		try {
			fs.chmodSync(targetPath, 0o644);
		} catch {
			// ignore
		}
	}
}

function listConfRelativePaths(caddyDir: string): string[] {
	const confDir = path.join(caddyDir, "conf");
	if (!fs.existsSync(confDir)) return [];
	const results: string[] = [];

	const walk = (dirPath: string, prefix: string) => {
		const entries = fs.readdirSync(dirPath, { withFileTypes: true });
		for (const entry of entries) {
			if (isTransientCaddyFilename(entry.name)) continue;
			const rel = `${prefix}/${entry.name}`;
			const full = path.join(dirPath, entry.name);
			if (entry.isDirectory()) {
				walk(full, rel);
			} else if (entry.isFile()) {
				results.push(rel);
			}
		}
	};

	walk(confDir, "conf");
	return results;
}

export async function computeIngressFingerprint(
	caddyDir: string,
	containerName: string,
): Promise<string> {
	const paths = [
		...listConfRelativePaths(caddyDir),
		"Dockerfile",
		"docker-compose.yml",
		"docker-compose.override.yml",
		".env",
	];
	const uniqueSorted = Array.from(new Set(paths)).sort((a, b) =>
		a < b ? -1 : a > b ? 1 : 0,
	);

	const lines: string[] = [];
	for (const rel of uniqueSorted) {
		const full = path.join(caddyDir, rel);
		if (fs.existsSync(full) && fs.statSync(full).isFile()) {
			const digest = crypto
				.createHash("sha256")
				.update(fs.readFileSync(full))
				.digest("hex");
			lines.push(`${digest}  ${rel}\n`);
		} else {
			lines.push(`missing ${rel}\n`);
		}
	}

	const info = await inspectContainer(containerName);
	if (info?.Id) {
		lines.push(`${info.Id} ${info.State?.StartedAt ?? ""}\n`);
	}

	return crypto
		.createHash("sha256")
		.update(lines.join(""), "utf8")
		.digest("hex");
}

export async function updateActiveStamp(
	caddyDir: string,
	containerName: string,
): Promise<void> {
	const digest = await computeIngressFingerprint(caddyDir, containerName);
	const activePath = path.join(caddyDir, ".factory-ingress-active");
	const tmpPath = `${activePath}.tmp`;
	fs.writeFileSync(tmpPath, `${digest}\n`, { encoding: "utf8", mode: 0o600 });
	fs.renameSync(tmpPath, activePath);
}

export interface FileChangeSnapshot {
	targetPath: string;
	existed: boolean;
	previousContent: string | null;
	previousMode?: number;
}

export function captureSnapshot(targetPath: string): FileChangeSnapshot {
	if (!fs.existsSync(targetPath)) {
		return { targetPath, existed: false, previousContent: null };
	}
	const stat = fs.statSync(targetPath);
	return {
		targetPath,
		existed: true,
		previousContent: fs.readFileSync(targetPath, "utf8"),
		previousMode: stat.mode & 0o777,
	};
}

export function restoreSnapshot(snapshot: FileChangeSnapshot): void {
	if (snapshot.existed && snapshot.previousContent !== null) {
		writeFilePreservingInode(snapshot.targetPath, snapshot.previousContent);
		if (snapshot.previousMode !== undefined) {
			try {
				fs.chmodSync(snapshot.targetPath, snapshot.previousMode);
			} catch {
				// ignore
			}
		}
	} else {
		fs.rmSync(snapshot.targetPath, { force: true });
	}
}

export async function validateAndReloadCaddy(
	containerName: string,
): Promise<{
	validated: boolean;
	reloaded: boolean;
	errorStage?: "validate" | "reload";
	errorMessage?: string;
}> {
	let validated = false;
	try {
		const valRes = await execInContainer(
			containerName,
			["caddy", "validate", "--config", "/etc/caddy/Caddyfile"],
		);
		if (valRes.exitCode !== 0) {
			return {
				validated: false,
				reloaded: false,
				errorStage: "validate",
				errorMessage:
					valRes.stderr.trim() ||
					valRes.stdout.trim() ||
					`caddy validate exited with code ${valRes.exitCode}`,
			};
		}

		validated = true;
		const reloadRes = await execInContainer(
			containerName,
			["caddy", "reload", "--config", "/etc/caddy/Caddyfile"],
			"/etc/caddy",
		);
		if (reloadRes.exitCode !== 0) {
			return {
				validated: true,
				reloaded: false,
				errorStage: "reload",
				errorMessage:
					reloadRes.stderr.trim() ||
					reloadRes.stdout.trim() ||
					`caddy reload exited with code ${reloadRes.exitCode}`,
			};
		}

		return { validated: true, reloaded: true };
	} catch (err) {
		return {
			validated,
			reloaded: false,
			errorStage: validated ? "reload" : "validate",
			errorMessage: err instanceof Error ? err.message : "Docker communication failed.",
		};
	}
}
