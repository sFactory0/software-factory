import { describe, expect, it, vi } from "vitest";

const { proxyToControlPlane } = vi.hoisted(() => ({
  proxyToControlPlane: vi.fn(async () => Response.json({ ok: true })),
}));

vi.mock("@/lib/control-plane", () => ({ proxyToControlPlane }));

import { DELETE, GET, POST, PUT, PATCH } from "@/app/api/[...path]/route";

describe("dashboard API proxy route", () => {
  it("routes PUT requests to the control plane proxy", async () => {
    const request = new Request("http://localhost:3000/api/settings", {
      method: "PUT",
      body: JSON.stringify({ writing_model: "codex-luna" }),
    });
    const response = await PUT(request, { params: Promise.resolve({ path: ["settings"] }) });

    expect(response.status).toBe(200);
    expect(proxyToControlPlane).toHaveBeenCalledWith(request, ["settings"]);
  });
  it("routes PATCH requests to the control plane proxy", async () => {
    const request = new Request("http://localhost:3000/api/settings", {
      method: "PATCH",
      body: JSON.stringify({ writing_model: "codex-luna" }),
    });
    const response = await PATCH(request, { params: Promise.resolve({ path: ["settings"] }) });

    expect(response.status).toBe(200);
    expect(proxyToControlPlane).toHaveBeenCalledWith(request, ["settings"]);
  });

  it("routes the OpenCode Sign-in PUT, check POST, and DELETE requests to the control plane proxy", async () => {
    const context = (...path: string[]) => ({ params: Promise.resolve({ path }) });
    const put = new Request("http://localhost:3000/api/opencode-admin", { method: "PUT", body: JSON.stringify({ key: "k" }) });
    const check = new Request("http://localhost:3000/api/opencode-admin/check", { method: "POST" });
    const remove = new Request("http://localhost:3000/api/opencode-admin", { method: "DELETE" });
    expect((await PUT(put, context("opencode-admin"))).status).toBe(200);
    expect((await POST(check, context("opencode-admin", "check"))).status).toBe(200);
    expect((await DELETE(remove, context("opencode-admin"))).status).toBe(200);
    expect(proxyToControlPlane).toHaveBeenCalledWith(put, ["opencode-admin"]);
    expect(proxyToControlPlane).toHaveBeenCalledWith(check, ["opencode-admin", "check"]);
    expect(proxyToControlPlane).toHaveBeenCalledWith(remove, ["opencode-admin"]);
  });

  it("routes Host Configuration list, PUT, and DELETE requests to the control plane proxy", async () => {
    const context = (...path: string[]) => ({ params: Promise.resolve({ path }) });
    const list = new Request("http://localhost:3000/api/host-config");
    const put = new Request("http://localhost:3000/api/host-config/git_name", { method: "PUT", body: JSON.stringify({ value: "Ada" }) });
    const remove = new Request("http://localhost:3000/api/host-config/git_name", { method: "DELETE" });
    expect((await GET(list, context("host-config"))).status).toBe(200);
    expect((await PUT(put, context("host-config", "git_name"))).status).toBe(200);
    expect((await DELETE(remove, context("host-config", "git_name"))).status).toBe(200);
    expect(proxyToControlPlane).toHaveBeenCalledWith(list, ["host-config"]);
    expect(proxyToControlPlane).toHaveBeenCalledWith(put, ["host-config", "git_name"]);
    expect(proxyToControlPlane).toHaveBeenCalledWith(remove, ["host-config", "git_name"]);
  });

  it("routes the Local Factory tool report request to the control plane proxy", async () => {
    const tools = new Request("http://localhost:3000/api/host-config/tools");
    expect((await GET(tools, { params: Promise.resolve({ path: ["host-config", "tools"] }) })).status).toBe(200);
    expect(proxyToControlPlane).toHaveBeenCalledWith(tools, ["host-config", "tools"]);
  });

  it("routes Modal Profile add, replace token, set default, and remove requests to the control plane proxy", async () => {
    const context = (...path: string[]) => ({ params: Promise.resolve({ path }) });
    const base = "http://localhost:3000/api/host-config/modal-profiles";
    const add = new Request(base, { method: "POST", body: JSON.stringify({ name: "work" }) });
    const token = new Request(`${base}/work/token`, { method: "PUT", body: JSON.stringify({ token_id: "a", token_secret: "b" }) });
    const makeDefault = new Request(`${base}/work/default`, { method: "PUT" });
    const remove = new Request(`${base}/work`, { method: "DELETE" });
    expect((await POST(add, context("host-config", "modal-profiles"))).status).toBe(200);
    expect((await PUT(token, context("host-config", "modal-profiles", "work", "token"))).status).toBe(200);
    expect((await PUT(makeDefault, context("host-config", "modal-profiles", "work", "default"))).status).toBe(200);
    expect((await DELETE(remove, context("host-config", "modal-profiles", "work"))).status).toBe(200);
    expect(proxyToControlPlane).toHaveBeenCalledWith(add, ["host-config", "modal-profiles"]);
    expect(proxyToControlPlane).toHaveBeenCalledWith(token, ["host-config", "modal-profiles", "work", "token"]);
    expect(proxyToControlPlane).toHaveBeenCalledWith(makeDefault, ["host-config", "modal-profiles", "work", "default"]);
    expect(proxyToControlPlane).toHaveBeenCalledWith(remove, ["host-config", "modal-profiles", "work"]);
  });
});
