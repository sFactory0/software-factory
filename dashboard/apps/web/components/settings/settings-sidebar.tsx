"use client";

import type { ComponentType } from "react";
import {
  Archive,
  Code2,
  FileText,
  Gauge,
  KeyRound,
  Link2,
  MonitorSmartphone,
  Rocket,
  SlidersHorizontal,
  Terminal,
  UserRound,
} from "lucide-react";
import {
  SETTINGS_GROUPS,
  SETTINGS_SECTIONS,
  filterSettingsSections,
  settingsGroupLabel,
  type SettingsIndexExtras,
  type SettingsSectionId,
} from "./sections";
import { SettingsSearchField, type SettingsSearchControls } from "./settings-search-field";

const SECTION_ICONS: Record<SettingsSectionId, ComponentType<{ className?: string }>> = {
  general: SlidersHorizontal,
  prompts: FileText,
  orchestration: Terminal,
  opencode: Code2,
  "host-defaults": Terminal,
  "factory-test-user": UserRound,
  connections: Link2,
  devices: MonitorSmartphone,
  providers: KeyRound,
  "quota-refresher": Gauge,
  deployment: Rocket,
  "backup-transfer": Archive,
};

export interface SettingsSidebarProps {
  activeId: SettingsSectionId;
  searchQuery: string;
  lastSavedText: string;
  dirtySections: Record<SettingsSectionId, boolean>;
  onSearchChange: (value: string) => void;
  onSelect: (id: SettingsSectionId, focusTargetId?: string) => void;
  /** Runtime search entries (Orchestration Spec sections and fields, Host Defaults items) matched alongside the registry. */
  extras?: SettingsIndexExtras;
  /** Keyboard handling and the highlighted result, shared with the results list in the settings panel. */
  search?: SettingsSearchControls;
}

/** T3Code-style grouped settings navigation sidebar with client-side search and mobile switcher (ADR 0145). */
export function SettingsSidebar({
  activeId,
  searchQuery,
  lastSavedText,
  dirtySections,
  onSearchChange,
  onSelect,
  extras,
  search,
}: SettingsSidebarProps) {
  const filtered = filterSettingsSections(searchQuery, extras);
  const hasSearch = searchQuery.trim() !== "";

  return (
    <>
      {/*
        Compact header and section selector below xl (< 1280px). They are direct children of the settings layout,
        so the selector stays pinned under the Factory Dashboard header while a long section scrolls.
      */}
      <div className="xl:hidden w-full bg-surface-soft border border-hairline rounded-2xl p-4 space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-base font-bold tracking-tight text-ink">Factory Settings</h2>
          <span className="text-xs text-muted">
            Last saved: <span className="text-ink">{lastSavedText}</span>
          </span>
        </div>
        <SettingsSearchField
          id="settings-mobile-search"
          value={searchQuery}
          onChange={onSearchChange}
          controls={search}
        />
      </div>
      <div className="xl:hidden sticky top-[var(--shell-header-h,4.5rem)] z-20 w-full bg-canvas/95 backdrop-blur">
        <select
          id="settings-mobile-section"
          aria-label="Settings section"
          value={activeId}
          onChange={(e) => onSelect(e.target.value as SettingsSectionId)}
          className="w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 text-base font-medium text-ink focus:outline-none"
        >
          {SETTINGS_GROUPS.map((group) => (
            <optgroup key={group.id} label={group.label}>
              {SETTINGS_SECTIONS
                .filter((section) => section.group === group.id)
                .map((section) => (
                  <option key={section.id} value={section.id}>
                    {group.label} · {section.label}
                    {dirtySections[section.id] ? " (unsaved)" : ""}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
      </div>

      {/* Desktop left settings sidebar (>= 1280px), pinned under the header and scrollable on short screens */}
      <aside
        aria-label="Factory Settings navigation"
        className="hidden xl:flex xl:flex-col xl:w-64 shrink-0 bg-surface-soft border border-hairline rounded-2xl p-4 shadow-sm space-y-4 xl:sticky xl:top-[var(--shell-header-h,4.5rem)] xl:max-h-[calc(100vh_-_var(--shell-header-h,4.5rem)_-_2rem)] xl:overflow-y-auto"
      >
        <div className="space-y-0.5">
          <h2 className="text-lg font-bold tracking-tight text-ink">Factory Settings</h2>
          <p className="text-xs text-muted">
            Shared · Last saved:{" "}
            <span id="settings-last-saved" className="text-ink">
              {lastSavedText}
            </span>
          </p>
        </div>

        <SettingsSearchField id="settings-search" value={searchQuery} onChange={onSearchChange} controls={search} />

        <nav aria-label="Factory Settings sections" className="space-y-4">
          {SETTINGS_GROUPS.map((group) => {
            const items = filtered.filter(({ section }) => section.group === group.id);
            if (items.length === 0) return null;
            return (
              <div key={group.id} className="space-y-1">
                <div className="px-2.5 text-[11px] font-semibold uppercase tracking-wider text-muted-soft">
                  {group.label}
                </div>
                <div className="space-y-0.5">
                  {items.map(({ section, matchingEntries }) => {
                    const Icon = SECTION_ICONS[section.id];
                    const active = section.id === activeId;
                    const dirty = dirtySections[section.id];
                    return (
                      <div key={section.id} className="space-y-0.5">
                        <button
                          id={`settings-nav-${section.id}`}
                          type="button"
                          aria-current={active ? "page" : undefined}
                          onClick={() => onSelect(section.id)}
                          className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg text-sm transition-colors text-left border ${
                            active
                              ? "bg-canvas border-hairline text-ink font-semibold shadow-2xs"
                              : "border-transparent text-body hover:text-ink hover:bg-surface-card/70 font-medium"
                          }`}
                        >
                          <span className="flex items-center gap-2.5 min-w-0">
                            <Icon
                              className={`w-4 h-4 shrink-0 ${
                                active ? "text-primary" : "text-muted"
                              }`}
                            />
                            <span className="truncate">{section.label}</span>
                          </span>
                          {dirty && (
                            <span
                              data-unsaved-section={section.id}
                              aria-label="Unsaved changes"
                              title="Unsaved changes"
                              className="w-2 h-2 rounded-full bg-primary shrink-0"
                            />
                          )}
                        </button>
                        {hasSearch && matchingEntries.length > 0 && (
                          <ul className="pl-7 space-y-0.5" aria-label={`Matching settings in ${section.label}`}>
                            {matchingEntries.map((entry) => (
                              <li key={entry.id}>
                                <button
                                  type="button"
                                  onClick={() => onSelect(section.id, entry.targetId ?? entry.id)}
                                  className="w-full text-left px-2 py-1 rounded-md text-xs text-muted hover:text-ink hover:bg-surface-card/60 truncate"
                                  title={`${settingsGroupLabel(section.group)} → ${section.label} → ${entry.label}`}
                                >
                                  {entry.label}
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}

          {filtered.length === 0 && (
            <div className="px-2.5 py-3 space-y-2 text-xs text-muted">
              <p>No settings match &ldquo;{searchQuery.trim()}&rdquo;.</p>
              <button
                type="button"
                onClick={() => onSearchChange("")}
                className="text-primary-active hover:underline font-medium"
              >
                Clear search
              </button>
            </div>
          )}
        </nav>
      </aside>
    </>
  );
}
