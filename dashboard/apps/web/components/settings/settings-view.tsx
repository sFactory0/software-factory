"use client";

import { useEffect, useState, type ComponentType } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useFactorySettings } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";
import { BackupTransferSection } from "./backup-transfer-section";
import { ConnectionsSection } from "./connections-section";
import { DeploymentStackSection } from "./deployment-stack-section";
import { DevicesSection } from "./devices-section";
import { GeneralSettingsSection } from "./general-section";
import { HostDefaultsSection } from "./host-defaults-section";
import { ModelFallbackSection } from "./model-fallback-section";
import { OrchestrationSection } from "./orchestration-section";
import { PromptsSection } from "./prompts-section";
import { ProvidersSection } from "./providers-section";
import { QuotaRefresherSection } from "./quota-refresher-section";
import {
  resolveSectionFromHash,
  resolveSettingsSection,
  settingsSectionHref,
  type SettingsSectionId,
} from "./sections";
import { SettingsDraftsProvider, useOptionalSettingsDrafts } from "./settings-drafts";
import { SettingsSidebar } from "./settings-sidebar";

const SECTION_PANELS: Record<SettingsSectionId, ComponentType> = {
  general: GeneralSettingsSection,
  orchestration: OrchestrationSection,
  prompts: PromptsSection,
  "host-defaults": HostDefaultsSection,
  connections: ConnectionsSection,
  devices: DevicesSection,
  providers: ProvidersSection,
  "model-fallback": ModelFallbackSection,
  "quota-refresher": QuotaRefresherSection,
  deployment: DeploymentStackSection,
  "backup-transfer": BackupTransferSection,
};

function scrollToTarget(targetId: string) {
  const el = document.getElementById(targetId);
  if (el && typeof el.scrollIntoView === "function") {
    el.scrollIntoView({ block: "start" });
  }
}

function SettingsContent({ initialSection }: { initialSection?: SettingsSectionId }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { settings } = useFactorySettings();
  const drafts = useOptionalSettingsDrafts();
  const [searchQuery, setSearchQuery] = useState("");
  const [pendingTargetId, setPendingTargetId] = useState<string | null>(null);
  const [hash, setHash] = useState<string | null>(null);

  const sectionParam = searchParams.get("section");
  const activeId = initialSection && !sectionParam
    ? initialSection
    : resolveSettingsSection(sectionParam, hash);

  useEffect(() => {
    function syncFromHash() {
      const rawHash = window.location.hash;
      if (!rawHash) return;
      setHash(rawHash);
      const targetId = rawHash.slice(1);
      const mapped = resolveSectionFromHash(rawHash);
      if (!searchParams.get("section") && mapped) {
        router.replace(settingsSectionHref(mapped, targetId), { scroll: false });
      }
      if (targetId) setPendingTargetId(targetId);
    }
    syncFromHash();
    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, [router, searchParams]);

  useEffect(() => {
    if (!pendingTargetId) return;
    const frame = requestAnimationFrame(() => {
      scrollToTarget(pendingTargetId);
      setPendingTargetId(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [activeId, pendingTargetId]);

  const ActivePanel = SECTION_PANELS[activeId];
  const lastSavedText = settings?.updated_at ? formatDate(settings.updated_at) : "not saved yet — using defaults";
  const dirtySections = drafts?.dirtySections ?? {
    general: false,
    orchestration: false,
    prompts: false,
    "host-defaults": false,
    connections: false,
    devices: false,
    providers: false,
    "model-fallback": false,
    "quota-refresher": false,
    deployment: false,
    "backup-transfer": false,
  };

  function handleSelect(id: SettingsSectionId, focusTargetId?: string) {
    if (focusTargetId) setPendingTargetId(focusTargetId);
    else setHash(null);
    if (id !== activeId) {
      router.replace(settingsSectionHref(id, focusTargetId), { scroll: false });
    } else if (focusTargetId) {
      scrollToTarget(focusTargetId);
    }
  }

  return (
    <div className="flex flex-col md:flex-row gap-5 lg:gap-6 items-start max-w-6xl">
      <SettingsSidebar
        activeId={activeId}
        searchQuery={searchQuery}
        lastSavedText={lastSavedText}
        dirtySections={dirtySections}
        onSearchChange={setSearchQuery}
        onSelect={handleSelect}
      />
      <div id="settings-panel" className="flex-1 min-w-0 w-full max-w-3xl">
        <ActivePanel />
      </div>
    </div>
  );
}

/** T3Code-style two-pane Factory Settings workspace (ADR 0145). */
export function SettingsView({ initialSection }: { initialSection?: SettingsSectionId } = {}) {
  return (
    <SettingsDraftsProvider>
      <SettingsContent initialSection={initialSection} />
    </SettingsDraftsProvider>
  );
}
