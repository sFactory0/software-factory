import { randomUUID } from "node:crypto";
import { pathToFileURL } from "node:url";

import {
  TransportError,
  hash,
  httpSchemes,
  identity,
  isLoopback,
  jsonRequest,
  plainAllowed,
  request,
  responseBody,
  rpcSession,
  signer,
  ticketAndSocket,
  trustedUrl,
  wsSchemes,
} from "./wire.mjs";

const ACCESS_SCOPE = "terminal:read terminal:operate orchestration:read";
const SESSION_BOOTSTRAP = "urn:t3:params:oauth:token-type:environment-bootstrap";
const SESSION_ACCESS = "urn:ietf:params:oauth:token-type:access_token";
const DONE_PREFIX = "__SF_DONE_";

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const cleanText = (value) =>
  String(value ?? "")
    .replace(/\x1b\][^\x07]*(?:\x07|\x1b\\)/g, "")
    .replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, "")
    .replace(/\r/g, "")
    .replace(/[^\x09\x0a\x20-\x7e]/g, "");

const baseUrl = (value, transport = {}) => {
  const parsed = trustedUrl(value, ["https:", "http:"]);
  if (parsed.protocol === "http:" && !plainAllowed(value, transport)) {
    throw new TransportError("protocol", "The T3 host must use HTTPS, or a Tailscale address that Factory has verified.");
  }
  return parsed.origin;
};

export function pairingTarget(pairingUrl, options = {}) {
  let url;
  try {
    url = new URL(String(pairingUrl ?? "").trim());
  } catch {
    throw new TransportError("protocol", "Enter the Pairing URL shown by T3 Code on the device.");
  }
  const allowLoopback = Boolean(options.allowLoopback);
  const transport = { allowLoopback, tailnetOrigin: options.tailnetOrigin ?? null };
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) {
    throw new TransportError("protocol", "Enter the Pairing URL shown by T3 Code on the device.");
  }
  const hostedHost = url.searchParams.get("host")?.trim() ?? "";
  const target = baseUrl(hostedHost || url.origin, transport);
  if (allowLoopback && !isLoopback(new URL(target))) {
    throw new TransportError("protocol", "A loopback test target may not name another host.");
  }
  const hashParams = new URLSearchParams(url.hash.startsWith("#") ? url.hash.slice(1) : url.hash);
  const token = (hashParams.get("token") ?? url.searchParams.get("token") ?? "").trim();
  if (!token) throw new TransportError("protocol", "The Pairing URL has no token.");
  return { origin: target, token, allowLoopback };
}

async function descriptor(origin, allowLoopback = false) {
  const url = new URL("/.well-known/t3/environment", origin);
  let response;
  try {
    response = await fetch(url, { redirect: "manual", signal: AbortSignal.timeout(12000) });
  } catch {
    throw new TransportError("offline", "The device could not be reached. Check that T3 Code is running and the Pairing URL is public.");
  }
  const body = await responseBody(response);
  if (typeof body.environmentId !== "string" || !body.environmentId) {
    throw new TransportError("protocol", "The device did not report a T3 environment.");
  }
  const platform = body.platform && typeof body.platform === "object" ? body.platform : {};
  return {
    environmentId: body.environmentId,
    label: typeof body.label === "string" ? body.label : null,
    serverVersion: typeof body.serverVersion === "string" ? body.serverVersion : null,
    platform: {
      os: typeof platform.os === "string" ? platform.os : null,
      arch: typeof platform.arch === "string" ? platform.arch : null,
      machine: typeof platform.machine === "string" ? platform.machine : null,
    },
  };
}

async function requestAccess(origin, credential, credentialType, proofKey, allowLoopback) {
  const url = new URL("/oauth/token", origin).toString();
  const form = new URLSearchParams({
    grant_type: "urn:ietf:params:oauth:grant-type:token-exchange",
    subject_token: credential,
    subject_token_type: credentialType,
    requested_token_type: "urn:ietf:params:oauth:token-type:access_token",
    client_label: "Software Factory trusted device",
    client_device_type: "bot",
    client_os: "linux",
  });
  if (credentialType === SESSION_BOOTSTRAP) form.set("scope", ACCESS_SCOPE);
  const access = await jsonRequest(
    url,
    { method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" }, body: form },
    (nonce) => proofKey.proof("POST", url, null, nonce),
    proofKey.thumbprint,
  );
  if (access.token_type !== "DPoP" || typeof access.access_token !== "string" || typeof access.expires_in !== "number")
    throw new TransportError("unauthorized", "The device did not grant limited terminal access.");
  return {
    environmentId: null,
    httpBaseUrl: origin,
    wsBaseUrl: origin.replace(/^http:/, "ws:").replace(/^https:/, "wss:"),
    accessToken: access.access_token,
    expiresAt: Date.now() + Math.max(0, access.expires_in) * 1000,
  };
}

async function sessionFor(input, proofKey, origin, description, transport) {
  const saved = input.session;
  const allowLoopback = transport.allowLoopback;
  if (saved?.environmentId === description.environmentId && saved.httpBaseUrl && saved.wsBaseUrl) {
    trustedUrl(saved.httpBaseUrl, httpSchemes(saved.httpBaseUrl, transport));
    trustedUrl(saved.wsBaseUrl, wsSchemes(saved.wsBaseUrl, transport));
    if (saved.accessToken && saved.expiresAt > Date.now() + 30000) {
      return { session: saved, token: saved.accessToken };
    }
    if (saved.accessToken) {
      try {
        const renewed = await requestAccess(saved.httpBaseUrl, saved.accessToken, SESSION_ACCESS, proofKey, allowLoopback);
        return {
          session: { ...saved, accessToken: renewed.accessToken, expiresAt: renewed.expiresAt },
          token: renewed.accessToken,
        };
      } catch (error) {
        if (!(error instanceof TransportError) || error.code !== "unauthorized") throw error;
        throw new TransportError("unauthorized", "Factory's T3 access to this device expired. Add the device again with a new Pairing URL.");
      }
    }
  }
  const access = await requestAccess(origin, input.pairingToken, SESSION_BOOTSTRAP, proofKey, allowLoopback);
  return {
    session: { ...access, environmentId: description.environmentId },
    token: access.accessToken,
  };
}

async function withTerminal(input, operation) {
  const proofKey = signer(input.identity);
  if (!input.identity) throw new TransportError("unauthorized", "The device identity is missing. Add the device again.");
  const description = await descriptor(input.origin, input.allowLoopback);
  const transport = { allowLoopback: Boolean(input.allowLoopback), tailnetOrigin: input.tailnetOrigin ?? null };
  const { session, token } = await sessionFor(input, proofKey, input.origin, description, transport);
  const socketUrl = await ticketAndSocket(session, token, proofKey, transport.allowLoopback, transport.tailnetOrigin);
  const client = await rpcSession(socketUrl);
  const threadId = `software-factory-${randomUUID()}`;
  const terminalId = "software-factory-device";
  const nonce = randomUUID().replace(/-/g, "").slice(0, 12);
  const done = `${DONE_PREFIX}${nonce}__:`;
  let output = "";
  let stream = null;
  try {
    await client.call("terminal.open", { threadId, terminalId, cwd: "/", cols: 160, rows: 48 });
    stream = client.stream("terminal.attach", { threadId, terminalId, cols: 160, rows: 48 }, (values) => {
      for (const event of values) {
        if (!event || typeof event !== "object") continue;
        if (event.type === "snapshot" && event.snapshot && typeof event.snapshot.history === "string") output += event.snapshot.history;
        else if (event.type === "output" && typeof event.data === "string") output += event.data;
        else if (event.type === "error" && typeof event.message === "string") output += `\n${event.message}\n`;
      }
      if (output.length > 262144) output = output.slice(-262144);
      return output.includes(done);
    }, operation.timeout ?? 120000);
    await sleep(600);
    await client.call("terminal.write", {
      threadId,
      terminalId,
      // The command runs with no terminal input and its output captured to a file that is printed once it finishes. Streaming
      // the device agent's output straight to the terminal left the done marker unread (its status run never completed), while
      // the captured form finishes in seconds; a child that reads stdin (such as ssh) would also consume the marker line.
      data: `SF_OUT="$(mktemp)"; ( ${operation.command} ) </dev/null >"$SF_OUT" 2>&1; SF_RC=$?; cat "$SF_OUT"; rm -f "$SF_OUT"\nprintf '\\n%s%s:%s\\n' '${DONE_PREFIX}' '${nonce}__' "$SF_RC"\n`,
    });
    await stream;
    const index = output.lastIndexOf(done);
    const body = index >= 0 ? output.slice(0, index) : output;
    const statusText = index >= 0 ? (output.slice(index + done.length).match(/^\d+/) || [])[0] : null;
    return {
      description,
      session,
      output: cleanText(body),
      exitCode: statusText === null ? null : Number(statusText),
    };
  } catch (error) {
    if (error instanceof TransportError && error.code === "offline" && /timed out/.test(error.message)) {
      throw new TransportError("offline", "The device did not finish the command in time.");
    }
    throw error;
  } finally {
    try { await client.call("terminal.close", { threadId, terminalId, deleteHistory: true }, false); } catch {}
    client.close();
    await stream?.catch?.(() => {});
  }
}

function probeCommand() {
  return [
    "printf '%s%s\\n' '__SF_PROBE_' 'BEGIN__'",
    "printf 'os=%s\\n' \"$(uname -s 2>/dev/null || echo unknown)\"",
    "printf 'arch=%s\\n' \"$(uname -m 2>/dev/null || echo unknown)\"",
    "printf 'hostname=%s\\n' \"$(hostname 2>/dev/null || uname -n 2>/dev/null || echo unknown)\"",
    "printf 'user=%s\\n' \"$(id -un 2>/dev/null || echo unknown)\"",
    "printf 'home=%s\\n' \"$HOME\"",
    "for tool in curl openssl ssh-keygen ssh git docker openshell; do if command -v \"$tool\" >/dev/null 2>&1; then printf 'tool.%s=yes\\n' \"$tool\"; else printf 'tool.%s=no\\n' \"$tool\"; fi; done",
    "if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then printf 'tool.docker_running=yes\\n'; else printf 'tool.docker_running=no\\n'; fi",
    "if [ -r /sys/kernel/security/lsm ] && grep -qw landlock /sys/kernel/security/lsm 2>/dev/null; then printf 'tool.landlock=yes\\n'; else printf 'tool.landlock=no\\n'; fi",
    "if command -v tailscale >/dev/null 2>&1 && tailscale status --json 2>/dev/null | grep -q 'https://tailscale.com/cap/ssh'; then printf 'tool.tailscale_ssh=yes\\n'; else printf 'tool.tailscale_ssh=no\\n'; fi",
    "printf '%s%s\\n' '__SF_PROBE_' 'END__'",
  ].join("; ");
}

function parseProbe(output) {
  const start = output.indexOf("__SF_PROBE_BEGIN__");
  const end = output.indexOf("__SF_PROBE_END__", start + 1);
  if (start < 0 || end < 0) throw new TransportError("unsupported", "The device did not answer the T3 terminal probe. Check that its T3 Code build supports terminal access.");
  const values = {};
  for (const line of output.slice(start + "__SF_PROBE_BEGIN__".length, end).split("\n")) {
    const index = line.indexOf("=");
    if (index > 0) values[line.slice(0, index).trim()] = line.slice(index + 1).trim();
  }
  return {
    os: values.os ?? null,
    arch: values.arch ?? null,
    hostname: values.hostname ?? null,
    user: values.user ?? null,
    home: values.home ?? null,
    t3Version: values.t3 ?? null,
    tools: {
      curl: values["tool.curl"] === "yes",
      openssl: values["tool.openssl"] === "yes",
      sshKeygen: values["tool.ssh-keygen"] === "yes",
      ssh: values["tool.ssh"] === "yes",
      git: values["tool.git"] === "yes",
      docker: values["tool.docker"] === "yes",
      dockerRunning: values["tool.docker_running"] === "yes",
      openshell: values["tool.openshell"] === "yes",
      landlock: values["tool.landlock"] === "yes",
      tailscaleSsh: values["tool.tailscale_ssh"] === "yes",
    },
  };
}

async function probe(input) {
  const tailnetOrigin = input.tailnetOrigin ?? null;
  const target = pairingTarget(input.pairingUrl, { allowLoopback: Boolean(input.allowLoopback), tailnetOrigin });
  const proofIdentity = input.identity ?? identity();
  const result = await withTerminal(
    {
      origin: target.origin,
      pairingToken: target.token,
      identity: proofIdentity,
      allowLoopback: target.allowLoopback,
      tailnetOrigin,
    },
    { command: probeCommand(), timeout: 60000 },
  );
  return {
    identity: proofIdentity,
    session: result.session,
    environment: result.description,
    device: parseProbe(result.output),
  };
}

async function run(input) {
  if (!input.origin || !input.identity || !input.command) throw new TransportError("protocol", "A device session and command are required.");
  const allowLoopback = Boolean(input.allowLoopback);
  const tailnetOrigin = input.tailnetOrigin ?? null;
  const target = baseUrl(input.origin, { allowLoopback, tailnetOrigin });
  const result = await withTerminal(
    {
      origin: target,
      session: input.session ?? null,
      identity: input.identity,
      allowLoopback,
      tailnetOrigin,
    },
    { command: input.command, timeout: input.timeout ?? 120000 },
  );
  return { output: result.output, exit_code: result.exitCode, session: result.session, environment: result.description };
}

async function main(input) {
  if (input.operation === "new_identity") return identity();
  if (input.operation === "probe") return probe(input);
  if (input.operation === "run") return run(input);
  throw new TransportError("unsupported", "T3 device operation is unsupported.");
}

export { descriptor, identity, main, parseProbe, probe, probeCommand, run };

if (import.meta.url === pathToFileURL(process.argv[1] || "").href) {
  let output;
  try {
    const input = JSON.parse(await new Promise((resolve, reject) => {
      let data = ""; process.stdin.setEncoding("utf8");
      process.stdin.on("data", (chunk) => { data += chunk; });
      process.stdin.on("end", () => resolve(data));
      process.stdin.on("error", reject);
    }));
    output = { result: await main(input) };
  } catch (error) {
    output = {
      error: {
        code: error instanceof TransportError ? error.code : "protocol",
        message: error instanceof TransportError ? error.message : "T3 device transport failed safely.",
        ...(error?.approval_code ? { approval_code: error.approval_code } : {}),
      },
    };
  }
  process.stdout.write(JSON.stringify(output));
}
