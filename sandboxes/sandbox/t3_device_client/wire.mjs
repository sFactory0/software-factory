import { createHash, createPrivateKey, generateKeyPairSync, randomUUID, sign } from "node:crypto";

export const RELAY = "https://relay.t3.codes";
export const REDIRECTS = "manual";
export const SAFE_CODES = new Set(["approval_required", "offline", "unauthorized", "unsupported", "protocol"]);
export const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost"]);

export class TransportError extends Error {
  constructor(code, message, approval_code) {
    super(message);
    this.code = SAFE_CODES.has(code) ? code : "protocol";
    if (approval_code) this.approval_code = approval_code;
  }
}

export const b64 = (value) => Buffer.from(value).toString("base64url");
export const json = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
export const hash = (value) => createHash("sha256").update(value).digest("base64url");
export const isLoopback = (url) => LOOPBACK_HOSTS.has(url.hostname.toLowerCase());

// Tailscale assigns IPv4 addresses from 100.64.0.0/10, a range other networks use too, so this alone never proves a Tailscale path.
const IPV4 = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/;
export const isTailnetIPv4 = (hostname) => {
  const match = IPV4.exec(hostname);
  if (!match) return false;
  const octets = match.slice(1).map(Number);
  return octets.every((octet) => octet <= 255) && octets[0] === 100 && octets[1] >= 64 && octets[1] <= 127;
};

// Plain HTTP and WebSocket are trusted only for a loopback test target or the exact Tailscale origin the Factory Host verified (ADR 0186, amendment).
export const plainAllowed = (value, { allowLoopback = false, tailnetOrigin = null } = {}) => {
  if (allowLoopback) return true;
  let url;
  try { url = new URL(String(value).replace(/^ws:/, "http:")); } catch { return false; }
  return Boolean(tailnetOrigin) && url.origin === tailnetOrigin && isTailnetIPv4(url.hostname);
};
export const httpSchemes = (value, transport) => (plainAllowed(value, transport) ? ["https:", "http:"] : ["https:"]);
export const wsSchemes = (value, transport) => (plainAllowed(value, transport) ? ["wss:", "ws:"] : ["wss:"]);
export const sameScopeSet = (granted, expected) => {
  if (typeof granted !== "string" || !granted) return false;
  const left = new Set(granted.split(/\s+/).filter(Boolean));
  const right = new Set(expected.split(/\s+/).filter(Boolean));
  return left.size === right.size && [...right].every((scope) => left.has(scope));
};

export function identity() {
  const { publicKey, privateKey } = generateKeyPairSync("ec", { namedCurve: "prime256v1" });
  const pub = publicKey.export({ format: "jwk" });
  const priv = privateKey.export({ format: "jwk" });
  return { privateJwk: { kty: "EC", crv: "P-256", x: pub.x, y: pub.y, d: priv.d } };
}

export function signer(identityValue) {
  const key = identityValue?.privateJwk;
  if (!key || key.kty !== "EC" || key.crv !== "P-256" || !key.d || !key.x || !key.y)
    throw new TransportError("protocol", "Device proof identity is invalid.");
  const pub = { kty: "EC", crv: "P-256", x: key.x, y: key.y };
  const thumbprint = hash(JSON.stringify({ crv: "P-256", kty: "EC", x: key.x, y: key.y }));
  const privateKey = createPrivateKey({ key, format: "jwk" });
  return {
    thumbprint,
    proof(method, url, token, nonce) {
      const target = new URL(url);
      target.search = ""; target.hash = "";
      const header = json({ typ: "dpop+jwt", alg: "ES256", jwk: pub });
      const body = { jti: randomUUID(), htm: method.toUpperCase(), htu: target.toString(), iat: Math.floor(Date.now() / 1000) };
      if (token) body.ath = hash(token);
      if (nonce) body.nonce = nonce;
      const unsigned = `${header}.${json(body)}`;
      const signature = sign("sha256", Buffer.from(unsigned), { key: privateKey, dsaEncoding: "ieee-p1363" });
      return `${unsigned}.${b64(signature)}`;
    },
  };
}

const ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ";
const B64URL = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
export const verificationCode = (thumb) =>
  [...thumb.slice(0, 8)].map((c) => ALPHABET[Math.max(0, B64URL.indexOf(c)) % ALPHABET.length]).join("").replace(/^(.{4})/, "$1-");

export function safeError(status, body, thumbprint) {
  const values = [];
  const visit = (value, depth = 0) => {
    if (!value || typeof value !== "object" || depth > 5) return;
    for (const [key, child] of Object.entries(value)) {
      if (typeof child === "string" && ["code", "reason", "error", "_tag"].includes(key)) values.push(child.toLowerCase());
      else if (child && typeof child === "object") visit(child, depth + 1);
    }
  };
  visit(body);
  const code = values.join(" ");
  if (code.includes("approval_pending") || code.includes("approval_required") || code.includes("connect_approval")) {
    const supplied = body?.approval_code ?? body?.approvalCode ?? body?.details?.approvalCode;
    const approvalCode = typeof supplied === "string" && /^[A-Z0-9]{4}-[A-Z0-9]{4}$/.test(supplied)
      ? supplied : (thumbprint ? verificationCode(thumbprint) : undefined);
    return new TransportError("approval_required", "Approve this device in the T3 host's Sharing & access settings.", approvalCode);
  }
  if ([401, 403].includes(status)) return new TransportError("unauthorized", "T3 authorization expired or was rejected.");
  if ([404, 410].includes(status)) return new TransportError("unsupported", "The T3 host does not support this managed device operation.");
  if ([502, 503, 504].includes(status)) return new TransportError("offline", "The T3 host is offline or unreachable.");
  return new TransportError("protocol", "T3 returned an unexpected response.");
}

export function trustedUrl(value, protocols, origin, allowQuery = false) {
  let url;
  try { url = new URL(value); } catch { throw new TransportError("protocol", "T3 returned an invalid endpoint."); }
  if (!protocols.includes(url.protocol) || url.username || url.password || (!allowQuery && url.search) || url.hash || (origin && url.origin !== origin))
    throw new TransportError("protocol", "T3 returned an untrusted endpoint.");
  return url;
}

export function trustedRelay(relayBaseUrl) {
  if (!relayBaseUrl) return RELAY;
  const parsed = trustedUrl(relayBaseUrl, ["http:", "https:"]);
  if (!isLoopback(parsed)) throw new TransportError("protocol", "Test relay endpoint must be loopback.");
  return parsed.origin;
}

export async function responseBody(response, thumb) {
  if (response.status >= 300 && response.status < 400) throw new TransportError("protocol", "T3 endpoint redirects are not accepted.");
  let data = {};
  try { data = await response.json(); } catch { if (response.ok) throw new TransportError("protocol", "T3 returned malformed data."); }
  if (!response.ok) throw safeError(response.status, data, thumb);
  return data;
}

export async function request(url, init, makeProof, nonceRetry = true) {
  let proofNonce;
  for (let attempt = 0; attempt < (nonceRetry ? 2 : 1); attempt++) {
    const headers = new Headers(init.headers || {});
    if (makeProof) headers.set("dpop", makeProof(proofNonce));
    let response;
    try { response = await fetch(url, { ...init, headers, redirect: REDIRECTS, signal: AbortSignal.timeout(12000) }); }
    catch { throw new TransportError("offline", "T3 endpoint could not be reached."); }
    const nonce = response.headers.get("dpop-nonce");
    if (attempt === 0 && response.status === 401 && nonce && makeProof && nonceRetry) { proofNonce = nonce; continue; }
    return response;
  }
  throw new TransportError("unauthorized", "T3 authorization was rejected.");
}

export async function jsonRequest(url, init, makeProof, thumbprint) {
  const response = await request(url, init, makeProof);
  return responseBody(response, thumbprint);
}

export function classifyRpcFailure(exit) {
  const tags = [];
  const visit = (value, depth = 0) => {
    if (!value || typeof value !== "object" || depth > 5) return;
    for (const [key, child] of Object.entries(value)) {
      if (["_tag", "code", "reason"].includes(key) && typeof child === "string") tags.push(child);
      else if (child && typeof child === "object") visit(child, depth + 1);
    }
  };
  visit(exit);
  const text = tags.join(" ").toLowerCase();
  const code = /authorization|unauthorized|forbidden|scope/.test(text) ? "unauthorized"
    : /unknown.?method|method.?not.?found/.test(text) ? "unsupported" : "protocol";
  return new TransportError(code, code === "unauthorized" ? "T3 authorization does not allow this provider operation."
    : code === "unsupported" ? "The T3 host does not support this provider operation." : "T3 provider operation was rejected.");
}

export async function rpcSession(socketUrl) {
  const ws = new WebSocket(socketUrl);
  const pending = new Map();
  let nextId = 1;
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new TransportError("offline", "T3 provider connection timed out.")), 12000);
    ws.addEventListener("open", () => { clearTimeout(timer); resolve(); }, { once: true });
    ws.addEventListener("error", () => { clearTimeout(timer); reject(new TransportError("offline", "T3 provider connection failed.")); }, { once: true });
  });
  const failAll = (error) => {
    for (const item of pending.values()) item.reject(error);
    pending.clear();
  };
  ws.addEventListener("message", (event) => {
    let frames;
    try { const parsed = JSON.parse(String(event.data)); frames = Array.isArray(parsed) ? parsed : [parsed]; }
    catch { failAll(new TransportError("protocol", "T3 returned malformed RPC data.")); return; }
    for (const frame of frames) {
      if (!frame || typeof frame !== "object") { failAll(new TransportError("protocol", "T3 returned malformed RPC data.")); return; }
      if (frame._tag === "Defect") { failAll(new TransportError("protocol", "T3 provider operation failed.")); return; }
      const reqId = frame.requestId !== undefined && frame.requestId !== null ? String(frame.requestId) : "";
      const item = reqId ? pending.get(reqId) : undefined;
      if (!item) continue;
      if (frame._tag === "Exit") {
        pending.delete(reqId);
        if (frame.exit?._tag === "Success") {
          if (item.streaming && item.collect) item.resolve(item.collect());
          else if (item.streaming) item.reject(new TransportError("protocol", "T3 returned an incomplete provider stream."));
          else item.resolve(frame.exit.value);
        } else {
          item.reject(classifyRpcFailure(frame.exit));
        }
      } else if (frame._tag === "Chunk" && Array.isArray(frame.values) && frame.values.length) {
        if (item.collect) {
          const finished = item.collect(frame.values);
          if (finished === true) {
            pending.delete(reqId);
            try { if (ws.readyState === 1) ws.send(JSON.stringify({ _tag: "Interrupt", requestId: reqId, interruptors: [] })); } catch {}
            item.resolve(frame.values[0]);
          }
        } else if (item.streaming) {
          pending.delete(reqId);
          try { if (ws.readyState === 1) ws.send(JSON.stringify({ _tag: "Interrupt", requestId: reqId, interruptors: [] })); } catch {}
          item.resolve(frame.values[0]);
        }
      }
    }
  });
  ws.addEventListener("close", () => failAll(new TransportError("offline", "T3 provider connection closed.")));
  return {
    call(tag, payload, streaming = false) {
      const id = String(nextId++);
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => { pending.delete(id); reject(new TransportError("offline", "T3 provider operation timed out.")); }, streaming ? 9000 : 20000);
        pending.set(id, {
          streaming,
          resolve: (value) => { clearTimeout(timer); resolve(value); },
          reject: (error) => { clearTimeout(timer); reject(error); },
        });
        try { ws.send(JSON.stringify({ _tag: "Request", id, tag, payload, headers: [] })); }
        catch { pending.delete(id); clearTimeout(timer); reject(new TransportError("offline", "T3 provider connection failed.")); }
      });
    },
    stream(tag, payload, collect, timeout = 120000) {
      const id = String(nextId++);
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => { pending.delete(id); reject(new TransportError("offline", "T3 terminal command timed out.")); }, timeout);
        pending.set(id, {
          streaming: true,
          collect,
          resolve: (value) => { clearTimeout(timer); resolve(value); },
          reject: (error) => { clearTimeout(timer); reject(error); },
        });
        try { ws.send(JSON.stringify({ _tag: "Request", id, tag, payload, headers: [] })); }
        catch { pending.delete(id); clearTimeout(timer); reject(new TransportError("offline", "T3 provider connection failed.")); }
      });
    },
    close() {
      if (ws.readyState === 0 || ws.readyState === 1) ws.close();
      failAll(new TransportError("offline", "T3 provider connection closed."));
    },
  };
}

export async function ticketAndSocket(session, token, proofKey, allowLoopback = false, tailnetOrigin = null) {
  const transport = { allowLoopback, tailnetOrigin };
  trustedUrl(session.httpBaseUrl, httpSchemes(session.httpBaseUrl, transport));
  const ticketUrl = new URL("/api/auth/websocket-ticket/rpc", session.httpBaseUrl).toString();
  let response = await request(ticketUrl, { method: "POST", headers: { authorization: `DPoP ${token}` } }, (nonce) => proofKey.proof("POST", ticketUrl, token, nonce));
  if (response.status === 404) {
    const fallbackUrl = new URL("/api/auth/websocket-ticket", session.httpBaseUrl).toString();
    response = await request(fallbackUrl, { method: "POST", headers: { authorization: `DPoP ${token}` } }, (nonce) => proofKey.proof("POST", fallbackUrl, token, nonce));
  }
  const ticket = await responseBody(response, proofKey.thumbprint);
  if (typeof ticket.ticket !== "string") throw new TransportError("protocol", "T3 host returned an invalid WebSocket ticket.");
  const ws = trustedUrl(session.wsBaseUrl, wsSchemes(session.wsBaseUrl, transport));
  if (allowLoopback && !isLoopback(ws)) throw new TransportError("protocol", "Test WebSocket endpoint must be loopback.");
  if (!ws.pathname || ws.pathname === "/") ws.pathname = "/ws";
  const upgradeUrl = `${ws.protocol === "ws:" ? "http:" : "https:"}//${ws.host}${ws.pathname}`;
  ws.searchParams.set("wsTicket", ticket.ticket);
  ws.searchParams.set("orchestrationProtocol", "2");
  ws.searchParams.set("dpop", proofKey.proof("GET", upgradeUrl, ticket.ticket));
  return ws.toString();
}
