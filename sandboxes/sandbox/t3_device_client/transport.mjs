import { pathToFileURL } from "node:url";

import {
  TransportError,
  classifyRpcFailure,
  hash,
  identity,
  isLoopback,
  json,
  jsonRequest,
  request,
  responseBody,
  rpcSession,
  safeError,
  sameScopeSet,
  signer,
  ticketAndSocket,
  trustedRelay,
  trustedUrl,
} from "./wire.mjs";

const SCOPE = "providers:manage orchestration:read";
const RPC = {
  inspect: "server.getConfig",
  start: "provider.auth.start",
  poll: "provider.auth.subscribe",
  complete: "provider.auth.complete",
  cancel: "provider.auth.cancel",
  logout: "provider.auth.logout",
};

async function readEnvironments(token, relayBaseUrl) {
  if (!token) throw new TransportError("unauthorized", "Connect account authorization is required.");
  const relay = trustedRelay(relayBaseUrl);
  const allowLoopback = Boolean(relayBaseUrl);
  const response = await request(`${relay}/v1/environments`, { headers: { authorization: `Bearer ${token}` } });
  const body = await responseBody(response);
  if (!Array.isArray(body.environments)) throw new TransportError("protocol", "T3 relay returned malformed host data.");
  return body.environments.map((item) => {
    if (typeof item.environmentId !== "string" || typeof item.label !== "string" || !item.endpoint || !["manual", "cloudflare_tunnel", "t3_relay"].includes(item.endpoint.providerKind))
      throw new TransportError("protocol", "T3 relay returned malformed host data.");
    const http = trustedUrl(item.endpoint.httpBaseUrl, allowLoopback ? ["http:", "https:"] : ["https:"]);
    const ws = trustedUrl(item.endpoint.wsBaseUrl, allowLoopback ? ["ws:", "wss:"] : ["wss:"]);
    if (allowLoopback && (!isLoopback(http) || !isLoopback(ws))) throw new TransportError("protocol", "Test host endpoint must be loopback.");
    if (http.hostname !== ws.hostname) throw new TransportError("protocol", "T3 relay returned inconsistent host endpoints.");
    return { environmentId: item.environmentId, label: item.label, httpBaseUrl: http.origin, wsBaseUrl: ws.toString() };
  });
}

async function discover(token, testHooks) {
  return (await readEnvironments(token, testHooks?.relayBaseUrl)).map(({ environmentId, label }) => ({ environment_id: environmentId, name: label }));
}

async function relayBootstrap(accountToken, environmentId, proofKey, relayBaseUrl) {
  const relay = trustedRelay(relayBaseUrl);
  const allowLoopback = Boolean(relayBaseUrl);
  const enrolled = (await readEnvironments(accountToken, relayBaseUrl)).find((host) => host.environmentId === environmentId);
  if (!enrolled) throw new TransportError("unauthorized", "The selected T3 host is no longer linked to this Connect account.");
  const tokenUrl = `${relay}/v1/client/dpop-token`;
  const form = new URLSearchParams({
    grant_type: "urn:ietf:params:oauth:grant-type:token-exchange",
    subject_token: accountToken, subject_token_type: "urn:ietf:params:oauth:token-type:jwt",
    requested_token_type: "urn:ietf:params:oauth:token-type:access_token",
    resource: relay, scope: "environment:connect", client_id: "t3-web",
  });
  const relayToken = await jsonRequest(
    tokenUrl,
    { method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" }, body: form },
    (nonce) => proofKey.proof("POST", tokenUrl, null, nonce),
    proofKey.thumbprint,
  );
  if (relayToken.token_type !== "DPoP" || !sameScopeSet(relayToken.scope, "environment:connect") || typeof relayToken.access_token !== "string")
    throw new TransportError("unauthorized", "T3 relay granted unexpected access.");
  const connectUrl = `${relay}/v1/environments/${encodeURIComponent(environmentId)}/connect`;
  const connect = await jsonRequest(
    connectUrl,
    {
      method: "POST",
      headers: { authorization: `DPoP ${relayToken.access_token}`, "content-type": "application/json" },
      body: JSON.stringify({ clientProofKeyThumbprint: proofKey.thumbprint }),
    },
    (nonce) => proofKey.proof("POST", connectUrl, relayToken.access_token, nonce),
    proofKey.thumbprint,
  );
  if (connect.environmentId !== environmentId || typeof connect.credential !== "string" || !connect.endpoint)
    throw new TransportError("protocol", "T3 relay returned a mismatched host identity.");
  const http = trustedUrl(connect.endpoint.httpBaseUrl, allowLoopback ? ["http:", "https:"] : ["https:"]);
  const ws = trustedUrl(connect.endpoint.wsBaseUrl, allowLoopback ? ["ws:", "wss:"] : ["wss:"]);
  if (allowLoopback && (!isLoopback(http) || !isLoopback(ws))) throw new TransportError("protocol", "Test host endpoint must be loopback.");
  if (http.hostname !== ws.hostname) throw new TransportError("protocol", "T3 host endpoints are inconsistent.");
  const discoveredHttp = trustedUrl(enrolled.httpBaseUrl, allowLoopback ? ["http:", "https:"] : ["https:"]);
  const discoveredWs = trustedUrl(enrolled.wsBaseUrl, allowLoopback ? ["ws:", "wss:"] : ["wss:"]);
  if (http.origin !== discoveredHttp.origin || ws.origin !== discoveredWs.origin)
    throw new TransportError("protocol", "T3 relay bootstrap endpoint does not match account discovery.");
  return { httpBaseUrl: http.origin, wsBaseUrl: ws.toString(), credential: connect.credential };
}

async function descriptor(httpBaseUrl, environmentId, allowLoopback = false) {
  const parsed = trustedUrl(httpBaseUrl, allowLoopback ? ["http:", "https:"] : ["https:"]);
  if (allowLoopback && !isLoopback(parsed)) throw new TransportError("protocol", "Local test endpoint is not loopback.");
  const url = new URL("/.well-known/t3/environment", parsed.origin);
  const body = await jsonRequest(url, {});
  if (body.environmentId !== environmentId) throw new TransportError("protocol", "T3 host identity does not match the selected environment.");
  return body;
}

async function exchange(httpBaseUrl, credential, credentialType, proofKey, scopes = SCOPE, allowLoopback = false) {
  const parsed = trustedUrl(httpBaseUrl, allowLoopback ? ["http:", "https:"] : ["https:"]);
  if (allowLoopback && !isLoopback(parsed)) throw new TransportError("protocol", "Local test endpoint is not loopback.");
  const url = new URL("/oauth/token", parsed.origin).toString();
  const form = new URLSearchParams({
    grant_type: "urn:ietf:params:oauth:grant-type:token-exchange",
    subject_token: credential, subject_token_type: credentialType,
    requested_token_type: "urn:ietf:params:oauth:token-type:access_token",
    scope: scopes, client_label: "Software Factory", client_device_type: "bot", client_os: "linux",
  });
  const access = await jsonRequest(
    url,
    { method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" }, body: form },
    (nonce) => proofKey.proof("POST", url, null, nonce),
    proofKey.thumbprint,
  );
  if (access.token_type !== "DPoP" || !sameScopeSet(access.scope, scopes) || typeof access.access_token !== "string" || typeof access.expires_in !== "number" || !Number.isFinite(access.expires_in))
    throw new TransportError("unauthorized", "T3 host did not grant the requested limited access.");
  return access;
}

async function sessionFor(input, proofKey, testHooks) {
  const saved = input.session;
  const local = testHooks?.localEndpoint;
  if (local) {
    const http = trustedUrl(local.httpBaseUrl, ["http:", "https:"]);
    const ws = trustedUrl(local.wsBaseUrl, ["ws:", "wss:"]);
    if (!isLoopback(http) || !isLoopback(ws) || http.hostname !== ws.hostname)
      throw new TransportError("protocol", "Local test endpoint must be loopback.");
    if (saved && saved.environmentId === input.environmentId && saved.accessToken && saved.expiresAt > Date.now() + 30000) {
      await descriptor(saved.httpBaseUrl, input.environmentId, true);
      return { session: saved, token: saved.accessToken };
    }
    await descriptor(http.origin, input.environmentId, true);
    const access = await exchange(http.origin, input.accessToken, "urn:t3:params:oauth:token-type:environment-bootstrap", proofKey, SCOPE, true);
    return {
      session: { environmentId: input.environmentId, httpBaseUrl: http.origin, wsBaseUrl: ws.toString(), accessToken: access.access_token, expiresAt: Date.now() + access.expires_in * 1000 },
      token: access.access_token,
    };
  }
  const allowLoopback = Boolean(testHooks?.relayBaseUrl);
  if (saved && saved.environmentId === input.environmentId && saved.accessToken && saved.expiresAt > Date.now() + 30000) {
    await descriptor(saved.httpBaseUrl, input.environmentId, allowLoopback);
    return { session: saved, token: saved.accessToken };
  }
  const bootstrap = await relayBootstrap(input.accessToken, input.environmentId, proofKey, testHooks?.relayBaseUrl);
  await descriptor(bootstrap.httpBaseUrl, input.environmentId, allowLoopback);
  const access = await exchange(bootstrap.httpBaseUrl, bootstrap.credential, "urn:t3:params:oauth:token-type:environment-bootstrap", proofKey, SCOPE, allowLoopback);
  return {
    session: { environmentId: input.environmentId, httpBaseUrl: bootstrap.httpBaseUrl, wsBaseUrl: bootstrap.wsBaseUrl, accessToken: access.access_token, expiresAt: Date.now() + access.expires_in * 1000 },
    token: access.access_token,
  };
}

function instanceList(config) {
  const configured = config?.settings?.providerInstances || {};
  const providers = Array.isArray(config?.providers) ? config.providers : [];
  return providers.filter((provider) => provider?.driver === "codex").map((provider) => {
    const setting = configured[provider.instanceId];
    const setupMode = setting?.config?.setupMode ?? "existing";
    const managed = provider?.setup?.canAuthenticate === true && setupMode === "managed";
    return {
      instanceId: provider.instanceId,
      name: provider.displayName || setting?.displayName || provider.instanceId,
      managed,
      signedIn: provider?.auth?.status === "authenticated",
      account: provider?.auth?.email || null,
    };
  });
}

function safeAuth(value, expected = {}) {
  if (!value || typeof value !== "object" || typeof value.instanceId !== "string" || !["idle", "starting", "waiting", "verifying", "succeeded", "failed", "cancelled"].includes(value.phase))
    throw new TransportError("protocol", "T3 returned malformed provider state.");
  if (expected.instanceId && value.instanceId !== expected.instanceId)
    throw new TransportError("protocol", "T3 returned provider state for a different sign-in attempt.");
  const flowId = typeof value.flowId === "string" && value.flowId.length > 0 && value.flowId.length <= 128 ? value.flowId : null;
  const isIdleSnapshot = value.phase === "idle" && flowId === null;
  if (expected.flowId && !isIdleSnapshot && flowId !== expected.flowId)
    throw new TransportError("protocol", "T3 returned provider state for a different sign-in attempt.");
  let authorizationUrl = null;
  if (value.phase === "waiting" && typeof value.authorizationUrl === "string") {
    const url = trustedUrl(value.authorizationUrl, ["https:"], undefined, true);
    if (!(url.hostname === "openai.com" || url.hostname.endsWith(".openai.com") || url.hostname === "chatgpt.com" || url.hostname.endsWith(".chatgpt.com")))
      throw new TransportError("protocol", "T3 returned an untrusted ChatGPT sign-in URL.");
    for (const key of [...url.searchParams.keys()]) {
      if (/token|secret|password|credential|api.?key/i.test(key)) url.searchParams.delete(key);
    }
    authorizationUrl = url.toString();
  }
  const expiresAt = typeof value.expiresAt === "string" && value.expiresAt.length <= 64 ? value.expiresAt : null;
  const phaseMessage = {
    waiting: "Sign-in is waiting for the operator.", starting: "Sign-in is starting.",
    verifying: "T3 is verifying sign-in.", succeeded: "Sign-in completed.",
    failed: "Sign-in failed.", cancelled: "Sign-in was cancelled.", idle: null,
  }[value.phase];
  return { instanceId: value.instanceId, phase: value.phase, flowId, authorizationUrl, expiresAt, message: phaseMessage };
}

function validateOperateInput(input, allowLoopback) {
  if (!input.environmentId || !input.accessToken) throw new TransportError("unauthorized", "T3 Connect authorization is required.");
  const target = input.session;
  if (target?.environmentId && target.environmentId !== input.environmentId)
    throw new TransportError("protocol", "Saved session belongs to a different T3 host.");
  const httpProtocols = allowLoopback ? ["http:", "https:"] : ["https:"];
  const wsProtocols = allowLoopback ? ["ws:", "wss:"] : ["wss:"];
  if (target?.httpBaseUrl) {
    const u = trustedUrl(target.httpBaseUrl, httpProtocols);
    if (allowLoopback && !isLoopback(u)) throw new TransportError("protocol", "Local test endpoint must be loopback.");
  }
  if (target?.wsBaseUrl) {
    const u = trustedUrl(target.wsBaseUrl, wsProtocols);
    if (allowLoopback && !isLoopback(u)) throw new TransportError("protocol", "Local test endpoint must be loopback.");
  }
  if (target?.httpBaseUrl && target?.wsBaseUrl && new URL(target.httpBaseUrl).hostname !== new URL(target.wsBaseUrl).hostname)
    throw new TransportError("protocol", "Saved T3 endpoint identity is inconsistent.");
  const payload = input.payload || {};
  if (!Object.hasOwn(RPC, input.action)) throw new TransportError("unsupported", "T3 device operation is unsupported.");
  if (input.action !== "inspect" && (typeof payload.instanceId !== "string" || !/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(payload.instanceId)))
    throw new TransportError("protocol", "A valid provider instance is required.");
  if (["complete", "cancel"].includes(input.action) && (typeof payload.flowId !== "string" || payload.flowId.length < 1 || payload.flowId.length > 128))
    throw new TransportError("protocol", "A valid provider flow is required.");
  if (input.action === "complete" && (typeof payload.callbackUrl !== "string" || payload.callbackUrl.length < 1 || payload.callbackUrl.length > 16384))
    throw new TransportError("protocol", "A valid provider callback is required.");
  if (input.action === "start" && payload.methodId !== undefined && (typeof payload.methodId !== "string" || payload.methodId.length < 1 || payload.methodId.length > 128))
    throw new TransportError("protocol", "A valid sign-in method is required.");
  return payload;
}

async function operateOnce(input, testHooks) {
  const proofKey = signer(input.identity);
  const allowLoopback = Boolean(testHooks?.localEndpoint || testHooks?.relayBaseUrl);
  const payload = validateOperateInput(input, allowLoopback);
  const { session, token } = await sessionFor(input, proofKey, testHooks);
  const socketUrl = await ticketAndSocket(session, token, proofKey, allowLoopback);
  const client = await rpcSession(socketUrl);
  try {
    if (input.action !== "inspect") {
      const currentConfig = await client.call(RPC.inspect, {});
      if (!instanceList(currentConfig).some((item) => item.instanceId === payload.instanceId && item.managed))
        throw new TransportError("unsupported", "This instance does not report managed ChatGPT sign-in support; its configuration is left unchanged.");
    }
    let requestPayload = {};
    if (input.action === "start") requestPayload = { instanceId: payload.instanceId, ...(payload.methodId ? { methodId: payload.methodId } : {}), callbackMode: "client" };
    else if (input.action === "poll" || input.action === "logout") requestPayload = { instanceId: payload.instanceId };
    else if (["complete", "cancel"].includes(input.action)) requestPayload = { instanceId: payload.instanceId, flowId: payload.flowId, ...(input.action === "complete" ? { callbackUrl: payload.callbackUrl } : {}) };
    const value = input.action === "inspect" ? await client.call(RPC.inspect, {}) : await client.call(RPC[input.action], requestPayload, input.action === "poll");
    if (input.action === "inspect") {
      const instances = instanceList(value);
      const result = { instances, session };
      if (payload.instanceId && instances.some((item) => item.instanceId === payload.instanceId))
        result.auth = safeAuth(await client.call(RPC.poll, { instanceId: payload.instanceId }, true), { instanceId: payload.instanceId, ...(payload.flowId ? { flowId: payload.flowId } : {}) });
      return result;
    }
    return {
      auth: safeAuth(value, { instanceId: payload.instanceId, ...(["poll", "complete", "cancel"].includes(input.action) && payload.flowId ? { flowId: payload.flowId } : {}) }),
      session,
    };
  } finally { client.close(); }
}

async function operate(input, testHooks) {
  try { return await operateOnce(input, testHooks); }
  catch (error) {
    if (!testHooks?.localEndpoint && ["inspect", "poll"].includes(input.action) && input.session && error instanceof TransportError && error.code === "unauthorized")
      return operateOnce({ ...input, session: null }, testHooks);
    throw error;
  }
}

async function main(input) {
  if (input.operation === "new_identity") return identity();
  if (input.operation === "discover") return { hosts: await discover(input.accessToken) };
  if (input.operation === "operate") return await operate(input);
  throw new TransportError("unsupported", "T3 device operation is unsupported.");
}

export { discover, exchange, identity, instanceList, main, operate, request, responseBody, rpcSession, safeAuth, safeError, signer, ticketAndSocket };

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
