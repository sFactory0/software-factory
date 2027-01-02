import { afterEach, describe, expect, it, vi } from "vitest";
import type { HostConfigItem } from "@dashboard/types";
import { createHostConfig } from "@/lib/dashboard/host-config";

const item = (key: string, patch: Partial<HostConfigItem> = {}): HostConfigItem => ({
  key,
  label: key.replace("_", " "),
  type: "text",
  secret: false,
  exportable: true,
  configured: false,
  source: null,
  updated_at: null,
  value: null,
  ...patch,
});
const tz = (patch: Partial<HostConfigItem> = {}) => item("timezone", { type: "timezone", label: "Timezone", ...patch });
const saved = (key: string, value: string, patch: Partial<HostConfigItem> = {}) =>
  item(key, { configured: true, source: "saved", value, updated_at: "2026-12-01T10:00:00Z", ...patch });

const view = (settings: HostConfigItem[], credentials: HostConfigItem[] = []) => ({ settings, credentials });

function setup(initial = {}, timezone: () => string | null = () => "Europe/Berlin") {
  const notify = vi.fn();
  const hostConfig = createHostConfig({ notify, timezone }, initial);
  return { notify, hostConfig };
}

const stubFetch = (handler: (url: string, init?: RequestInit) => Response | Promise<Response>) => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};

afterEach(() => vi.unstubAllGlobals());

describe("loading Host Configuration", () => {
  it("adopts the registered settings and Connections and becomes ready", async () => {
    const connection = { ...item("github_token", { secret: true, exportable: false, hint: "…wxyz" }), value: undefined };
    const fetchMock = stubFetch(() =>
      Response.json(view([saved("git_name", "Ada")], [connection])),
    );
    const { hostConfig } = setup();
    expect(hostConfig.snapshot().status).toBe("idle");
    await hostConfig.load();
    expect(fetchMock).toHaveBeenCalledWith("/api/host-config", { cache: "no-store" });
    expect(hostConfig.snapshot().status).toBe("ready");
    expect(hostConfig.item("git_name")?.value).toBe("Ada");
    expect(hostConfig.snapshot().credentials[0]).toMatchObject({ key: "github_token", hint: "…wxyz" });
    expect(hostConfig.snapshot().credentials[0]).not.toHaveProperty("value");
  });

  it.each([
    ["an error status", () => Response.json({ detail: "nope" }, { status: 503 })],
    ["a malformed body", () => Response.json({ unexpected: true })],
  ])("marks itself unavailable on %s without throwing", async (_name, respond) => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    stubFetch(respond);
    const { hostConfig } = setup();
    await expect(hostConfig.load()).resolves.toBeUndefined();
    expect(hostConfig.snapshot().status).toBe("unavailable");
  });

  it("marks itself unavailable when the backend cannot be reached", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    stubFetch(() => {
      throw new TypeError("fetch failed");
    });
    const { hostConfig } = setup();
    await hostConfig.load();
    expect(hostConfig.snapshot().status).toBe("unavailable");
  });
});

describe("saving a setting", () => {
  it("PUTs the value to its key, adopts the saved view, and says so", async () => {
    const fetchMock = stubFetch(() => Response.json({ item: saved("git_name", "Ada Lovelace") }));
    const { hostConfig, notify } = setup({ settings: [item("git_name", { label: "Git name" }), item("git_email")], status: "ready" });
    const before = hostConfig.snapshot().settings[1];

    await expect(hostConfig.save("git_name", "Ada Lovelace")).resolves.toEqual({ ok: true });

    expect(fetchMock).toHaveBeenCalledWith("/api/host-config/git_name", {
      cache: "no-store",
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ value: "Ada Lovelace" }),
    });
    expect(hostConfig.item("git_name")).toMatchObject({ value: "Ada Lovelace", source: "saved", configured: true });
    expect(hostConfig.snapshot().settings[1]).toBe(before);
    expect(notify).toHaveBeenCalledWith("Git name saved.", "success");
  });

  it("returns the backend's fixed text for a rejected value and keeps what was shown", async () => {
    stubFetch(() => Response.json({ detail: "Enter an IANA timezone such as Europe/Berlin." }, { status: 422 }));
    const { hostConfig, notify } = setup({ settings: [tz()], status: "ready" });
    const outcome = await hostConfig.save("timezone", "Mars/Base");
    expect(outcome).toEqual({ ok: false, error: "Enter an IANA timezone such as Europe/Berlin." });
    expect(hostConfig.item("timezone")?.configured).toBe(false);
    expect(notify).toHaveBeenCalledWith("Saving Timezone failed: Enter an IANA timezone such as Europe/Berlin.", "error");
  });

  it("encodes the key into the path", async () => {
    const fetchMock = stubFetch(() => Response.json({ item: saved("a/b", "x") }));
    await setup().hostConfig.save("a/b", "x");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/host-config/a%2Fb");
  });
});

describe("removing a saved setting", () => {
  it("DELETEs the key and adopts the view that remains", async () => {
    const fetchMock = stubFetch(() => Response.json({ removed: true, item: item("git_name") }));
    const { hostConfig, notify } = setup({
      settings: [saved("git_name", "Ada", { label: "Git name" })],
      status: "ready",
    });
    await expect(hostConfig.remove("git_name")).resolves.toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledWith("/api/host-config/git_name", { cache: "no-store", method: "DELETE" });
    expect(hostConfig.item("git_name")?.configured).toBe(false);
    expect(notify).toHaveBeenCalledWith("Git name removed.", "success");
  });

  it("reports a failure as an outcome", async () => {
    stubFetch(() => Response.json({ detail: "Unknown host configuration key." }, { status: 404 }));
    const { hostConfig, notify } = setup();
    expect(await hostConfig.remove("nope")).toEqual({ ok: false, error: "Unknown host configuration key." });
    expect(notify).toHaveBeenCalledWith("Removing nope failed: Unknown host configuration key.", "error");
  });
});

describe("rotating the sandbox SSH key", () => {
  it("POSTs the rotate action, adopts the new public key, and returns the private key once", async () => {
    const rotated = saved("ssh_public_key", "ssh-ed25519 AAAA new", {
      label: "Sandbox SSH public key",
      managed: true,
      exportable: false,
      fingerprint: "SHA256:new",
    });
    const fetchMock = stubFetch(() => Response.json({ item: rotated, private_key: "-----BEGIN OPENSSH PRIVATE KEY-----\nkey\n" }));
    const { hostConfig, notify } = setup({
      settings: [saved("ssh_public_key", "ssh-ed25519 AAAA old", { label: "Sandbox SSH public key" })],
      status: "ready",
    });
    await expect(hostConfig.rotateSshKey()).resolves.toEqual({
      ok: true,
      privateKey: "-----BEGIN OPENSSH PRIVATE KEY-----\nkey\n",
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/host-config/ssh-key/rotate", { cache: "no-store", method: "POST" });
    expect(hostConfig.item("ssh_public_key")).toMatchObject({ value: "ssh-ed25519 AAAA new", fingerprint: "SHA256:new" });
    expect(notify).toHaveBeenCalledWith("Sandbox SSH key rotated.", "success");
  });

  it("reports a refused rotation as an outcome", async () => {
    stubFetch(() => Response.json({ detail: "The service is temporarily unavailable." }, { status: 503 }));
    const { hostConfig, notify } = setup({ settings: [item("ssh_public_key", { managed: true })], status: "ready" });
    await expect(hostConfig.rotateSshKey()).resolves.toEqual({
      ok: false,
      error: "The service is temporarily unavailable.",
    });
    expect(notify).toHaveBeenCalledWith(
      "Rotating Sandbox SSH key failed: The service is temporarily unavailable.",
      "error",
    );
  });
});

describe("the form's starting value", () => {
  it("proposes the browser timezone only while none is stored", () => {
    const { hostConfig } = setup({ settings: [tz(), item("git_name")], status: "ready" });
    expect(hostConfig.proposal("timezone")).toBe("Europe/Berlin");
    expect(hostConfig.startingValue("timezone")).toBe("Europe/Berlin");
    expect(hostConfig.proposal("git_name")).toBeNull();
    expect(hostConfig.startingValue("git_name")).toBe("");
  });

  it("uses the stored timezone, including one imported from the environment, over the browser's", () => {
    const { hostConfig } = setup({ settings: [tz({ configured: true, source: "imported", value: "Asia/Kolkata" })], status: "ready" });
    expect(hostConfig.proposal("timezone")).toBeNull();
    expect(hostConfig.startingValue("timezone")).toBe("Asia/Kolkata");
  });

  it("starts empty when the browser cannot name a timezone, and for an unknown key", () => {
    const { hostConfig } = setup({ settings: [tz()], status: "ready" }, () => null);
    expect(hostConfig.startingValue("timezone")).toBe("");
    expect(hostConfig.startingValue("unknown")).toBe("");
  });
});
