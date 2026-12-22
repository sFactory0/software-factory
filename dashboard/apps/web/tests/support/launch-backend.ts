import { vi } from "vitest";

/** Stubs fetch as a Launch Request backend and returns every call it receives. */
export function launchBackend(launchStatus = "failed") {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    if (url === "/api/apps") return Response.json({ request_id: "req-1" });
    if (url.endsWith("/relaunch") || url.includes("/relaunch?")) return Response.json({ request_id: "req-2" });
    if (url.startsWith("/api/launches/")) {
      return Response.json({
        request: { request_id: url.split("/").pop(), app_id: "a", kind: "create", status: launchStatus, current_label: launchStatus, steps: [], logs: [], created_at: "t", updated_at: "t" },
        app: null,
      });
    }
    return Response.json({});
  }));
  return calls;
}
