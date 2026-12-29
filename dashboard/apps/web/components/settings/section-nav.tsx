import type { ReactNode } from "react";

export const GENERAL_SECTION_ID = "settings-general";
export const CONNECTIONS_SECTION_ID = "settings-connections";
export const MODAL_SECTION_ID = "settings-modal";
export const PROVIDERS_SECTION_ID = "settings-providers";
export const BACKUP_TRANSFER_SECTION_ID = "settings-backup-transfer";

/** Active section header and card container (ADR 0145). */
export function SettingsSection({
  id,
  title,
  groupLabel,
  description,
  headingLevel = 3,
  children,
}: {
  id: string;
  title: string;
  groupLabel?: string;
  description: string;
  /** Providers nests Provider pages with their own h2 headings, so its section heading is also h2. */
  headingLevel?: 2 | 3;
  children: ReactNode;
}) {
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="space-y-4 scroll-mt-4 min-w-0">
      <div className="space-y-1.5 border-b border-hairline pb-4">
        <div className="flex items-center justify-between gap-3">
          <Heading id={`${id}-title`} className="text-lg sm:text-xl font-bold tracking-tight text-ink">
            {title}
          </Heading>
          {groupLabel && (
            <span className="inline-flex items-center rounded-full bg-primary/12 px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider text-primary-active shrink-0">
              {groupLabel}
            </span>
          )}
        </div>
        <p className="text-xs sm:text-sm text-muted">{description}</p>
      </div>
      {children}
    </section>
  );
}
