"use client";

import { CONNECTION_PANELS, SETTINGS_CATEGORIES } from "@/lib/settings-navigation";
export const GENERAL_SECTION_ID = "settings-general";
export const CONNECTIONS_SECTION_ID = "settings-connections";
export const BACKUP_TRANSFER_SECTION_ID = "settings-backup-transfer";

export function SettingsSectionNav({ selected = GENERAL_SECTION_ID }: { selected?: string }) {
  const connection = CONNECTION_PANELS.some((p) => p.id === selected);
  function link(id: string, label: string, nested = false) {
    const active = id === selected || (id === CONNECTIONS_SECTION_ID && connection);
    return (
      <a
        key={id}
        href={`#${id}`}
        aria-current={id === selected ? "location" : undefined}
        className={`block rounded-lg px-3 py-2 text-sm transition-colors ${nested ? "ml-3 border-l border-hairline" : "font-semibold"} ${active ? "bg-primary/10 text-primary" : "text-muted hover:bg-surface-soft hover:text-ink"}`}
      >
        {label}
      </a>
    );
  }
  return (
    <nav aria-label="Factory Settings sections" className="md:sticky md:top-4 md:self-start">
      <label className="block space-y-2 md:hidden">
        <span className="text-xs font-semibold text-muted">Settings category</span>
        <select
          aria-label="Settings category"
          value={selected}
          onChange={(e) => {
            window.location.hash = e.target.value;
          }}
          className="w-full rounded-lg border border-hairline bg-surface-card px-3 py-3 text-ink"
        >
          {SETTINGS_CATEGORIES.map((p) =>
            p.id === CONNECTIONS_SECTION_ID ? (
              <optgroup key={p.id} label="Connections">
                {CONNECTION_PANELS.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </optgroup>
            ) : (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ),
          )}
        </select>
      </label>
      <div className="hidden md:block space-y-1">
        {SETTINGS_CATEGORIES.map((p) => (
          <div key={p.id}>
            {link(p.id, p.label)}
            {p.id === CONNECTIONS_SECTION_ID && CONNECTION_PANELS.map((c) => link(c.id, c.label, true))}
          </div>
        ))}
      </div>
    </nav>
  );
}

/** A section's heading and introduction; its cards follow as children. */
export function SettingsSection({
  id,
  title,
  description,
  children,
}: {
  id: string;
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="space-y-4 scroll-mt-4">
      <div className="space-y-1">
        <h3 id={`${id}-title`} className="text-lg sm:text-xl font-bold tracking-tight text-ink">
          {title}
        </h3>
        <p className="text-xs sm:text-sm text-muted">{description}</p>
      </div>
      {children}
    </section>
  );
}
