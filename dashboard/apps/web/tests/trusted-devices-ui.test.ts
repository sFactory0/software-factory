import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mock = vi.hoisted(() => ({
  state: {} as Record<string, unknown>,
  tailscale: {} as Record<string, unknown>,
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("section=devices"),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/hooks/use-trusted-devices", () => ({
  useTrustedDevices: () => mock.state,
}));

vi.mock("@/hooks/use-tailscale", () => ({
  useTailscale: () => mock.tailscale,
}));

import SettingsPage from "@/app/settings/page";
import { TrustedDeviceT3LinksModal } from "@/components/modals/trusted-device-t3-links-modal";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

const device = {
  id: "device-1",
  name: "Studio",
  environment_id: "env-1",
  platform: { os: "linux", arch: "x64", server_version: "0.1.11", hostname: "studio" },
  status: "ready",
  access_state: "installed",
  error: null,
  access: { factory_host: true, github: true, organization: "acme", host: "factory.example.com", user: "root", port: 22 },
  last_checked_at: "2026-12-10T10:00:00Z",
  last_action: { action: "test", status: "succeeded", detail: "Factory Host and GitHub access answered.", at: "2026-12-10T10:00:00Z" },
  created_at: "2026-12-10T09:00:00Z",
  updated_at: "2026-12-10T10:00:00Z",
};

const available = {
  factory_host: true,
  github: true,
  organization: "acme",
  host: "factory.example.com",
  user: "root",
  port: 22,
  public_origin: "https://factory.example.com",
};

function state(overrides: Record<string, unknown> = {}) {
  return {
    devices: [device],
    pending: null,
    available,
    loading: false,
    probing: false,
    connecting: false,
    busy: {},
    confirmRemove: null,
    error: null,
    setConfirmRemove: vi.fn(),
    probe: vi.fn(),
    connect: vi.fn(),
    dismiss: vi.fn(),
    install: vi.fn(),
    test: vi.fn(),
    refresh: vi.fn(),
    remove: vi.fn(),
    ...overrides,
  };
}

function tailscaleState(overrides: Record<string, unknown> = {}) {
  return {
    status: null,
    scanResult: null,
    loading: false,
    busy: null,
    error: null,
    save: vi.fn(),
    remove: vi.fn(),
    checkHost: vi.fn(),
    installHost: vi.fn(),
    joinHost: vi.fn(),
    scan: vi.fn(),
    ...overrides,
  };
}

beforeEach(() => {
  mock.tailscale = tailscaleState();
});

function render() {
  return renderWithDashboard(
    createElement(SettingsPage),
    createDashboard({
      initial: {
        hostConfig: { status: "ready", settings: [], credentials: [] },
        connections: { profiles: [], defaultName: null, status: "ready", login: null },
      },
    }),
  );
}

describe("Trusted Devices section", () => {
  it("renders the Pairing URL form and an installed device with its actions", () => {
    mock.state = state();
    const html = render();
    expect(html).toContain("Devices");
    expect(html).toContain("same Factory Host SSH access as an Admin Sandbox");
    expect(html).not.toContain("software-factory Development Sandbox");
    expect(html).toContain("Add a device");
    expect(html).toContain("T3 Pairing URL");
    expect(html).toContain("Connect device");
    expect(html).toContain("Studio");
    expect(html).toContain("root@factory.example.com:22");
    expect(html).toContain("Test access");
    expect(html).toContain("Refresh access");
    expect(html).toContain("T3Code");
    expect(html).toContain("Remove installed access");
  });

  it("asks the operator to confirm access before installing a probed device", () => {
    mock.state = state({
      devices: [],
      pending: { device: { ...device, status: "pending", access_state: "pending" }, available },
    });
    const html = render();
    expect(html).toContain("This device will receive");
    expect(html).toContain("Install access");
    expect(html).toContain("Organization acme");
    expect(html).toContain("encrypted to that device");
  });

  it("opens a T3Code link generator for an installed device", () => {
    const html = renderToStaticMarkup(createElement(TrustedDeviceT3LinksModal, {
      device: device as never,
      onClose: vi.fn(),
      onToast: vi.fn(),
    }));
    expect(html).toContain("Studio T3Code Links");
    expect(html).toContain("Generate");
    expect(html).toContain("expires after 24 hours");
  });

  it("shows an agent bound to another Factory instead of a generic failure", () => {
    const error = "The installed device agent is bound to another Factory. Remove this device, then add it again and install access from this Factory.";
    mock.state = state({ devices: [{ ...device, status: "mismatch", error }] });
    const html = render();
    expect(html).toContain("Agent bound to another Factory");
    expect(html).toContain(error);
  });

  it("shows an incomplete access warning and the backend error", () => {
    mock.state = state({
      devices: [],
      error: "The device is offline. Bring it online and retry.",
      available: { ...available, github: false, public_origin: null },
    });
    const html = render();
    expect(html).toContain("no public HTTPS address");
    expect(html).toContain("Connect a GitHub Organization");
    expect(html).toContain("The device is offline");
  });
});
