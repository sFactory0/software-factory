"use client";

import {
  Activity,
  useEffect,
  useMemo,
  useState,
  type ComponentType,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useFactorySettings, useHostConfig } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";
import { BackupTransferSection } from "./backup-transfer-section";
import { ConnectionsSection } from "./connections-section";
import { DeploymentStackSection } from "./deployment-stack-section";
import { DevicesSection } from "./devices-section";
import { FactoryTestUserSection } from "./factory-test-user-section";
import { GeneralSettingsSection } from "./general-section";
import { HostDefaultsSection } from "./host-defaults-section";
import { OpenCodeSection } from "./opencode-section";
import { OrchestrationSection } from "./orchestration-section";
import { PromptsSection } from "./prompts-section";
import { ProvidersSection } from "./providers-section";
import { QuotaRefresherSection } from "./quota-refresher-section";
import {
  canonicalSettingsAnchor,
  findSettingsEntry,
  resolveSettingsLocation,
  searchSettings,
  settingsSectionHref,
  settingsSubTabParams,
  type SettingsPanelProps,
  type SettingsSectionId,
} from "./sections";
import { SettingsDraftsProvider, useOptionalSettingsDrafts } from "./settings-drafts";
import { SettingsSearchResults, type SettingsSearchControls } from "./settings-search-field";
import {
  focusSettingsSearch,
  isEditableElement,
  isSearchShortcut,
  searchKeyOutcome,
  settingsIndexExtras,
  settingsSearchOptionId,
  useOrchestrationSchemas,
} from "./settings-search";
import { SettingsSidebar } from "./settings-sidebar";

/** The Providers section reads its own `provider` parameter, so it takes no panel props. */
function ProvidersPanel() {
  return <ProvidersSection />;
}

const SECTION_PANELS: Record<SettingsSectionId, ComponentType<SettingsPanelProps>> = {
  general: GeneralSettingsSection,
  prompts: PromptsSection,
  orchestration: OrchestrationSection,
  opencode: OpenCodeSection,
  "host-defaults": HostDefaultsSection,
  "factory-test-user": FactoryTestUserSection,
  connections: ConnectionsSection,
  devices: DevicesSection,
  providers: ProvidersPanel,
  "quota-refresher": QuotaRefresherSection,
  deployment: DeploymentStackSection,
  "backup-transfer": BackupTransferSection,
};

/** Class that rings the card or field a search opened (globals.css). */
const ARRIVAL_CLASS = "settings-arrival";
const ARRIVAL_HIGHLIGHT_MS = 1600;
/** Frames to wait after a jump for the target to mount, which may take a sub-tab render or a schema load. */
const ARRIVAL_FRAME_BUDGET = 180;

/**
 * Brings a target to the middle of the viewport and rings it briefly. A control takes focus, so typing continues in it;
 * any other target releases the search box, so typing does not start a new search.
 */
function revealTarget(element: HTMLElement) {
  if (typeof element.scrollIntoView === "function") element.scrollIntoView({ block: "center" });
  element.classList.add(ARRIVAL_CLASS);
  window.setTimeout(() => element.classList.remove(ARRIVAL_CLASS), ARRIVAL_HIGHLIGHT_MS);
  if (element.matches("input, select, textarea, button")) {
    element.focus({ preventScroll: true });
    return;
  }
  const active = document.activeElement;
  if (active instanceof HTMLInputElement && active.getAttribute("role") === "combobox") active.blur();
}

function SettingsContent({ initialSection }: { initialSection?: SettingsSectionId }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { settings } = useFactorySettings();
  const hostConfig = useHostConfig();
  const drafts = useOptionalSettingsDrafts();
  const [searchQuery, setSearchQuery] = useState("");
  const [highlight, setHighlight] = useState(0);
  const [pendingTargetId, setPendingTargetId] = useState<string | null>(null);
  const [hash, setHash] = useState<string | null>(null);

  const searching = searchQuery.trim() !== "";
  const schemas = useOrchestrationSchemas(searching);
  const extras = useMemo(
    () => settingsIndexExtras({ hostItems: hostConfig.settings, schemas }),
    [hostConfig.settings, schemas],
  );
  const results = useMemo(() => searchSettings(searchQuery, extras), [searchQuery, extras]);
  const activeIndex = Math.min(highlight, Math.max(results.length - 1, 0));
  const subTabParams = useMemo(() => settingsSubTabParams(searchParams), [searchParams]);

  const sectionParam = searchParams.get("section");
  const schemaParam = searchParams.get("schema");
  const activeId = initialSection && !sectionParam && schemaParam === null
    ? initialSection
    : resolveSettingsLocation({ section: sectionParam, schema: schemaParam, hash }).sectionId;
  const ActivePanel = SECTION_PANELS[activeId];

  useEffect(() => {
    function syncFromHash() {
      const rawHash = window.location.hash;
      if (!rawHash) return;
      setHash(rawHash);
      const targetId = canonicalSettingsAnchor(rawHash);
      if (targetId) setPendingTargetId(targetId);
    }
    syncFromHash();
    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, []);

  // Rewrite legacy section/schema/schema-hash URLs to the current owner and real anchor without the obsolete `schema` parameter.
  useEffect(() => {
    const currentHash = window.location.hash || hash;
    const location = resolveSettingsLocation({
      section: searchParams.get("section"),
      schema: searchParams.get("schema"),
      hash: currentHash,
    });
    if (!location.rewrite) return;
    const params = settingsSubTabParams(searchParams);
    const nextHref = settingsSectionHref(
      location.sectionId,
      location.targetId ?? undefined,
      Object.keys(params).length > 0 ? params : undefined,
    );
    const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (current !== nextHref) router.replace(nextHref, { scroll: false });
  }, [hash, router, searchParams]);

  // Arrival: once the target is mounted, reveal it. A jump can land before its sub-tab renders, so retry for a few frames.
  useEffect(() => {
    if (!pendingTargetId) return;
    let frame = 0;
    let frames = 0;
    const arrive = () => {
      const element = document.getElementById(pendingTargetId);
      if (element) {
        revealTarget(element);
        setPendingTargetId(null);
        return;
      }
      frames += 1;
      if (frames >= ARRIVAL_FRAME_BUDGET) {
        setPendingTargetId(null);
        return;
      }
      frame = requestAnimationFrame(arrive);
    };
    frame = requestAnimationFrame(arrive);
    return () => cancelAnimationFrame(frame);
  }, [activeId, pendingTargetId]);

  // `/` and Cmd/Ctrl+K open the search, unless the user is typing in a field.
  useEffect(() => {
    function onShortcut(event: KeyboardEvent) {
      const target = event.target instanceof HTMLElement ? event.target : null;
      if (!isSearchShortcut(event) || isEditableElement(target)) return;
      event.preventDefault();
      focusSettingsSearch();
    }
    document.addEventListener("keydown", onShortcut);
    return () => document.removeEventListener("keydown", onShortcut);
  }, []);

  const lastSavedText = settings?.updated_at ? formatDate(settings.updated_at) : "not saved yet — using defaults";
  const dirtySections = drafts?.dirtySections ?? {
    general: false,
    prompts: false,
    orchestration: false,
    opencode: false,
    "host-defaults": false,
    "factory-test-user": false,
    connections: false,
    devices: false,
    providers: false,
    "quota-refresher": false,
    deployment: false,
    "backup-transfer": false,
  };

  /** Opens a section, or one of its entries: clears the search, applies the entry's sub-tab, and arrives at the entry. */
  function openSetting(id: SettingsSectionId, focusTargetId?: string) {
    setSearchQuery("");
    setHighlight(0);
    if (focusTargetId) setPendingTargetId(focusTargetId);
    else setHash(null);
    if (id !== activeId || focusTargetId) {
      const entry = focusTargetId ? findSettingsEntry(id, focusTargetId, extras) : undefined;
      router.replace(settingsSectionHref(id, focusTargetId, entry?.params), { scroll: false });
    }
  }

  /** Changes one sub-tab parameter of the active section, such as the schema tab or the sandbox type. */
  function setParam(name: string, value: string) {
    router.replace(settingsSectionHref(activeId, undefined, { ...subTabParams, [name]: value }), { scroll: false });
  }

  function handleSearchKeyDown(event: ReactKeyboardEvent<HTMLInputElement>) {
    const outcome = searchKeyOutcome(event.key, activeIndex, results.length);
    if (!outcome || (outcome.type === "clear" && !searching)) return;
    event.preventDefault();
    if (outcome.type === "move") {
      setHighlight(outcome.index);
      document.getElementById(settingsSearchOptionId(outcome.index))?.scrollIntoView?.({ block: "nearest" });
    } else if (outcome.type === "jump") {
      const result = results[outcome.index];
      if (result) openSetting(result.sectionId, result.entry?.targetId ?? result.entry?.id);
    } else {
      setSearchQuery("");
      setHighlight(0);
    }
  }

  const searchControls: SettingsSearchControls = {
    onKeyDown: handleSearchKeyDown,
    activeOptionId: searching && results.length > 0 ? settingsSearchOptionId(activeIndex) : undefined,
    resultsOpen: searching,
  };

  return (
    <div className="flex flex-col xl:flex-row gap-5 xl:gap-6 items-start max-w-6xl">
      <SettingsSidebar
        activeId={activeId}
        searchQuery={searchQuery}
        lastSavedText={lastSavedText}
        dirtySections={dirtySections}
        extras={extras}
        search={searchControls}
        onSearchChange={(value) => {
          setSearchQuery(value);
          setHighlight(0);
        }}
        onSelect={openSetting}
      />
      <div id="settings-panel" className="flex-1 min-w-0 w-full max-w-3xl">
        {searching && (
          <SettingsSearchResults
            query={searchQuery.trim()}
            results={results}
            activeIndex={activeIndex}
            onActivate={(index) => {
              const result = results[index];
              if (result) openSetting(result.sectionId, result.entry?.targetId ?? result.entry?.id);
            }}
            onHighlight={setHighlight}
            onClear={() => {
              setSearchQuery("");
              setHighlight(0);
            }}
          />
        )}
        {/* Hidden rather than unmounted while searching, so card-level inputs keep what was typed. */}
        <Activity mode={searching ? "hidden" : "visible"}>
          <ActivePanel params={subTabParams} setParam={setParam} />
        </Activity>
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
