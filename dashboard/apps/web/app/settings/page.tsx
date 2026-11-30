"use client";

import { useMemo, useState } from "react";
import {
  ApplyWritingModelResponseSchema,
  FactorySettingsViewSchema,
  type ApplyWritingModelResult,
} from "@dashboard/types";
import { Loader2, RefreshCw } from "lucide-react";
import { useDashboard } from "@/components/dashboard-provider";
import { extractApiError, formatDate } from "@/lib/format";

const STATUS_LABELS: Record<ApplyWritingModelResult["status"], string> = {
  applied: "Applied",
  unchanged: "Already set",
  skipped: "Skipped — model not usable there",
  no_t3: "No T3 Code",
  unreachable: "Unreachable",
};

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";

export default function SettingsPage() {
  const { factorySettings, setFactorySettings, repoCatalog, refreshGithubRepos, showToast } =
    useDashboard();
  const saved = factorySettings;
  // Unsaved edits overlay the saved record; clearing the draft returns the form to what is saved.
  const [draft, setDraft] = useState<{ writingModel?: string; defaultRepo?: string }>({});
  const writingModel = draft.writingModel ?? saved?.writing_model ?? "";
  const defaultRepo = draft.defaultRepo ?? saved?.default_repository ?? "";
  const setWritingModel = (value: string) => setDraft((d) => ({ ...d, writingModel: value }));
  const setDefaultRepo = (value: string) => setDraft((d) => ({ ...d, defaultRepo: value }));
  const [saving, setSaving] = useState(false);
  const [applying, setApplying] = useState(false);
  const [refreshingRepos, setRefreshingRepos] = useState(false);
  const [error, setError] = useState("");
  const [results, setResults] = useState<ApplyWritingModelResult[] | null>(null);

  const options = saved?.options ?? [];
  const selected = options.find((o) => o.id === writingModel);
  const dirty =
    !!saved &&
    (writingModel !== saved.writing_model || defaultRepo !== (saved.default_repository ?? ""));
  const repoChoices = useMemo(() => {
    const names = repoCatalog.repos.map((r) => r.full_name);
    if (defaultRepo && !names.includes(defaultRepo)) names.unshift(defaultRepo);
    return names;
  }, [repoCatalog.repos, defaultRepo]);

  async function save() {
    if (!saved || saving) return;
    setSaving(true);
    setError("");
    try {
      const res = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ writing_model: writingModel, default_repository: defaultRepo || null }),
      });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const next = FactorySettingsViewSchema.parse(await res.json());
      setFactorySettings(next);
      setDraft({});
      const option = next.options.find((o) => o.id === next.writing_model);
      showToast(
        option && !option.issues_ready
          ? `Saved. Scratchpad Issues cannot use ${option.label} yet: ${option.issues_detail}`
          : "Factory Settings saved.",
        option && !option.issues_ready ? "info" : "success",
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setError(msg);
      showToast(`Saving Factory Settings failed: ${msg}`, "error");
    } finally {
      setSaving(false);
    }
  }

  async function applyToRunning() {
    if (applying || dirty) return;
    setApplying(true);
    setError("");
    try {
      const res = await fetch("/api/settings/apply", { method: "POST" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const body = ApplyWritingModelResponseSchema.parse(await res.json());
      setResults(body.results);
      const applied = body.results.filter((r) => r.status === "applied").length;
      showToast(`Writing Model applied to ${applied} of ${body.results.length} running sandbox(es).`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setError(msg);
      showToast(`Apply failed: ${msg}`, "error");
    } finally {
      setApplying(false);
    }
  }

  async function refreshRepos() {
    setRefreshingRepos(true);
    try {
      await refreshGithubRepos();
    } catch (err) {
      showToast(String(err), "error");
    } finally {
      setRefreshingRepos(false);
    }
  }

  return (
    <div className="space-y-5 sm:space-y-6 max-w-3xl">
      <div className="space-y-1">
        <h2 className="text-xl sm:text-2xl font-bold tracking-tight text-ink">Factory Settings</h2>
        <p className="text-xs sm:text-sm text-muted">
          Shared by every operator. Last saved:{" "}
          <span id="settings-last-saved" className="text-ink">
            {saved?.updated_at ? formatDate(saved.updated_at) : "not saved yet — using defaults"}
          </span>
        </p>
      </div>

      {!saved ? (
        <div className="py-10 text-center text-sm text-muted">Loading settings…</div>
      ) : (
        <>
          <section
            id="settings-writing-model"
            className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4"
          >
            <div>
              <h3 className="text-base font-semibold text-ink">Writing Model</h3>
              <p className="text-xs sm:text-sm text-muted">
                One model, no fallback. It drafts Scratchpad Issues and is selected in T3 Code for
                source-control writing and text generation in newly launched sandboxes.
              </p>
            </div>
            <select
              id="settings-writing-model-select"
              aria-label="Writing Model"
              className={field}
              value={writingModel}
              onChange={(e) => setWritingModel(e.target.value)}
            >
              {options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </select>
            <ul className="space-y-1.5" aria-label="Provider readiness for Scratchpad Issues">
              {options.map((o) => (
                <li key={o.id} className="flex flex-wrap items-baseline gap-x-2 text-xs sm:text-sm">
                  <span
                    className={`inline-block px-2 py-0.5 rounded-full border text-[11px] ${
                      o.issues_ready
                        ? "bg-success/15 border-success/40 text-ink"
                        : "bg-error/10 border-error/30 text-error"
                    }`}
                  >
                    {o.issues_ready ? "Ready" : "Needs attention"}
                  </span>
                  <span className="text-ink">{o.label}</span>
                  <span className="text-muted break-words">{o.issues_detail}</span>
                </li>
              ))}
            </ul>
            {selected && !selected.issues_ready && (
              <p role="status" className="text-xs text-error">
                Scratchpad Issues will fail with this model until its credentials are ready. Sandboxes
                can still use it where the provider is signed in.
              </p>
            )}
            <p className="text-xs text-muted">
              Saving affects Scratchpad Issues immediately and every sandbox launched afterwards,
              including snapshot resumes. Running sandboxes keep their current T3 settings until you
              apply it below.
            </p>
          </section>

          <section
            id="settings-default-repository"
            className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4"
          >
            <div>
              <h3 className="text-base font-semibold text-ink">Default Repository</h3>
              <p className="text-xs sm:text-sm text-muted">
                Preselected in the Launch Sandbox form, the Builder, and new Issue Drafts. Choose
                another repository there at any time, or clear it here for no preselection.
              </p>
            </div>
            <div className="flex flex-col sm:flex-row gap-2">
              <select
                id="settings-default-repository-select"
                aria-label="Default Repository"
                className={field}
                value={defaultRepo}
                onChange={(e) => setDefaultRepo(e.target.value)}
              >
                <option value="">None — no preselection</option>
                {repoChoices.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
                disabled={refreshingRepos}
                onClick={() => void refreshRepos()}
              >
                <RefreshCw className={`w-3.5 h-3.5 ${refreshingRepos ? "animate-spin" : ""}`} />
                {refreshingRepos ? "Refreshing…" : "Refresh repositories"}
              </button>
            </div>
          </section>

          {error && (
            <div role="alert" className="p-3 rounded-lg bg-error/10 border border-error/30 text-xs text-error break-words">
              {error}
            </div>
          )}

          <div className="flex flex-col sm:flex-row gap-2.5">
            <button
              id="settings-save-btn"
              type="button"
              disabled={saving || !dirty}
              onClick={() => void save()}
              className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
            >
              {saving && <Loader2 className="w-4 h-4 animate-spin" />}
              {saving ? "Saving…" : "Save"}
            </button>
            <button
              id="settings-apply-btn"
              type="button"
              disabled={applying || dirty}
              title={dirty ? "Save your changes first" : undefined}
              onClick={() => void applyToRunning()}
              className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
            >
              {applying && <Loader2 className="w-4 h-4 animate-spin" />}
              {applying ? "Applying…" : "Apply to running sandboxes"}
            </button>
          </div>

          {results && (
            <section id="settings-apply-results" className="bg-surface-soft border border-hairline rounded-2xl p-4 space-y-2">
              <h3 className="text-sm font-semibold text-ink">Apply results</h3>
              {results.length === 0 ? (
                <p className="text-xs text-muted">No running sandboxes.</p>
              ) : (
                <ul className="space-y-1.5">
                  {results.map((r) => (
                    <li key={r.sandbox_id} className="text-xs sm:text-sm break-words">
                      <span className="font-mono text-ink">{r.name}</span>{" "}
                      <span className="font-medium text-ink">{STATUS_LABELS[r.status]}</span>
                      {r.message && <span className="text-muted"> — {r.message}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}
