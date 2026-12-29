"use client";

import { useState } from "react";
import type { ModalAppRow, ModalAppsGroup } from "@dashboard/types";
import { ChevronRight, Loader2 } from "lucide-react";
import { useModalApps } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";

const button =
  "inline-flex items-center justify-center gap-2 px-3 py-1.5 sm:py-2 rounded-lg text-xs sm:text-sm font-semibold transition-colors disabled:opacity-50";
const quiet = `${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`;
const danger = `${button} bg-surface-card border border-error/40 text-error hover:bg-canvas`;

function slug(value: string): string {
  return value.replace(/[^A-Za-z0-9_-]/g, "-");
}

function GroupStatus({ group }: { group: ModalAppsGroup }) {
  return (
    <div className="space-y-1 text-xs text-muted">
      <p>
        Environment <span className="font-mono text-ink">{group.environment}</span> ·{" "}
        {group.refreshed_at ? (
          <>
            Last successful refresh <time dateTime={group.refreshed_at}>{formatDate(group.refreshed_at)}</time>
          </>
        ) : (
          "Not refreshed yet"
        )}
        {group.attempted_at && (
          <>
            {" "}
            · Latest attempt <time dateTime={group.attempted_at}>{formatDate(group.attempted_at)}</time>
          </>
        )}
      </p>
      {group.error && (
        <p role="alert" className="text-error break-words">
          {group.attempted_at
            ? `Last attempt ${formatDate(group.attempted_at)} failed: ${group.error}`
            : group.error}
        </p>
      )}
    </div>
  );
}

function AppRow({
  profile,
  app,
  selected,
  busy,
  onSelect,
  onStop,
}: {
  profile: string;
  app: ModalAppRow;
  selected: boolean;
  busy: boolean;
  onSelect: (profile: string, appId: string, checked: boolean) => void;
  onStop: (profile: string, appIds: string[]) => void;
}) {
  const id = `modal-app-${slug(profile)}-${slug(app.app_id)}`;
  return (
    <li className="py-3 first:pt-0 last:pb-0 space-y-1.5" data-modal-apps-row={app.app_id}>
      <div className="flex flex-col sm:flex-row sm:items-center gap-2">
        <label htmlFor={`${id}-select`} className="flex items-center gap-2 self-start">
          <input
            id={`${id}-select`}
            type="checkbox"
            className="h-4 w-4 accent-primary"
            checked={selected}
            disabled={busy}
            onChange={(event) => onSelect(profile, app.app_id, event.target.checked)}
          />
          <span className="sr-only">Select {app.name || app.app_id}</span>
        </label>
        <div className="min-w-0 sm:flex-1">
          <p className="text-sm font-semibold text-ink break-words">{app.name || app.app_id}</p>
          <p className="text-xs text-muted font-mono break-all">{app.app_id}</p>
        </div>
        <button
          type="button"
          id={`${id}-stop`}
          className={danger}
          disabled={busy}
          onClick={() => onStop(profile, [app.app_id])}
        >
          Stop App
        </button>
      </div>
      <p className="text-xs text-muted break-words">
        State <span className="text-ink">{app.state}</span> · Created{" "}
        {app.created_at ? (
          <time dateTime={app.created_at}>{formatDate(app.created_at)}</time>
        ) : (
          "Unknown"
        )}{" "}
        · Deployed{" "}
        {app.deployed_at ? (
          <time dateTime={app.deployed_at}>{formatDate(app.deployed_at)}</time>
        ) : (
          "Not deployed"
        )}{" "}
        · Functions <span className="text-ink">{app.functions_count}</span> · Servers{" "}
        <span className="text-ink">{app.servers_count}</span>
      </p>
      {app.error && (
        <p role="alert" className="text-xs text-error break-words">
          {app.error}
        </p>
      )}
    </li>
  );
}

function ProfileGroup({
  group,
  selectedIds,
  busy,
  stopping,
  onSelect,
  onSelectAll,
  onStop,
}: {
  group: ModalAppsGroup;
  selectedIds: readonly string[];
  busy: boolean;
  stopping: boolean;
  onSelect: (profile: string, appId: string, checked: boolean) => void;
  onSelectAll: (profile: string, appIds: string[], checked: boolean) => void;
  onStop: (profile: string, appIds: string[]) => void;
}) {
  const appIds = group.apps.map((app) => app.app_id);
  const validSelected = selectedIds.filter((id) => appIds.includes(id));
  const allSelected = appIds.length > 0 && appIds.every((id) => validSelected.includes(id));
  const selectedSet = new Set(validSelected);
  const stopSelected = () => onStop(group.profile, group.apps.filter((app) => selectedSet.has(app.app_id)).map((app) => app.app_id));
  return (
    <details
      className="group rounded-xl border border-hairline bg-canvas p-3 sm:p-4"
      data-modal-apps-profile={group.profile}
    >
      <summary className="flex flex-col sm:flex-row sm:items-center gap-1 sm:gap-2 cursor-pointer list-none">
        <span className="flex items-center gap-2 min-w-0">
          <ChevronRight
            aria-hidden="true"
            className="w-4 h-4 shrink-0 text-muted transition-transform group-open:rotate-90"
          />
          <span className="text-sm font-semibold text-ink font-mono break-all">{group.profile}</span>
        </span>
        <span className="text-xs text-muted pl-6 sm:pl-0">
          Environment <span className="font-mono text-ink">{group.environment}</span>
        </span>
        {group.available && (
          <span className="text-xs text-muted sm:ml-auto">
            {group.apps.length} live {group.apps.length === 1 ? "App" : "Apps"}
          </span>
        )}
      </summary>
      <div className="space-y-3 pt-3">
        <div className="flex flex-col sm:flex-row sm:items-start gap-2">
          <div className="min-w-0 sm:flex-1">
            <GroupStatus group={group} />
          </div>
          <button
            type="button"
            id={`modal-apps-stop-selected-${slug(group.profile)}`}
            className={danger}
            disabled={busy || validSelected.length === 0}
            onClick={stopSelected}
          >
            {stopping && <Loader2 className="w-4 h-4 animate-spin" />}
            Stop selected ({validSelected.length})
          </button>
        </div>
        {!group.available && !group.error && (
          <p className="text-xs sm:text-sm text-muted">
            Not refreshed yet. Use Refresh Modal Apps to list live Apps for this Profile.
          </p>
        )}
        {group.available && group.apps.length === 0 && (
          <p className="text-xs sm:text-sm text-muted">No live Apps in this Profile.</p>
        )}
        {group.apps.length > 0 && (
          <>
            <label className="flex items-center gap-2 text-xs text-muted">
              <input
                id={`modal-apps-select-all-${slug(group.profile)}`}
                type="checkbox"
                className="h-4 w-4 accent-primary"
                checked={allSelected}
                disabled={busy}
                onChange={(event) => onSelectAll(group.profile, appIds, event.target.checked)}
              />
              Select all live Apps in {group.profile}
            </label>
            <ul className="divide-y divide-hairline" aria-label={`Modal Apps in ${group.profile}`}>
              {group.apps.map((app) => (
                <AppRow
                  key={app.app_id}
                  profile={group.profile}
                  app={app}
                  selected={selectedSet.has(app.app_id)}
                  busy={busy}
                  onSelect={onSelect}
                  onStop={onStop}
                />
              ))}
            </ul>
          </>
        )}
      </div>
    </details>
  );
}

/** The live Modal Apps of the Modal section: explicit Refresh and per-App or selected Stop cleanup. */
export function ModalAppsCard() {
  const { groups, status, refreshing, stopping, refresh, stop } = useModalApps();
  const [selected, setSelected] = useState<Record<string, string[]>>({});
  const busy = refreshing || stopping !== null;

  function select(profile: string, appId: string, checked: boolean) {
    setSelected((current) => {
      const existing = current[profile] ?? [];
      const next = checked
        ? existing.includes(appId) ? existing : [...existing, appId]
        : existing.filter((id) => id !== appId);
      return { ...current, [profile]: next };
    });
  }

  function selectAll(profile: string, appIds: string[], checked: boolean) {
    setSelected((current) => ({ ...current, [profile]: checked ? [...appIds] : [] }));
  }

  async function stopApps(profile: string, appIds: string[]) {
    if (appIds.length === 0) return;
    const outcome = await stop(profile, appIds);
    if (outcome.ok) {
      const removed = new Set(outcome.results.filter((result) => result.ok).map((result) => result.app_id));
      setSelected((current) => ({
        ...current,
        [profile]: (current[profile] ?? []).filter((id) => !removed.has(id)),
      }));
    }
  }

  return (
    <section
      id="settings-modal-apps"
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
    >
      <div className="flex flex-col sm:flex-row sm:items-start gap-3">
        <div className="min-w-0 sm:flex-1">
          <h4 className="text-base font-semibold text-ink">Modal Apps</h4>
          <p className="text-xs sm:text-sm text-muted">
            Live Modal Apps across every Modal Profile. Opening this section does not contact Modal; use Refresh Modal
            Apps to list them once and Stop App to remove unused Apps from future Sandboxes listings.
          </p>
        </div>
        <button
          type="button"
          id="modal-apps-refresh"
          className={quiet}
          disabled={busy}
          onClick={() => void refresh()}
        >
          {refreshing && <Loader2 className="w-4 h-4 animate-spin" />}
          {refreshing ? "Refreshing Modal Apps…" : "Refresh Modal Apps"}
        </button>
      </div>
      {status === "idle" && (
        <p className="text-sm text-muted">
          Not refreshed yet. Use Refresh Modal Apps to list live Apps for every Modal Profile.
        </p>
      )}
      {status === "ready" && groups.length === 0 && (
        <p className="text-sm text-muted">No Modal Profiles configured.</p>
      )}
      {status === "ready" && groups.length > 0 && (
        <div className="space-y-3">
          {groups.map((group) => (
            <ProfileGroup
              key={group.profile}
              group={group}
              selectedIds={selected[group.profile] ?? []}
              busy={busy}
              stopping={stopping === group.profile}
              onSelect={select}
              onSelectAll={selectAll}
              onStop={(profile, appIds) => void stopApps(profile, appIds)}
            />
          ))}
        </div>
      )}
    </section>
  );
}
