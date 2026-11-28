import http from "node:http";

export const DOCKER_SOCKET_PATH =
	process.env.DOCKER_SOCKET_PATH || "/var/run/docker.sock";

export function getDockerSocketPath(): string {
	return process.env.DOCKER_SOCKET_PATH || DOCKER_SOCKET_PATH;
}

export interface DockerContainer {
	Id: string;
	Names: string[];
	Image: string;
	State: string;
	Status: string;
	Ports: Array<{
		IP?: string;
		PrivatePort: number;
		PublicPort?: number;
		Type: string;
	}>;
	NetworkSettings?: {
		Networks?: Record<
			string,
			{
				NetworkID?: string;
				IPAddress?: string;
			}
		>;
	};
}

export interface ContainerInspectInfo {
	Id: string;
	Name: string;
	Created?: string;
	State: {
		Status: string;
		Running: boolean;
		Paused: boolean;
		Restarting: boolean;
		Dead: boolean;
		ExitCode: number;
		Error: string;
		StartedAt?: string;
	};
	NetworkSettings: {
		Ports: Record<string, Array<{ HostIp: string; HostPort: string }> | null>;
		Networks?: Record<
			string,
			{
				NetworkID?: string;
				IPAddress?: string;
			}
		>;
	};
	HostConfig: {
		PortBindings?: Record<
			string,
			Array<{ HostIp: string; HostPort: string }> | null
		>;
		Binds?: string[];
	};
	Mounts?: Array<{
		Type?: string;
		Source?: string;
		Destination?: string;
		RW?: boolean;
	}>;
	Config?: {
		Image?: string;
		Cmd?: string[];
		Env?: string[];
		Labels?: Record<string, string>;
	};
}

export interface CreateContainerOptions {
	name: string;
	Image: string;
	Cmd?: string[];
	Env?: string[];
	ExposedPorts?: Record<string, Record<string, never>>;
	HostConfig?: {
		PortBindings?: Record<string, Array<{ HostIp: string; HostPort: string }>>;
		Binds?: string[];
		RestartPolicy?: {
			Name: string;
			MaximumRetryCount?: number;
		};
	};
}

export interface DockerExecResult {
	exitCode: number;
	stdout: string;
	stderr: string;
}

function dockerRawRequest(
	path: string,
	method = "GET",
	body?: unknown,
	timeoutMs = 30000,
): Promise<{ status: number; body: Buffer }> {
	return new Promise((resolve, reject) => {
		const payload = body
			? typeof body === "string"
				? body
				: JSON.stringify(body)
			: null;

		const req = http.request(
			{
				socketPath: getDockerSocketPath(),
				path,
				method,
				timeout: timeoutMs,
				headers: {
					host: "localhost",
					...(payload
						? {
								"Content-Type": "application/json",
								"Content-Length": Buffer.byteLength(payload),
							}
						: {}),
				},
			},
			(res) => {
				const chunks: Buffer[] = [];
				res.on("data", (c: Buffer) => chunks.push(c));
				res.on("end", () => {
					resolve({
						status: res.statusCode || 500,
						body: Buffer.concat(chunks),
					});
				});
			},
		);

		req.on("timeout", () => {
			req.destroy(new Error(`Docker request timed out (${method} ${path})`));
		});
		req.on("error", reject);
		if (payload) req.write(payload);
		req.end();
	});
}

export function dockerRequest<T = any>(
	path: string,
	method = "GET",
	body?: any,
): Promise<{ status: number; data: T }> {
	return dockerRawRequest(path, method, body).then(({ status, body: buf }) => {
		const raw = buf.toString("utf8");
		try {
			return {
				status,
				data: raw ? (JSON.parse(raw) as T) : (null as unknown as T),
			};
		} catch {
			return { status, data: raw as unknown as T };
		}
	});
}

/**
 * Decodes Docker Engine's 8-byte multiplexed stdout/stderr frame format,
 * falling back to plain UTF-8 text when frames are absent (e.g. TTY or test mocks).
 */
export function demuxDockerStream(buffer: Buffer): {
	stdout: string;
	stderr: string;
	combined: string;
} {
	if (buffer.length === 0) {
		return { stdout: "", stderr: "", combined: "" };
	}

	const stdoutChunks: Buffer[] = [];
	const stderrChunks: Buffer[] = [];
	const combinedChunks: Buffer[] = [];
	let offset = 0;
	let parsedAnyFrame = false;

	while (offset + 8 <= buffer.length) {
		const streamType = buffer[offset];
		const paddingZero =
			buffer[offset + 1] === 0 &&
			buffer[offset + 2] === 0 &&
			buffer[offset + 3] === 0;
		const frameSize = buffer.readUInt32BE(offset + 4);

		if (
			(streamType === 1 || streamType === 2 || streamType === 3) &&
			paddingZero &&
			offset + 8 + frameSize <= buffer.length
		) {
			parsedAnyFrame = true;
			const slice = buffer.subarray(offset + 8, offset + 8 + frameSize);
			combinedChunks.push(slice);
			if (streamType === 2) {
				stderrChunks.push(slice);
			} else {
				stdoutChunks.push(slice);
			}
			offset += 8 + frameSize;
		} else {
			break;
		}
	}

	if (!parsedAnyFrame || offset !== buffer.length) {
		const text = buffer.toString("utf8");
		return { stdout: text, stderr: "", combined: text };
	}

	return {
		stdout: Buffer.concat(stdoutChunks).toString("utf8"),
		stderr: Buffer.concat(stderrChunks).toString("utf8"),
		combined: Buffer.concat(combinedChunks).toString("utf8"),
	};
}

export async function execInContainer(
	nameOrId: string,
	cmd: string[],
	workingDir?: string,
	timeoutMs = 30000,
): Promise<DockerExecResult> {
	const createRes = await dockerRequest<{ Id?: string; message?: string }>(
		`/containers/${encodeURIComponent(nameOrId)}/exec`,
		"POST",
		{
			AttachStdout: true,
			AttachStderr: true,
			Tty: false,
			Cmd: cmd,
			...(workingDir ? { WorkingDir: workingDir } : {}),
		},
	);
	if (createRes.status !== 201 || !createRes.data?.Id) {
		throw new Error(
			`Failed to create exec in ${nameOrId}: HTTP ${createRes.status} - ${JSON.stringify(createRes.data)}`,
		);
	}

	const execId = createRes.data.Id;
	const startRes = await dockerRawRequest(
		`/exec/${encodeURIComponent(execId)}/start`,
		"POST",
		{ Detach: false, Tty: false },
		timeoutMs,
	);
	if (startRes.status >= 400) {
		throw new Error(
			`Failed to start exec ${execId} in ${nameOrId}: HTTP ${startRes.status} - ${startRes.body.toString("utf8")}`,
		);
	}

	const inspectRes = await dockerRequest<{ ExitCode?: number }>(
		`/exec/${encodeURIComponent(execId)}/json`,
		"GET",
	);
	const exitCode =
		typeof inspectRes.data?.ExitCode === "number" ? inspectRes.data.ExitCode : 1;
	const demuxed = demuxDockerStream(startRes.body);
	return {
		exitCode,
		stdout: demuxed.stdout,
		stderr: demuxed.stderr,
	};
}

export async function getContainerLogs(
	nameOrId: string,
	tail = 100,
): Promise<string[]> {
	const safeTail = Math.max(1, Math.min(500, Math.floor(tail)));
	const res = await dockerRawRequest(
		`/containers/${encodeURIComponent(nameOrId)}/logs?stdout=1&stderr=1&tail=${safeTail}&timestamps=1`,
		"GET",
	);
	if (res.status >= 400) {
		throw new Error(
			`Failed reading logs for ${nameOrId}: HTTP ${res.status} - ${res.body.toString("utf8")}`,
		);
	}
	const { combined } = demuxDockerStream(res.body);
	return combined
		.split(/\r?\n/)
		.map((line) => line.trimEnd())
		.filter((line) => line.length > 0);
}

export async function pingDocker(): Promise<boolean> {
	try {
		const res = await dockerRequest("/_ping", "GET");
		return res.status === 200;
	} catch {
		return false;
	}
}

export async function listContainers(all = true): Promise<DockerContainer[]> {
	const query = all ? "?all=1" : "";
	const res = await dockerRequest<DockerContainer[]>(
		`/containers/json${query}`,
		"GET",
	);
	if (res.status === 200 && Array.isArray(res.data)) {
		return res.data;
	}
	return [];
}

export async function inspectContainer(
	nameOrId: string,
): Promise<ContainerInspectInfo | null> {
	try {
		const res = await dockerRequest<ContainerInspectInfo>(
			`/containers/${encodeURIComponent(nameOrId)}/json`,
			"GET",
		);
		if (res.status === 200 && res.data) {
			return res.data;
		}
		return null;
	} catch {
		return null;
	}
}

export async function isContainerRunning(nameOrId: string): Promise<boolean> {
	const info = await inspectContainer(nameOrId);
	return Boolean(info?.State?.Running);
}

export async function pullImage(image: string, tag = "latest"): Promise<void> {
	return new Promise((resolve, reject) => {
		const path = `/images/create?fromImage=${encodeURIComponent(image)}&tag=${encodeURIComponent(tag)}`;
		const req = http.request(
			{
				socketPath: getDockerSocketPath(),
				path,
				method: "POST",
				headers: {
					host: "localhost",
				},
			},
			(res) => {
				if (res.statusCode && res.statusCode >= 400) {
					const chunks: Buffer[] = [];
					res.on("data", (c) => chunks.push(c));
					res.on("end", () => {
						const raw = Buffer.concat(chunks).toString("utf8");
						reject(
							new Error(
								`Failed to pull image ${image}:${tag} - HTTP ${res.statusCode}: ${raw}`,
							),
						);
					});
					return;
				}
				res.on("data", () => {
					// Stream chunks can be consumed or logged if needed
				});
				res.on("end", () => resolve());
			},
		);

		req.on("error", reject);
		req.end();
	});
}

export async function createContainer(
	options: CreateContainerOptions,
): Promise<{ id: string; warnings: string[] }> {
	const { name, ...payload } = options;
	const path = `/containers/create?name=${encodeURIComponent(name)}`;
	const res = await dockerRequest<{ Id: string; Warnings: string[] }>(
		path,
		"POST",
		payload,
	);
	if (res.status === 201 && res.data?.Id) {
		return {
			id: res.data.Id,
			warnings: res.data.Warnings || [],
		};
	}
	throw new Error(
		`Failed to create container ${name}: HTTP ${res.status} - ${JSON.stringify(res.data)}`,
	);
}

export async function startContainer(nameOrId: string): Promise<void> {
	const path = `/containers/${encodeURIComponent(nameOrId)}/start`;
	const res = await dockerRequest(path, "POST");
	if (res.status === 204 || res.status === 304) {
		return;
	}
	throw new Error(
		`Failed to start container ${nameOrId}: HTTP ${res.status} - ${JSON.stringify(res.data)}`,
	);
}

export async function stopContainer(
	nameOrId: string,
	timeoutSec = 2,
): Promise<void> {
	const path = `/containers/${encodeURIComponent(nameOrId)}/stop?t=${timeoutSec}`;
	const res = await dockerRequest(path, "POST");
	if (res.status === 204 || res.status === 304) {
		return;
	}
	throw new Error(
		`Failed to stop container ${nameOrId}: HTTP ${res.status} - ${JSON.stringify(res.data)}`,
	);
}

export async function removeContainer(
	nameOrId: string,
	force = true,
): Promise<void> {
	const path = `/containers/${encodeURIComponent(nameOrId)}?force=${force}`;
	const res = await dockerRequest(path, "DELETE");
	if (res.status === 204 || res.status === 404) {
		return;
	}
	throw new Error(
		`Failed to remove container ${nameOrId}: HTTP ${res.status} - ${JSON.stringify(res.data)}`,
	);
}

export async function killContainer(
	nameOrId: string,
	signal = "SIGHUP",
): Promise<void> {
	const path = `/containers/${encodeURIComponent(nameOrId)}/kill?signal=${signal}`;
	const res = await dockerRequest(path, "POST");
	if (res.status === 204) {
		return;
	}
	throw new Error(
		`Failed to signal container ${nameOrId} with ${signal}: HTTP ${res.status} - ${JSON.stringify(res.data)}`,
	);
}
