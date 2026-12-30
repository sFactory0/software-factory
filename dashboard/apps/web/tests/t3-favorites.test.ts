import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  SandboxT3FavoritesResponseSchema,
  type SandboxSummary,
  type SandboxT3FavoritesResponse,
} from "@dashboard/types";

import SandboxesPage from "@/app/sandboxes/page";
import {
  INITIAL_T3_FAVORITES_STATE,
  T3FavoritesModal,
  T3FavoritesModalView,
  type T3FavoritesViewState,
} from "@/components/modals/t3-favorites-modal";
import { createDashboard } from "@/lib/dashboard";
import { supportsT3FavoritesSync } from "@/lib/sandbox-t3-actions";
import {
  buildSandboxT3FavoritesPath,
  buildSandboxT3FavoritesSyncPath,
  canConfirmT3Favorites,
  favoriteDiffLines,
  readSandboxT3Favorites,
  syncSandboxT3Favorites,
} from "@/lib/t3-favorites";
import { renderWithDashboard } from "./support/render";

const FAV_A = { provider: "opencode", model: "opencode-go/deepseek-v4.1-flash" };
const FAV_B = { provider: "codex", model: "gpt-6.1-sol" };
const FAV_C = { provider: "claudeAgent", model: "claude-haiku-5-5" };

const runningModal: SandboxSummary = { id: "sb-1", name: "Alpha", running: true, profile: "alpha" };

function responseWith(overrides: Record<string, unknown> = {}): SandboxT3FavoritesResponse {
  return SandboxT3FavoritesResponseSchema.parse({
    sandbox_id: "sb-1",
    available: true,
    reason: null,
    favorites: [FAV_A, FAV_C],
    saved: [FAV_A, FAV_B],
    diff: { removed: [FAV_B], added: [FAV_C], reordered: false, identical: false },
    t3_state: "customized",
    ...overrides,
  });
}

function viewHtml(
  state: Partial<T3FavoritesViewState>,
  target: SandboxSummary = runningModal,
): string {
  return renderToStaticMarkup(
    createElement(T3FavoritesModalView, {
      target,
      state: { ...INITIAL_T3_FAVORITES_STATE, loading: false, ...state },
      onClose: () => undefined,
      onConfirm: () => undefined,
    }),
  );
}

function confirmButton(html: string): string {
  const buttons = html.match(/<button\b[^>]*>[\s\S]*?<\/button>/g) ?? [];
  const button = buttons.find((item) => item.includes("Replace saved favorites") || item.includes("Saving..."));
  if (!button) throw new Error("confirmation button not found");
  return button;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Sync T3Code favorites visibility", () => {
  it("offers the action only on running Modal and Docker Cloud sandboxes, not OpenShell, stopped, or booting ones", () => {
    expect(supportsT3FavoritesSync(runningModal)).toBe(true);
    expect(supportsT3FavoritesSync({ ...runningModal, backend: "modal" })).toBe(true);
    expect(supportsT3FavoritesSync({ ...runningModal, backend: "docker" })).toBe(true);
    expect(supportsT3FavoritesSync({ ...runningModal, backend: "openshell" })).toBe(false);
    expect(supportsT3FavoritesSync({ ...runningModal, running: false })).toBe(false);
    expect(supportsT3FavoritesSync({ ...runningModal, booting: true })).toBe(false);
  });

  it("renders the action on mobile cards and desktop rows for running Modal and Docker Cloud only", () => {
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({
        path: "/sandboxes",
        initial: {
          inventory: {
            sandboxes: [
              { id: "sb-m", name: "Modal", running: true, profile: "alpha", app_name: "alpha-app", backend: "modal" },
              { id: "sb-d", name: "Docker", running: true, backend: "docker" },
              { id: "sb-o", name: "OpenShell", running: true, backend: "openshell" },
              { id: "sb-boot", name: "Booting", running: true, booting: true, backend: "modal" },
              { id: "sb-stop", name: "Stopped", running: false, backend: "modal" },
            ],
          },
        },
      }),
    );

    expect(html).toContain("Booting");
    expect(html).not.toContain("Stopped");
    // One mobile button and one desktop button for each of the two Modal/Docker Cloud sandboxes.
    expect(html.match(/Sync T3Code favorites/g)?.length).toBe(4);
  });
});

describe("Sync T3Code favorites client", () => {
  it("builds read and sync paths with the encoded profile", () => {
    expect(buildSandboxT3FavoritesPath("sb 1", "team a")).toBe(
      "/api/sandboxes/sb%201/t3-favorites?profile=team%20a",
    );
    expect(buildSandboxT3FavoritesPath("sb-1", null)).toBe("/api/sandboxes/sb-1/t3-favorites");
    expect(buildSandboxT3FavoritesSyncPath("sb 1", "team a")).toBe(
      "/api/sandboxes/sb%201/t3-favorites/sync?profile=team%20a",
    );
    expect(buildSandboxT3FavoritesSyncPath("sb-1", undefined)).toBe("/api/sandboxes/sb-1/t3-favorites/sync");
  });

  it("reads and syncs through the backend routes and parses the response", async () => {
    const payload = responseWith();
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(payload), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const read = await readSandboxT3Favorites({ id: "sb-1", profile: "alpha" });
    expect(read.favorites).toEqual([FAV_A, FAV_C]);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/sandboxes/sb-1/t3-favorites?profile=alpha",
      expect.objectContaining({ cache: "no-store" }),
    );

    await syncSandboxT3Favorites({ id: "sb-1", profile: "alpha" });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/sandboxes/sb-1/t3-favorites/sync?profile=alpha",
      { method: "POST" },
    );
  });

  it("surfaces the backend's clear message when reading or syncing fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ detail: "Could not reach the sandbox (RuntimeError)" }), {
        status: 409,
      })),
    );

    await expect(readSandboxT3Favorites({ id: "sb-1" })).rejects.toThrow("Could not reach the sandbox");
    await expect(syncSandboxT3Favorites({ id: "sb-1" })).rejects.toThrow("Could not reach the sandbox");
  });

  it("renders removed entries with - and added entries with +, and allows confirmation only for a change", () => {
    const diff = responseWith().diff;
    expect(favoriteDiffLines(diff)).toEqual([
      { kind: "removed", text: "- codex: gpt-6.1-sol" },
      { kind: "added", text: "+ claudeAgent: claude-haiku-5-5" },
    ]);
    expect(canConfirmT3Favorites(responseWith())).toBe(true);
    expect(canConfirmT3Favorites(responseWith({
      diff: { removed: [], added: [], reordered: true, identical: false },
    }))).toBe(true);
    expect(canConfirmT3Favorites(responseWith({
      diff: { removed: [], added: [], reordered: false, identical: true },
    }))).toBe(false);
    expect(canConfirmT3Favorites(responseWith({ available: false, reason: "Sandbox is not running." }))).toBe(false);
    expect(canConfirmT3Favorites(null)).toBe(false);
  });
});

describe("Sync T3Code favorites dialog states", () => {
  it("opens in a loading state for a target and renders nothing without one", () => {
    const html = renderToStaticMarkup(
      createElement(T3FavoritesModal, { target: runningModal, onClose: () => undefined, onToast: () => undefined }),
    );
    expect(html).toContain('aria-label="Sync T3Code favorites"');
    expect(html).toContain("Reading the T3Code favorites from the sandbox...");
    expect(confirmButton(html)).toMatch(/\sdisabled=""/);

    expect(
      renderToStaticMarkup(
        createElement(T3FavoritesModal, { target: null, onClose: () => undefined, onToast: () => undefined }),
      ),
    ).toBe("");
  });

  it("shows removed and added favorites in diff styling with confirmation enabled", () => {
    const html = viewHtml({ response: responseWith() });

    expect(html).toContain('data-testid="t3-favorites-diff"');
    expect(html).toContain("- codex: gpt-6.1-sol");
    expect(html).toContain("+ claudeAgent: claude-haiku-5-5");
    expect(html).toContain("bg-error/10");
    expect(html).toContain("bg-success/10");
    expect(html).toContain("future fresh launches");
    expect(html).toContain("running sandboxes and snapshot restores keep their saved favorites");
    expect(confirmButton(html)).not.toMatch(/\sdisabled=/);
  });

  it("shows a reordering note for an order-only change and keeps confirmation enabled", () => {
    const html = viewHtml({
      response: responseWith({
        favorites: [FAV_B, FAV_A],
        saved: [FAV_A, FAV_B],
        diff: { removed: [], added: [], reordered: true, identical: false },
      }),
    });

    expect(html).toContain('data-testid="t3-favorites-reordered"');
    expect(html).toContain("Only the order changed");
    expect(html).not.toContain('data-testid="t3-favorites-diff"');
    expect(confirmButton(html)).not.toMatch(/\sdisabled=/);
  });

  it("shows no differences and disables confirmation for identical lists", () => {
    const html = viewHtml({
      response: responseWith({
        favorites: [FAV_A, FAV_B],
        saved: [FAV_A, FAV_B],
        diff: { removed: [], added: [], reordered: false, identical: true },
      }),
    });

    expect(html).toContain('data-testid="t3-favorites-identical"');
    expect(html).toContain("No differences");
    expect(confirmButton(html)).toMatch(/\sdisabled=""/);
  });

  it("shows an unavailable sandbox reason and disables confirmation", () => {
    const html = viewHtml({
      response: responseWith({
        available: false,
        reason: "Sandbox is not running.",
        favorites: null,
        diff: { removed: [], added: [], reordered: false, identical: true },
      }),
    });

    expect(html).toContain('role="alert"');
    expect(html).toContain("Sandbox is not running.");
    expect(confirmButton(html)).toMatch(/\sdisabled=""/);
  });

  it("shows read and save errors clearly, and a saving state disables both buttons", () => {
    const readError = viewHtml({ error: "Could not reach the sandbox (RuntimeError)" });
    expect(readError).toContain('role="alert"');
    expect(readError).toContain("Could not reach the sandbox (RuntimeError)");
    expect(confirmButton(readError)).toMatch(/\sdisabled=""/);

    const saveError = viewHtml({ response: responseWith(), saveError: "The sandbox stopped before confirmation." });
    expect(saveError).toContain("Could not sync the T3Code favorites: The sandbox stopped before confirmation.");
    expect(confirmButton(saveError)).not.toMatch(/\sdisabled=/);

    const saving = viewHtml({ response: responseWith(), saving: true });
    expect(saving).toContain("Saving...");
    expect(confirmButton(saving)).toMatch(/\sdisabled=""/);
    expect(saving.match(/<button\b[^>]*>[\s\S]*?<\/button>/g)?.filter((b) => /\sdisabled=""/.test(b)).length).toBe(3);
  });
});
