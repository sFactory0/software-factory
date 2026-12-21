import { afterEach, describe, expect, it, vi } from "vitest";
import { CREDENTIAL_HEALTH_PATH, CredentialHealthController } from "@/lib/dashboard/credential-health";

const REPORT = {
  probe_run: false,
  needs_attention: 1,
  items: [
    { group: "Resource Plane", label: "RESOURCE_PLANE_ADMIN_TOKEN", state: "set", ok: true, origin: "saved", probe: "not-run" },
    { group: "Factory Host SSH", label: "FACTORY_HOST_SSH_HOST", state: "unset", ok: false, origin: null, probe: null },
  ],
};
const PROBED = {
  ...REPORT,
  probe_run: true,
  needs_attention: 0,
  items: [{ ...REPORT.items[0], probe: "accepted" }, { ...REPORT.items[1], state: "set", ok: true, origin: "saved", probe: null }],
};

const stubFetch = (handler: (url: string, init?: RequestInit) => Response | Promise<Response>) => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the credential health panel client (ADR 0227)", () => {
  it("mount reads the saved status with one GET and never posts to the Resource Plane route", async () => {
    const fetchMock = stubFetch(() => Response.json(REPORT));
    const controller = new CredentialHealthController();
    await controller.mount();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(CREDENTIAL_HEALTH_PATH, { cache: "no-store" });
    expect(controller.getSnapshot()).toEqual({ status: "ready", report: REPORT });
  });

  it("refresh is the one call that posts to the Refresh route, and it reports the probe", async () => {
    const fetchMock = stubFetch((url) => (url.endsWith("/refresh") ? Response.json(PROBED) : Response.json(REPORT)));
    const controller = new CredentialHealthController();
    await controller.mount();
    await controller.refresh();
    expect(fetchMock.mock.calls.map(([url, init]) => [url, init?.method ?? "GET"])).toEqual([
      [CREDENTIAL_HEALTH_PATH, "GET"],
      [`${CREDENTIAL_HEALTH_PATH}/refresh`, "POST"],
    ]);
    expect(controller.getSnapshot()).toEqual({ status: "ready", report: PROBED });
  });

  it("keeps the last status when a refresh fails, and logs fixed text without the failed body", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    stubFetch((url) =>
      url.endsWith("/refresh") ? new Response("upstream said SENTINEL-body-7f", { status: 503 }) : Response.json(REPORT),
    );
    const controller = new CredentialHealthController();
    await controller.mount();
    await controller.refresh();
    expect(controller.getSnapshot()).toEqual({ status: "failed", report: REPORT });
    expect(errorSpy).toHaveBeenCalledWith("Credential health status could not be read.");
    expect(JSON.stringify(errorSpy.mock.calls)).not.toContain("SENTINEL-body-7f");
  });

  it("treats a malformed body as a failed read rather than a throw", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    stubFetch(() => Response.json({ probe_run: "yes", items: "none" }));
    const controller = new CredentialHealthController();
    await expect(controller.mount()).resolves.toBeUndefined();
    expect(controller.getSnapshot()).toEqual({ status: "failed", report: null });
  });

  it("ignores a second Refresh while a read is already running", async () => {
    let release!: (response: Response) => void;
    const fetchMock = stubFetch(() => new Promise<Response>((resolve) => (release = resolve)));
    const controller = new CredentialHealthController();
    const mounted = controller.mount();
    void controller.refresh();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    release(Response.json(REPORT));
    await mounted;
    expect(controller.getSnapshot().status).toBe("ready");
  });

  it("does not apply a response that arrives after the panel is disposed", async () => {
    let release!: (response: Response) => void;
    stubFetch(() => new Promise<Response>((resolve) => (release = resolve)));
    const controller = new CredentialHealthController();
    const mounted = controller.mount();
    controller.dispose();
    release(Response.json(REPORT));
    await mounted;
    expect(controller.getSnapshot()).toEqual({ status: "loading", report: null });
  });

  it("notifies a subscriber on each change and stops after it unsubscribes", async () => {
    stubFetch(() => Response.json(REPORT));
    const controller = new CredentialHealthController();
    const listener = vi.fn();
    const unsubscribe = controller.subscribe(listener);
    await controller.mount();
    const notified = listener.mock.calls.length;
    expect(notified).toBeGreaterThanOrEqual(2);
    unsubscribe();
    await controller.refresh();
    expect(listener.mock.calls.length).toBe(notified);
  });
});
