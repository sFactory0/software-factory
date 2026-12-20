"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import type {
  AdoptionPreview,
  CatalogFeature,
  ProjectDetection,
  ProjectFeature,
  ProjectProvisionResult,
  ProvisionReadiness,
} from "@dashboard/types";
import { AlertTriangle, CheckCircle2, FileCode2, Loader2, SearchCheck, Server, ShieldAlert } from "lucide-react";

const PROVISIONABLE_SET = new Set(["database", "object-storage", "auth"]);

function computeDependencyClosure(
  explicit: Set<string>,
  catalogById: Map<string, CatalogFeature>,
  adoptedSet: Set<string>,
): { selected: Set<string>; requiredBy: Map<string, string[]> } {
  const selected = new Set<string>();
  const requiredBy = new Map<string, string[]>();

  function visit(id: string, parent: string | null) {
    const meta = catalogById.get(id);
    if (!meta) return;
    if (parent !== null) {
      if (adoptedSet.has(id) && !explicit.has(id)) return;
      const list = requiredBy.get(id) ?? [];
      if (!list.includes(parent)) list.push(parent);
      requiredBy.set(id, list);
    }
    if (selected.has(id)) return;
    selected.add(id);
    for (const dep of meta.requires ?? []) {
      visit(dep, id);
    }
  }

  for (const id of explicit) visit(id, null);
  return { selected, requiredBy };
}

function parseEmails(raw: string): string[] {
  return raw
    .split(/[\s,;]+/)
    .map((item) => item.trim().toLowerCase())
    .filter(Boolean);
}

export function ProjectDetectionPanel({
  repo,
  adoptedFeatures,
  catalog,
  detection,
  detecting,
  preview,
  previewing,
  provisioning,
  provisionResult,
  provisionReadiness,
  error,
  onDetect,
  onPreview,
  onConfirmSelection,
  onConfirmAndProvision,
}: {
  repo: string;
  adoptedFeatures: ProjectFeature[];
  catalog: CatalogFeature[];
  detection: ProjectDetection | null;
  detecting: boolean;
  preview: AdoptionPreview | null;
  previewing: boolean;
  provisioning: boolean;
  provisionResult: ProjectProvisionResult | null;
  provisionReadiness: ProvisionReadiness;
  error: string | null;
  onDetect: () => void | Promise<unknown>;
  onPreview: (payload: { features: string[]; signup_emails: string[]; signup_open: boolean; detection: ProjectDetection | null }) => void | Promise<AdoptionPreview | null>;
  onConfirmSelection: (payload: {
    features: string[];
    signup_emails: string[];
    signup_open: boolean;
    detection: ProjectDetection | null;
    expected_sha256: string;
  }) => void | Promise<unknown>;
  onConfirmAndProvision: (payload: {
    features: string[];
    signup_emails: string[];
    signup_open: boolean;
    detection: ProjectDetection | null;
    expected_sha256: string;
  }) => void | Promise<unknown>;
}) {
  const [explicitSelection, setExplicitSelection] = useState<Set<string>>(() => new Set());
  const [emailsInput, setEmailsInput] = useState("");
  const [signupMode, setSignupMode] = useState<"open" | "closed">("open");
  const [lastSeededKey, setLastSeededKey] = useState<string>("");

  const adoptedSet = useMemo(() => new Set(adoptedFeatures.map((f) => f.id)), [adoptedFeatures]);
  const effectiveCatalog = useMemo(
    () => (detection?.feature_catalog?.length ? detection.feature_catalog : catalog),
    [catalog, detection],
  );
  const catalogById = useMemo(
    () => new Map(effectiveCatalog.map((item) => [item.id, item])),
    [effectiveCatalog],
  );
  const detectedById = useMemo(
    () => new Map((detection?.services ?? []).map((svc) => [svc.feature, svc])),
    [detection],
  );

  // Seed initial feature selection from un-adopted detected services when a fresh scan completes.
  const scanKey = detection ? `${repo}:${detection.commit ?? ""}` : "";
  if (scanKey && scanKey !== lastSeededKey) {
    setLastSeededKey(scanKey);
    const initial = new Set(
      (detection?.services ?? []).filter((svc) => !svc.adopted).map((svc) => svc.feature),
    );
    setExplicitSelection(initial);
  }

  const { selected, requiredBy } = useMemo(
    () => computeDependencyClosure(explicitSelection, catalogById, adoptedSet),
    [explicitSelection, catalogById, adoptedSet],
  );

  const selectedList = useMemo(
    () => effectiveCatalog.map((f) => f.id).filter((id) => selected.has(id)),
    [effectiveCatalog, selected],
  );
  const emails = useMemo(() => parseEmails(emailsInput), [emailsInput]);
  const includesAuth = selected.has("auth");
  const includesProvisionable = selectedList.some((id) => PROVISIONABLE_SET.has(id));
  const signupOpen = signupMode === "open";
  const canConfirmSelection =
    selectedList.length > 0 && (!includesAuth || signupOpen || emails.length > 0);
  const previewMatchesSelection = Boolean(
    preview &&
      preview.all_features.length === selectedList.length &&
      preview.all_features.every((f, idx) => f === selectedList[idx]) &&
      preview.signup_open === (includesAuth ? signupOpen : true) &&
      JSON.stringify(preview.signup_emails) ===
        JSON.stringify(includesAuth && !signupOpen ? emails : []),
  );

  function toggleFeature(id: string) {
    setExplicitSelection((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <section className="rounded-2xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
        <div>
          <h3 className="text-sm font-semibold text-ink">Steps 2–5 — Detect, compare, confirm &amp; provision</h3>
          <p className="text-xs text-muted">
            Scans the default branch read-only, shows evidenced libraries and importing files, and requires explicit per-feature confirmation before Factory Host provisioning.
          </p>
        </div>
        <button
          type="button"
          disabled={detecting}
          onClick={() => void onDetect()}
          className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg bg-primary hover:bg-primary-active text-on-primary text-xs font-semibold disabled:opacity-45 self-start sm:self-auto"
        >
          {detecting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <SearchCheck className="w-3.5 h-3.5" />}
          <span>{detecting ? "Scanning default branch…" : detection ? "Re-scan default branch" : "Detect features"}</span>
        </button>
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-error/40 bg-error/10 px-3.5 py-2.5 text-xs text-error">
          {error}
        </div>
      )}

      {detection && (
        <div className="rounded-xl border border-hairline bg-canvas p-3.5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-mono font-semibold text-ink">
              {detection.repository} @ {detection.default_branch ?? "default"}{" "}
              {detection.commit ? detection.commit.slice(0, 12) : ""}
            </span>
            <span className="text-muted">Read-only default branch scan</span>
          </div>

          <div className="space-y-1.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-muted">
              Detected services (evidenced by imported client libraries)
            </div>
            {detection.services.length === 0 ? (
              <p className="text-xs text-muted">
                No recognized database, auth, or object-storage client imports were found in non-test source. You can still choose features manually below.
              </p>
            ) : (
              <ul className="space-y-2">
                {detection.services.map((svc) => (
                  <li key={svc.feature} className="rounded-lg border border-hairline bg-surface-soft p-2.5 text-xs space-y-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-ink">{svc.feature}</span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                          svc.adopted ? "bg-success/15 text-success" : "bg-primary/15 text-primary-active"
                        }`}
                      >
                        {svc.adopted ? "already adopted" : "detected · not adopted"}
                      </span>
                    </div>
                    <div className="text-muted">
                      Libraries: <span className="font-mono text-ink">{svc.libraries.join(", ")}</span>
                    </div>
                    <div className="text-muted flex items-start gap-1.5">
                      <FileCode2 className="w-3.5 h-3.5 mt-0.5 flex-shrink-0" />
                      <span className="font-mono break-all">{svc.files.join(", ")}</span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {detection.unrecognized_libraries.length > 0 && (
            <div className="space-y-1">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-warning">
                Unrecognized libraries (classify before confirming)
              </div>
              <ul className="space-y-1 text-xs">
                {detection.unrecognized_libraries.map((lib) => (
                  <li key={lib.library} className="rounded-lg border border-warning/30 bg-warning/5 px-2.5 py-1.5">
                    <span className="font-mono font-semibold text-ink">{lib.library}</span>
                    {lib.suggested_feature ? (
                      <span className="text-muted"> (looks like {lib.suggested_feature})</span>
                    ) : null}
                    <span className="text-muted font-mono"> — {lib.files.join(", ")}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {(detection.stale.length > 0 || detection.behind.length > 0 || detection.legacy_entries.length > 0) && (
            <div className="rounded-lg border border-warning/30 bg-warning/5 p-2.5 text-xs space-y-1 text-body">
              {detection.behind.length > 0 && (
                <div>
                  Behind registry:{" "}
                  <span className="font-mono">
                    {detection.behind.map((b) => `${b.feature} (${b.recorded} -> ${b.latest})`).join(", ")}
                  </span>
                </div>
              )}
              {detection.stale.length > 0 && (
                <div>
                  Stale entries (no code evidence):{" "}
                  <span className="font-mono">{detection.stale.map((s) => s.feature).join(", ")}</span>
                </div>
              )}
              {detection.legacy_entries.length > 0 && (
                <div>Legacy `app-template` entry present; run `modal-sandbox projects migrate-manifests` when ready.</div>
              )}
            </div>
          )}
        </div>
      )}

      {effectiveCatalog.length > 0 && (
        <div className="space-y-3">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-muted">
            Confirm features to adopt
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            {effectiveCatalog.map((feat) => {
              const detected = detectedById.get(feat.id);
              const adopted = adoptedSet.has(feat.id);
              const forcedBy = requiredBy.get(feat.id) ?? [];
              const checked = selected.has(feat.id);
              const lockedDependency = forcedBy.length > 0 && !explicitSelection.has(feat.id);

              return (
                <label
                  key={feat.id}
                  className={`flex items-start gap-2.5 rounded-xl border p-3 text-xs cursor-pointer transition-colors ${
                    checked
                      ? "border-primary/50 bg-primary/10"
                      : "border-hairline bg-canvas hover:bg-surface-card/60"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={lockedDependency}
                    onChange={() => toggleFeature(feat.id)}
                    aria-label={`Select feature ${feat.id}`}
                    className="mt-0.5 rounded border-hairline text-primary focus:ring-0"
                  />
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono font-semibold text-ink">{feat.id}</span>
                      <span className="font-mono text-[11px] text-muted">v{feat.version}</span>
                      {detected && (
                        <span className="px-1.5 py-0.5 rounded bg-primary/15 text-primary-active text-[10px] font-semibold">
                          detected
                        </span>
                      )}
                      {adopted && (
                        <span className="px-1.5 py-0.5 rounded bg-success/15 text-success text-[10px] font-semibold">
                          adopted
                        </span>
                      )}
                      {!feat.detectable && !feat.provisionable && (
                        <span className="px-1.5 py-0.5 rounded bg-surface-card text-muted text-[10px]">
                          operator choice
                        </span>
                      )}
                      {!feat.verifiable && (
                        <span className="px-1.5 py-0.5 rounded bg-surface-card text-muted text-[10px]">
                          no package
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-muted">
                      {feat.package ? <span className="font-mono">{feat.package}</span> : "Non-package capability"}
                      {feat.requires.length > 0 ? ` · requires ${feat.requires.join(", ")}` : ""}
                    </div>
                    {forcedBy.length > 0 && (
                      <div className="text-[11px] text-primary-active">
                        Included automatically as a dependency of {forcedBy.join(", ")}
                      </div>
                    )}
                  </div>
                </label>
              );
            })}
          </div>

          {includesAuth && (
            <fieldset className="rounded-xl border border-hairline bg-canvas p-3 text-xs space-y-2">
              <legend className="px-1 font-semibold text-ink">Staging sign-up for auth</legend>
              <label className="flex items-start gap-2">
                <input
                  type="radio"
                  name="signup-mode"
                  checked={signupMode === "open"}
                  onChange={() => setSignupMode("open")}
                  className="mt-0.5"
                />
                <span>
                  <span className="font-medium text-ink">Open to any email</span>
                  <span className="block text-[11px] text-muted">
                    The default (ADR 0178). Anyone with the staging URL can create an account.
                  </span>
                </span>
              </label>
              <label className="flex items-start gap-2">
                <input
                  type="radio"
                  name="signup-mode"
                  checked={signupMode === "closed"}
                  onChange={() => setSignupMode("closed")}
                  className="mt-0.5"
                />
                <span>
                  <span className="font-medium text-ink">Closed to an allowlist</span>
                  <span className="block text-[11px] text-muted">
                    Only the addresses below can create an account.
                  </span>
                </span>
              </label>
              {signupMode === "closed" && (
                <input
                  type="text"
                  value={emailsInput}
                  onChange={(e) => setEmailsInput(e.target.value)}
                  placeholder="owner@example.com, teammate@example.com"
                  aria-label="Auth signup allowlist emails"
                  className="w-full rounded-lg border border-hairline bg-surface-soft px-3 py-2 font-mono text-base sm:text-xs text-ink placeholder:text-muted-soft focus:outline-none focus:border-primary"
                />
              )}
              <span className="block text-[11px] text-muted">
                The choice is written to encrypted staging.env on the Factory Host; values are never shown.
              </span>
            </fieldset>
          )}

          {selectedList.length > 0 && !includesAuth && !adoptedSet.has("auth") && (
            <div className="rounded-xl border border-warning/40 bg-warning/10 p-3 text-xs text-ink flex items-start gap-2">
              <ShieldAlert className="w-4 h-4 text-warning flex-shrink-0 mt-0.5" />
              <span>
                No <code className="font-mono">auth</code> feature is selected: this project&apos;s Staging Environment will be publicly reachable.
              </span>
            </div>
          )}

          {includesProvisionable && !provisionReadiness.ready && (
            <div className="rounded-xl border border-warning/40 bg-warning/10 p-3 text-xs text-ink flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 text-warning flex-shrink-0 mt-0.5" />
              <div>
                Host provisioning requires{" "}
                <span className="font-mono font-semibold">{provisionReadiness.missing.join(", ")}</span>{" "}
                in{" "}
                <Link href="/settings?section=connections" className="underline font-medium text-primary-active">
                  Factory Settings → Connections
                </Link>
                . You can still confirm the selection for this page session and provision from the Factory Host or CLI later.
              </div>
            </div>
          )}

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={!canConfirmSelection || previewing}
              onClick={() =>
                void onPreview({
                  features: selectedList,
                  signup_emails: includesAuth && !signupOpen ? emails : [],
                  signup_open: includesAuth ? signupOpen : true,
                  detection,
                })
              }
              className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg border border-hairline bg-canvas hover:bg-surface-card text-xs font-semibold text-ink disabled:opacity-45 disabled:cursor-not-allowed"
            >
              {previewing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
              <span>Review confirmation</span>
            </button>
          </div>
        </div>
      )}

      {preview && previewMatchesSelection && (
        <div className="rounded-xl border border-primary/40 bg-canvas p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-primary-active">
              Confirm exact adoption text before provisioning
            </h4>
            <span className="font-mono text-[11px] text-muted" title={`SHA-256: ${preview.sha256}`}>
              sha256: {preview.sha256.slice(0, 12)}…
            </span>
          </div>

          <pre className="rounded-lg border border-hairline bg-surface-soft p-3 text-xs font-mono text-ink whitespace-pre-wrap break-words overflow-x-auto">
            {preview.exact_text}
          </pre>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={provisioning}
              onClick={() =>
                void onConfirmSelection({
                  features: preview.all_features,
                  signup_emails: preview.signup_emails,
                  signup_open: preview.signup_open,
                  detection,
                  expected_sha256: preview.sha256,
                })
              }
              className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg border border-hairline bg-surface-soft hover:bg-surface-card text-xs font-semibold text-ink disabled:opacity-45"
            >
              <span>Confirm selection</span>
            </button>

            {preview.provisionable_features.length > 0 && (
              <button
                type="button"
                disabled={provisioning || !provisionReadiness.ready}
                onClick={() =>
                  void onConfirmAndProvision({
                    features: preview.all_features,
                    signup_emails: preview.signup_emails,
                    signup_open: preview.signup_open,
                    detection,
                    expected_sha256: preview.sha256,
                  })
                }
                className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-primary hover:bg-primary-active text-on-primary text-xs font-semibold disabled:opacity-45 disabled:cursor-not-allowed"
              >
                {provisioning ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Server className="w-3.5 h-3.5" />}
                <span>{provisioning ? "Provisioning on Factory Host…" : "Confirm & Provision on Factory Host"}</span>
              </button>
            )}
          </div>
        </div>
      )}

      {provisionResult && (
        <div className="rounded-xl border border-success/40 bg-success/10 p-3.5 text-xs space-y-2">
          <div className="font-semibold text-ink flex items-center gap-1.5">
            <CheckCircle2 className="w-4 h-4 text-success flex-shrink-0" />
            <span>Host provisioning complete for {provisionResult.resource_plane_project}</span>
          </div>
          {provisionResult.resources.length > 0 && (
            <ul className="space-y-1 font-mono text-body">
              {provisionResult.resources.map((res) => (
                <li key={`${res.feature}-${res.name}`}>
                  {res.kind} {res.name}: {res.created ? "created" : "already existed"}
                </li>
              ))}
            </ul>
          )}
          <div className="text-muted">
            {provisionResult.wrote_staging_env
              ? `Updated staging.env keys: ${[...provisionResult.added_keys, ...provisionResult.replaced_keys].join(", ") || "updated"}`
              : "staging.env already up to date (values are never shown)."}
          </div>
        </div>
      )}
    </section>
  );
}
