import { describe, expect, it, vi } from "vitest";

const { proxyToControlPlane } = vi.hoisted(() => ({
  proxyToControlPlane: vi.fn(async () => Response.json({ ok: true })),
}));

vi.mock("@/lib/control-plane", () => ({ proxyToControlPlane }));

import { PUT } from "@/app/api/[...path]/route";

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
});
