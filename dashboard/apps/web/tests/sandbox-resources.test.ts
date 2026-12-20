import { createElement } from "react";
import { describe, expect, it } from "vitest";
import type { HostConfigItem } from "@dashboard/types";

import { HostDefaultsSection } from "@/components/settings/host-defaults-section";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

const item = (over: Partial<HostConfigItem> & Pick<HostConfigItem, "key" | "label" | "type">): HostConfigItem => ({
  secret: false,
  exportable: true,
  section: "general",
  configured: true,
  source: "default",
  updated_at: null,
  value: null,
  sandbox_type: null,
  options: [],
  ...over,
});

const gvisor = [
  item({ key: "modal_gvisor_cpu_limit", label: "Modal gVisor CPU limit", type: "cpu-count", sandbox_type: "modal-gvisor", value: "8" }),
  item({ key: "modal_gvisor_memory_limit_gib", label: "Modal gVisor memory limit", type: "memory-gib", sandbox_type: "modal-gvisor", value: "16" }),
];
const vm = [
  item({
    key: "modal_vm_cpu_limit", label: "Modal VM CPU limit", type: "cpu-count", sandbox_type: "modal-vm", value: "6",
    source: "saved", updated_at: "2026-12-14T00:00:00Z",
  }),
  item({ key: "modal_vm_memory_limit_gib", label: "Modal VM memory limit", type: "memory-gib", sandbox_type: "modal-vm", value: "16" }),
];
const openshell = [
  item({ key: "openshell_cpu_limit", label: "OpenShell CPU limit", type: "cpu-count", sandbox_type: "openshell", value: null, source: null, configured: false }),
  item({ key: "openshell_memory_limit_gib", label: "OpenShell memory limit", type: "memory-gib", sandbox_type: "openshell", value: null, source: null, configured: false }),
];
const docker = [
  item({
    key: "docker_cloud_size", label: "Docker Cloud size", type: "sandbox-size", sandbox_type: "docker-cloud", value: "medium",
    options: [
      { value: "micro", label: "1 CPU, 2 GiB (micro)" },
      { value: "small", label: "2 CPU, 4 GiB (small)" },
      { value: "medium", label: "4 CPU, 8 GiB (medium)" },
    ],
  }),
];
const general = [item({ key: "git_name", label: "Git name", type: "text", value: "Ada", source: "saved" })];

const render = (settings: HostConfigItem[]) =>
  renderWithDashboard(
    createElement(HostDefaultsSection),
    createDashboard({ initial: { hostConfig: { status: "ready", settings, credentials: [] } } }),
  );
const control = (html: string, id: string) => html.match(new RegExp(`<(?:input|button|select)[^>]*id="${id}"[^>]*>`))?.[0] ?? "";

describe("Host Defaults → Sandbox resources", () => {
  it("lists the sandbox types in the backend's order and shows the first type's limits", () => {
    const html = render([...general, ...gvisor, ...vm, ...openshell, ...docker]);
    expect(html).toContain('id="settings-host-sandbox-resources"');
    expect(html).toContain(">Sandbox resources</h3>");
    const select = control(html, "sandbox-resource-type");
    expect(select).toContain("<select");
    for (const label of ["Modal gVisor", "Modal VM", "OpenShell (Trusted Device)", "Docker Cloud"]) {
      expect(html).toContain(`>${label}</option>`);
    }
    expect(html.indexOf(">Modal gVisor</option>")).toBeLessThan(html.indexOf(">Docker Cloud</option>"));
    expect(control(html, "settings-host-modal_gvisor_cpu_limit")).toContain('value="8"');
    expect(html).not.toContain('id="settings-host-modal_vm_cpu_limit"');
  });

  it("keeps the general Host Defaults out of the sandbox resources", () => {
    const html = render([...general, ...gvisor]);
    expect(control(html, "settings-host-git_name")).toContain('value="Ada"');
    expect(html).toContain('aria-label="Host defaults"');
    const resources = html.slice(html.indexOf('id="settings-host-sandbox-resources"'));
    expect(resources).not.toContain('id="settings-host-git_name"');
  });

  it("edits a CPU or memory limit as a whole number of at least 1", () => {
    const html = render(gvisor);
    for (const id of ["settings-host-modal_gvisor_cpu_limit", "settings-host-modal_gvisor_memory_limit_gib"]) {
      expect(control(html, id)).toContain('type="number"');
      expect(control(html, id)).toContain('min="1"');
      expect(control(html, id)).toContain('step="1"');
    }
  });

  it("offers Remove saved value only for a saved limit, and a saved limit reads as saved", () => {
    const html = render(vm);
    expect(html).toContain("Saved · ");
    expect(control(html, "settings-host-modal_vm_cpu_limit-remove")).toContain("<button");
    expect(control(html, "settings-host-modal_vm_memory_limit_gib-remove")).toBe("");
  });

  it("shows an unset OpenShell limit as the device or gateway default, with nothing to remove", () => {
    const html = render(openshell);
    expect(control(html, "settings-host-openshell_cpu_limit")).toContain('placeholder="Device default"');
    expect(control(html, "settings-host-openshell_cpu_limit")).toContain('value=""');
    expect(html).toContain("Not set");
    expect(control(html, "settings-host-openshell_cpu_limit-remove")).toBe("");
  });

  it("offers the Docker Cloud sizes as a choice and selects the default medium size", () => {
    const html = render(docker);
    expect(control(html, "settings-host-docker_cloud_size")).toContain("<select");
    expect(html).toContain('<option value="micro">1 CPU, 2 GiB (micro)</option>');
    expect(html).toContain('<option value="small">2 CPU, 4 GiB (small)</option>');
    expect(html).toMatch(/<option value="medium"[^>]*selected=""[^>]*>4 CPU, 8 GiB \(medium\)<\/option>/);
    expect(control(html, "settings-host-docker_cloud_size")).not.toContain("<input");
  });

  it("leaves the section out of an older backend that sends no sandbox types", () => {
    const html = render(general);
    expect(html).not.toContain("Sandbox resources");
    expect(html).not.toContain('id="sandbox-resource-type"');
  });
});
