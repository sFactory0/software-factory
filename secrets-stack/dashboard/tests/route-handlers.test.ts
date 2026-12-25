import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POST as grant } from "@/app/api/backup/grant/route";
import { POST as activate } from "@/app/api/keys/activate/route";
import { POST as pending } from "@/app/api/keys/pending/route";
import { DELETE as deleteRecord, GET as readRecord, PUT as writeRecord } from "@/app/api/repositories/[owner]/[repo]/records/[kind]/[name]/route";
import { PUT as setVariable } from "@/app/api/repositories/[owner]/[repo]/env/[name]/variables/[variable]/route";
import { POST as reveal } from "@/app/api/repositories/[owner]/[repo]/env/[name]/reveal/route";

const params = (owner: string, repo: string, kind = "prompt", name = "review") => ({
  params: Promise.resolve({ owner, repo, kind, name }),
});
const variableParams = (variable: string) => ({
  params: Promise.resolve({ owner: "acme", repo: "app", name: "default.env", variable }),
});
const revealParams = { params: Promise.resolve({ owner: "acme", repo: "app", name: "default.env" }) };

function jsonRequest(url: string, method: string, body?: unknown): Request {
  return new Request(url, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

describe("route handlers", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    vi.stubEnv("SECRETS_API_ORIGIN", "https://api.example.test/secrets-api");
    vi.stubEnv("SECRETS_API_PUBLIC_ORIGIN", "https://api.example.test/secrets-api");
    vi.stubEnv("WEB_UI_USERNAME", "admin");
    vi.stubEnv("WEB_UI_PASSWORD", "operator-pass");
    fetchMock = vi.fn(async () => Response.json({ revision: 2 }));
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("forwards a write with the revision it read, under the operator login", async () => {
    const response = await writeRecord(
      jsonRequest("https://dash.test/api", "PUT", { content: "Be terse.", expected_revision: 1 }),
      params("acme", "app"),
    );

    expect(response.status).toBe(200);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [URL, RequestInit];
    expect(String(url)).toBe("https://api.example.test/secrets-api/api/repositories/acme/app/records/prompt/review");
    expect(init.method).toBe("PUT");
    expect(JSON.parse(String(init.body))).toEqual({ content: "Be terse.", expected_revision: 1 });
    expect((init.headers as Record<string, string>).Authorization).toBe(`Basic ${btoa("admin:operator-pass")}`);
  });

  it("refuses a name that would escape the repository path, before any call", async () => {
    const response = await writeRecord(jsonRequest("https://dash.test/x", "PUT", { content: "x" }), params("acme", ".."));
    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuses a body that is not an object or has no content", async () => {
    expect((await writeRecord(jsonRequest("https://dash.test/x", "PUT", ["x"]), params("acme", "app"))).status).toBe(400);
    expect((await writeRecord(jsonRequest("https://dash.test/x", "PUT", { expected_revision: 1 }), params("acme", "app"))).status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("passes a stale-write refusal and its current revision to the browser", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ detail: "The record changed since it was read.", current_revision: 3 }, { status: 409 }));
    const response = await writeRecord(jsonRequest("https://dash.test/x", "PUT", { content: "x", expected_revision: 1 }), params("acme", "app"));

    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ detail: "The record changed since it was read.", current_revision: 3 });
  });

  it("requires the revision to delete a record", async () => {
    const response = await deleteRecord(jsonRequest("https://dash.test/x", "DELETE"), params("acme", "app"));
    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("reads a text record without caching it", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ kind: "prompt", name: "review", revision: 1, content: "Be terse." }));
    const response = await readRecord(new Request("https://dash.test/x"), params("acme", "app"));

    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect((await response.json()).content).toBe("Be terse.");
  });

  it("reveals one variable with no caching and calls the reveal route by name", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ name: "TOKEN", value: "shown-once" }));
    const response = await reveal(jsonRequest("https://dash.test/x", "POST", { name: "TOKEN" }), revealParams);

    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(await response.json()).toEqual({ name: "TOKEN", value: "shown-once" });
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain("/env/default.env/reveal");
  });

  it("requires the variable name to be a shell name before revealing", async () => {
    const response = await reveal(jsonRequest("https://dash.test/x", "POST", { name: "bad name" }), revealParams);
    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sets one variable and requires the revision it edits", async () => {
    const missing = await setVariable(jsonRequest("https://dash.test/x", "PUT", { value: "v" }), variableParams("TOKEN"));
    expect(missing.status).toBe(400);

    const ok = await setVariable(jsonRequest("https://dash.test/x", "PUT", { value: "v", expected_revision: 1 }), variableParams("TOKEN"));
    expect(ok.status).toBe(200);
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain("/env/default.env/variables/TOKEN");
  });

  it("mints a backup grant that downloads from the host and is not cached", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ grant: "g.s", path: "/api/backup", expires_in_seconds: 300 }));
    const response = await grant();

    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(await response.json()).toEqual({
      url: "https://api.example.test/secrets-api/api/backup?grant=g.s",
      expires_in_seconds: 300,
    });
  });

  it("keeps the new private key out of any cache", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ recipient: "age1x", private_key: "AGE-SECRET-KEY-1X", expires_in_seconds: 1800 }));
    const response = await pending();
    expect(response.headers.get("Cache-Control")).toBe("no-store");
  });

  it("confirms a key by recipient only, never sending a private key", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ active: true, recipient: "age1x" }));
    await activate(jsonRequest("https://dash.test/x", "POST", { recipient: "age1x" }));
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.body).toBe(JSON.stringify({ recipient: "age1x" }));
  });

  it("answers with a 502 that names no secret when the host is unreachable", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("connect ECONNREFUSED"));
    const response = await readRecord(new Request("https://dash.test/x"), params("acme", "app"));
    expect(response.status).toBe(502);
    expect(await response.text()).not.toContain("ECONNREFUSED");
  });
});
