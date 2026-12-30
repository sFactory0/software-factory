import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ProfileInfo } from "@dashboard/types";
import { FreshSandboxModal } from "@/components/modals/fresh-sandbox-modal";
import { createDashboard } from "@/lib/dashboard";
import { PROVIDER_UI_LIST } from "@/lib/provider-ui";
import { EMPTY_T3_CONNECT } from "@/lib/t3-connect";
import { renderWithDashboard } from "./support/render";
import type { BrowserStorage } from "@/lib/dashboard/browser";
import { createModalProfile, MODAL_PROFILE_STORAGE_KEY } from "@/lib/dashboard/modal-profile";

const profiles = [
  { name: "alpha", active: false },
  { name: "beta", active: true },
];

function memoryStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  const storage: BrowserStorage = { get: (k) => data.get(k) ?? null, set: (k, v) => void data.set(k, v) };
  return { storage, data };
}

afterEach(() => vi.unstubAllGlobals());

describe("Modal Profile selection", () => {
  it("restores the remembered profile before loading the list, and keeps it when it still exists", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json(profiles)));
    const { storage } = memoryStorage({ [MODAL_PROFILE_STORAGE_KEY]: " beta " });
    const profile = createModalProfile({ storage });
    const loading = profile.load();
    expect(profile.current()).toBe("beta");
    expect(profile.snapshot().loaded).toBe(false);
    await loading;
    expect(profile.snapshot()).toMatchObject({ selected: "beta", loaded: true, profiles });
  });

  it("falls back to all, and forgets the remembered name, when that profile no longer exists", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json(profiles)));
    const { storage, data } = memoryStorage({ [MODAL_PROFILE_STORAGE_KEY]: "retired" });
    const profile = createModalProfile({ storage });
    await profile.load();
    expect(profile.current()).toBe("all");
    expect(data.get(MODAL_PROFILE_STORAGE_KEY)).toBe("all");
  });

  it("keeps the remembered profile when the list is empty or cannot be loaded, and still finishes loading", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { storage } = memoryStorage({ [MODAL_PROFILE_STORAGE_KEY]: "beta" });
    vi.stubGlobal("fetch", vi.fn(async () => Response.json([])));
    const empty = createModalProfile({ storage });
    await empty.load();
    expect(empty.snapshot()).toMatchObject({ selected: "beta", loaded: true });

    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    const offline = createModalProfile({ storage });
    await offline.load();
    expect(offline.snapshot()).toMatchObject({ selected: "beta", loaded: true, profiles: [] });
  });

  it("remembers a selection and tells listeners, even when it repeats", () => {
    const { storage, data } = memoryStorage();
    const profile = createModalProfile({ storage });
    const listener = vi.fn();
    const stop = profile.onSelect(listener);
    profile.select("alpha");
    profile.select("alpha");
    expect(profile.current()).toBe("alpha");
    expect(data.get(MODAL_PROFILE_STORAGE_KEY)).toBe("alpha");
    expect(listener).toHaveBeenCalledTimes(2);
    stop();
    profile.select("beta");
    expect(listener).toHaveBeenCalledTimes(2);
  });

  it("does not announce a restored or corrected selection as a switch", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json(profiles)));
    const { storage } = memoryStorage({ [MODAL_PROFILE_STORAGE_KEY]: "retired" });
    const profile = createModalProfile({ storage });
    const listener = vi.fn();
    profile.onSelect(listener);
    await profile.load();
    expect(listener).not.toHaveBeenCalled();
  });
});

describe("Modal Profile on the launch form, with a Sign-in choice per Provider", () => {
  const profiles: ProfileInfo[] = [{ name: "alpha", active: false }, { name: "beta", active: true }];
  const launch = () =>
    renderWithDashboard(
      createElement(FreshSandboxModal, {
        open: true,
        profiles,
        selectedProfile: "beta",
        t3Connect: EMPTY_T3_CONNECT,
        onClose: () => undefined,
        onToast: () => undefined,
        onLaunched: () => undefined,
      }),
      createDashboard(),
    );
  /** One Provider's Sign-in control as the form renders it: its fieldset, through the closing tag. */
  const controlMarkup = (html: string, id: string) => html.match(new RegExp(`<fieldset[^>]*id="${id}"[\\s\\S]*?</fieldset>`))?.[0] ?? "";

  it("keeps the Modal Profile selector on the launch form, where it chooses the Modal workspace", () => {
    const html = launch();
    expect(html).toMatch(/<select[^>]*><option value="alpha"/);
    expect(html).toMatch(/<option value="beta"[^>]*selected=""/);
  });

  it("gives Exclusive Providers Automatic radios and Shared Providers direct checkboxes, in dashboard order", () => {
    const html = launch();
    const order = PROVIDER_UI_LIST.map((entry) => html.indexOf(`id="launch-sign-in-${entry.id}"`));
    expect(order.every((index) => index > -1)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    for (const entry of PROVIDER_UI_LIST) {
      const control = controlMarkup(html, `launch-sign-in-${entry.id}`);
      if (entry.sharing === "exclusive") {
        expect(control).toMatch(/<input(?=[^>]*type="radio")(?=[^>]*value="automatic")(?=[^>]*checked="")/);
      } else {
        expect(control).not.toContain('type="radio"');
        expect(control).not.toContain('type="checkbox"');
        expect(control).toContain("Checking Sign-ins…");
      }
    }
  });

  it("disables Launch Sandbox while sign-in eligibility is loading", () => {
    const html = launch();
    const launchButton = html.split("<button").find((segment) => segment.includes("<span>Launch Sandbox</span>"));
    expect(launchButton?.slice(0, launchButton.indexOf(">"))).toContain('disabled=""');
  });
});
