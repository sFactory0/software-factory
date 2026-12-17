"use client";

import type { KeyboardEvent } from "react";
import { Search, X } from "lucide-react";
import type { SettingsSearchResult } from "./sections";
import { SETTINGS_RESULTS_ID, settingsSearchOptionId } from "./settings-search";

export interface SettingsSearchControls {
  /** Arrow, Enter, and Escape handling, owned by the settings view that also renders the results. */
  onKeyDown: (event: KeyboardEvent<HTMLInputElement>) => void;
  /** The highlighted result's option id, for `aria-activedescendant`. */
  activeOptionId?: string;
  /** Whether the results list is showing. */
  resultsOpen: boolean;
}

/** The Settings search box, used by the desktop sidebar and the mobile section picker (ADR 0145 amendment). */
export function SettingsSearchField({
  id,
  value,
  onChange,
  controls,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  controls?: SettingsSearchControls;
}) {
  return (
    <div className="relative">
      <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-muted-soft pointer-events-none" />
      <input
        id={id}
        type="text"
        role="combobox"
        aria-label="Search settings"
        aria-autocomplete="list"
        aria-expanded={controls?.resultsOpen ?? false}
        aria-controls={controls?.resultsOpen ? SETTINGS_RESULTS_ID : undefined}
        aria-activedescendant={controls?.activeOptionId}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={controls?.onKeyDown}
        placeholder="Search settings…"
        autoComplete="off"
        spellCheck={false}
        className="w-full bg-canvas border border-hairline focus:border-primary rounded-lg pl-8 pr-7 py-2 text-sm text-ink placeholder:text-muted-soft focus:outline-none"
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear settings search"
          className="absolute right-2 top-1/2 -translate-y-1/2 text-muted hover:text-ink p-0.5"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      )}
    </div>
  );
}

/** Cross-section results shown in the settings panel while a query is active; the active section stays mounted behind it. */
export function SettingsSearchResults({
  query,
  results,
  activeIndex,
  onActivate,
  onHighlight,
  onClear,
}: {
  query: string;
  results: readonly SettingsSearchResult[];
  activeIndex: number;
  onActivate: (index: number) => void;
  onHighlight: (index: number) => void;
  onClear: () => void;
}) {
  if (results.length === 0) {
    return (
      <div className="bg-surface-soft border border-hairline rounded-2xl p-5 space-y-3 text-sm">
        <p role="status" className="text-body">
          No settings match &ldquo;{query}&rdquo;.
        </p>
        <button type="button" onClick={onClear} className="text-primary-active hover:underline font-medium">
          Clear search
        </button>
      </div>
    );
  }
  return (
    <section aria-label="Settings search results" className="space-y-3">
      <p role="status" className="text-xs text-muted">
        {results.length} {results.length === 1 ? "match" : "matches"} for &ldquo;{query}&rdquo;. Use the arrow keys to
        choose, Enter to open, and Esc to clear.
      </p>
      <div id={SETTINGS_RESULTS_ID} role="listbox" aria-label="Matching settings" className="space-y-1.5">
        {results.map((result, index) => {
          const active = index === activeIndex;
          return (
            <div
              key={`${result.sectionId}:${result.entry?.id ?? ""}`}
              id={settingsSearchOptionId(index)}
              role="option"
              aria-selected={active}
              onMouseEnter={() => onHighlight(index)}
              onClick={() => onActivate(index)}
              className={`cursor-pointer rounded-xl border px-4 py-3 space-y-1 transition-colors ${
                active ? "bg-canvas border-primary/60 shadow-2xs" : "bg-surface-soft border-hairline hover:bg-canvas"
              }`}
            >
              <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-soft">
                {result.groupLabel} → {result.sectionLabel}
              </p>
              <p className="text-sm font-semibold text-ink">{result.entry?.label ?? result.sectionLabel}</p>
              <p className="text-xs text-muted">{result.entry?.description ?? result.sectionDescription}</p>
            </div>
          );
        })}
      </div>
    </section>
  );
}
