"use client";

import { useContext, useEffect, useMemo, useState } from "react";
import type { WritingModelOption } from "@dashboard/types";
import { Loader2, RefreshCw } from "lucide-react";
import { BlockedNotice } from "@/components/blocked-notice";
import { DashboardContext, useFactorySettings } from "@/hooks/use-dashboard";
import {
  applyAgentConfig,
  canonicalEqual,
  fetchAgentConfig,
  fetchAgentConfigSchema,
  isStaleWritingCatalogError,
  nextEffortForModel,
  resetAgentConfigSection,
  saveGeneralAgentConfig,
  writingCatalogEntries,
  type AgentConfigApplyResult,
  type AgentConfigResponse,
  type SectionSchema,
  type WritingCatalogEntry,
} from "@/lib/agent-config";
import { ApplyResultsList } from "./settings-controls";
import { GENERAL_SECTION_ID, SettingsSection } from "./section-nav";
import { settingsSectionMeta } from "./sections";
import {
  mergeOrchestrationServer,
  useOptionalSettingsDrafts,
  type GeneralDraft,
  type OrchestrationDraftState,
} from "./settings-drafts";
import { WritingCatalogTable } from "./writing-catalog-table";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
/** One Reset clears every model catalog delta and the interim Builder catalog record; the backend resets `models` as one record. */
const MODEL_RESET_MESSAGE =
  "Reset the model catalogs to the Built-in Default? This clears every Writing Model override, custom entry and hide, and any Builder catalog customization.";

function ModelAndEffortPair({
  modelIdPrefix,
  modelLabel,
  effortLabel,
  modelValue,
  effortValue,
  options,
  selectedOption,
  onModelChange,
  onEffortChange,
}: {
  modelIdPrefix: string;
  modelLabel: string;
  effortLabel: string;
  modelValue: string;
  effortValue: string;
  options: WritingModelOption[];
  selectedOption: WritingModelOption | undefined;
  onModelChange: (nextModelId: string) => void;
  onEffortChange: (nextEffort: string) => void;
}) {
  const efforts = selectedOption?.thought_levels ?? [];

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <label className="block space-y-1.5">
        <span className="text-xs font-medium text-muted">Model</span>
        <select
          id={`${modelIdPrefix}-model-select`}
          aria-label={modelLabel}
          className={field}
          value={modelValue}
          onChange={(e) => onModelChange(e.target.value)}
        >
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {o.label}
            </option>
          ))}
        </select>
      </label>
      <label className="block space-y-1.5">
        <span className="text-xs font-medium text-muted">Thinking Effort</span>
        <select
          id={`${modelIdPrefix}-effort-select`}
          aria-label={effortLabel}
          className={field}
          value={effortValue}
          disabled={!selectedOption || efforts.length === 0}
          onChange={(e) => onEffortChange(e.target.value)}
        >
          {efforts.length === 0 ? (
            <option value={effortValue || ""}>{effortValue || "Select a model first"}</option>
          ) : (
            efforts.map((level) => (
              <option key={level.id} value={level.id}>
                {level.label}
              </option>
            ))
          )}
        </select>
      </label>
    </div>
  );
}

/** General Factory Settings: Writing Model + catalog, Default Repository, and live apply (ADR 0145, ADR 0155, ADR 0235). */
export function GeneralSettingsSection() {
  const dashboard = useContext(DashboardContext);
  const settings = useFactorySettings();
  const drafts = useOptionalSettingsDrafts();
  const saved = settings.settings;
  const repoCatalog = settings.catalog;

  const [config, setConfig] = useState<AgentConfigResponse | null>(null);
  const [schemas, setSchemas] = useState<SectionSchema[]>([]);
  const [localDraft, setLocalDraft] = useState<GeneralDraft>({});
  const [localSpecWritingModel, setLocalSpecWritingModel] = useState<string | null>(null);
  const [localSpecWritingEffort, setLocalSpecWritingEffort] = useState<string | null>(null);
  const [localOrchestration, setLocalOrchestration] = useState<OrchestrationDraftState>({
    draft: null,
    baseline: null,
    writingBase: null,
  });
  const [localResults, setLocalResults] = useState<AgentConfigApplyResult[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState("");

  function applyGeneralSnapshot(body: AgentConfigResponse, replaceSections: string[] = []) {
    setConfig(body);
    setLocalOrchestration((prev) =>
      mergeOrchestrationServer(prev, body.document, replaceSections, body.writing_base_hash ?? null),
    );
    const selected = body.document.writing_model?.selected;
    if (typeof selected === "string") {
      setLocalSpecWritingModel(selected);
      drafts?.setSpecWritingModel(selected);
    }
    const writingEffortValue = body.document.writing_model?.effort;
    if (typeof writingEffortValue === "string") {
      setLocalSpecWritingEffort(writingEffortValue);
      drafts?.setSpecWritingEffort(writingEffortValue);
    }
    if (drafts) {
      drafts.syncOrchestrationServer(body.document, replaceSections, body.writing_base_hash ?? null);
      drafts.syncOrchestrationYamlServer(body.yaml, body.writing_base_hash ?? null);
      const prompts = body.document.prompts;
      const defaultPrompts = body.default_document.prompts;
      if (prompts && defaultPrompts) {
        drafts.setSpecPrompts({
          issueImprovementPrompt: String(prompts.issue_improvement_prompt ?? ""),
          issueImprovementDefault: String(defaultPrompts.issue_improvement_prompt ?? ""),
        });
      }
    }
  }

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      void Promise.all([
        fetchAgentConfig(),
        fetchAgentConfigSchema().catch(() => ({ sections: [] as SectionSchema[] })),
      ])
        .then(([spec, schemaBody]) => {
          if (!active) return;
          setSchemas(schemaBody.sections);
          applyGeneralSnapshot(spec);
        })
        .catch(() => {
          // Keep existing settings view when offline or unmounted in unit tests.
        });
    }, 0);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const draft = drafts ? drafts.general : localDraft;
  const setDraft = (patch: GeneralDraft) =>
    drafts ? drafts.setGeneral(patch) : setLocalDraft((d) => ({ ...d, ...patch }));
  const clearDraft = () => (drafts ? drafts.clearGeneral() : setLocalDraft({}));
  const results = drafts ? drafts.applyResults : localResults;
  const setResults = (next: AgentConfigApplyResult[] | null) =>
    drafts ? drafts.setApplyResults(next) : setLocalResults(next);

  const options = saved?.options ?? [];
  const document = drafts ? drafts.orchestration : localOrchestration.draft;
  const writingBase = drafts ? drafts.orchestrationWritingBase : localOrchestration.writingBase;
  const catalog = writingCatalogEntries(document?.models?.writing);
  const baselineCatalog = writingCatalogEntries(config?.document?.models?.writing);
  const catalogDirty = Boolean(config && document) && !canonicalEqual(catalog, baselineCatalog);

  const savedWritingModel = localSpecWritingModel ?? drafts?.specWritingModel ?? saved?.writing_model ?? "";
  const writingModel = draft.writingModel ?? savedWritingModel;
  const selected = options.find((o) => o.id === writingModel);
  const savedWritingEffort =
    localSpecWritingEffort ??
    drafts?.specWritingEffort ??
    saved?.writing_effort ??
    nextEffortForModel(options.find((o) => o.id === savedWritingModel), "");
  const writingEffort =
    draft.writingEffort ?? (selected ? (savedWritingEffort || nextEffortForModel(selected, "")) : "");
  // The effective selection falls back when the saved one left the catalog; the notice names it (ADR 0235).
  const writingModelFallback = saved?.writing_model_fallback ?? null;

  const defaultRepo = draft.defaultRepo ?? saved?.default_repository ?? "";
  // A fallback counts as a change, so the next Save records the Writing Model the operator sees.
  const writingDirty =
    !!saved &&
    (writingModel !== savedWritingModel || writingEffort !== savedWritingEffort || !!writingModelFallback);
  const defaultRepoDirty = !!saved && defaultRepo !== (saved.default_repository ?? "");
  const dirty = writingDirty || defaultRepoDirty || catalogDirty;

  const modelsSchema = schemas.find((section) => section.name === "models");
  const catalogEntrySchema = modelsSchema?.schema.properties?.writing?.items ?? {};
  const catalogDefinitions = modelsSchema?.schema.$defs ?? {};
  const modelsStatus = config?.sections.models;
  const canResetCatalog = catalogDirty || modelsStatus?.state === "customized";

  const repoChoices = useMemo(() => {
    const names = repoCatalog.repos.map((r) => r.full_name);
    if (defaultRepo && !names.includes(defaultRepo)) names.unshift(defaultRepo);
    return names;
  }, [repoCatalog.repos, defaultRepo]);

  function handleWritingModelChange(nextId: string) {
    const nextOption = options.find((o) => o.id === nextId);
    setDraft({
      writingModel: nextId,
      writingEffort: nextEffortForModel(nextOption, writingEffort),
    });
  }

  function handleCatalogChange(next: WritingCatalogEntry[]) {
    const current = document ?? config?.document;
    if (!current) return;
    const models = (current.models ?? {}) as Record<string, unknown>;
    const nextDocument = { ...current, models: { ...models, writing: next } };
    if (drafts) drafts.setOrchestration(nextDocument);
    else setLocalOrchestration((prev) => ({ ...prev, draft: nextDocument }));
  }

  async function reloadSpecAfterStale() {
    const [spec, schemaBody] = await Promise.all([
      fetchAgentConfig(),
      fetchAgentConfigSchema().catch(() => ({ sections: [] as SectionSchema[] })),
    ]);
    setSchemas(schemaBody.sections);
    applyGeneralSnapshot(spec, ["models"]);
  }

  async function save() {
    if (!saved || saving || !dirty) return;
    setSaving(true);
    setError("");
    try {
      let effectiveSpec: AgentConfigResponse | null = null;
      if (writingDirty || catalogDirty) {
        const builderValue = document?.models?.builder ?? config?.document.models?.builder;
        const result = await saveGeneralAgentConfig({
          writingModelChanged: writingDirty,
          catalogChanged: catalogDirty,
          writingModel,
          writingEffort: writingEffort || undefined,
          writingCatalog: catalog,
          builderCatalog: Array.isArray(builderValue) ? (builderValue as unknown[]) : [],
          writingBaseHash: writingBase,
          options,
          reloadSettings: settings.load,
          notify: dashboard?.feedback.notify ?? (() => undefined),
        });
        effectiveSpec = result.response;
        applyGeneralSnapshot(result.response, result.writtenSections);
      }
      if (defaultRepoDirty) {
        const nextModel = effectiveSpec
          ? String(effectiveSpec.document.writing_model?.selected ?? writingModel)
          : writingModel;
        const nextEffort = effectiveSpec
          ? (typeof effectiveSpec.document.writing_model?.effort === "string"
            ? effectiveSpec.document.writing_model.effort
            : writingEffort || undefined)
          : writingEffort || undefined;
        const outcome = await settings.save({
          writingModel: nextModel,
          writingEffort: nextEffort,
          defaultRepository: defaultRepo,
        });
        if (!outcome.ok) {
          setError(outcome.error);
          return;
        }
      }
      clearDraft();
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : String(reason);
      if (isStaleWritingCatalogError(reason)) {
        setError(message);
        try {
          await reloadSpecAfterStale();
        } catch (refreshReason) {
          setError(`${message} ${refreshReason instanceof Error ? refreshReason.message : String(refreshReason)}`);
        }
      } else {
        setError(message);
      }
    } finally {
      setSaving(false);
    }
  }

  async function resetCatalog() {
    if (saving || !canResetCatalog) return;
    if (!window.confirm(MODEL_RESET_MESSAGE)) return;
    setSaving(true);
    setError("");
    try {
      const next = await resetAgentConfigSection("models");
      applyGeneralSnapshot(next, ["models"]);
      if (dashboard) await dashboard.factorySettings.load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function applyToRunning() {
    if (applying || dirty) return;
    setApplying(true);
    setError("");
    try {
      const nextResults = await applyAgentConfig();
      setResults(nextResults);
      const appliedCount = nextResults.filter((r) => r.ok).length;
      dashboard?.feedback.notify(
        `Applied settings to ${appliedCount} of ${nextResults.length} running sandbox(es).`,
      );
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : String(reason);
      setError(message);
      dashboard?.feedback.notify(`Apply failed: ${message}`, "error");
    } finally {
      setApplying(false);
    }
  }

  const meta = settingsSectionMeta("general");

  return (
    <SettingsSection
      id={GENERAL_SECTION_ID}
      title={meta.label}
      groupLabel="Workspace"
      description={meta.description}
    >
      {!saved ? (
        <div className="py-10 text-center text-sm text-muted">Loading settings…</div>
      ) : (
        <>
          <section
            id="settings-writing-model"
            className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
          >
            <div>
              <h4 className="text-base font-semibold text-ink">Writing Model</h4>
              <p className="text-xs sm:text-sm text-muted">
                One model, no fallback. It drafts Scratchpad Issues and is selected in T3 Code for
                source-control writing and text generation in newly launched sandboxes.
              </p>
            </div>
            <ModelAndEffortPair
              modelIdPrefix="settings-writing"
              modelLabel="Writing Model"
              effortLabel="Writing Model Thinking Effort"
              modelValue={writingModel}
              effortValue={writingEffort}
              options={options}
              selectedOption={selected}
              onModelChange={handleWritingModelChange}
              onEffortChange={(nextEffort) => setDraft({ writingEffort: nextEffort })}
            />
            {writingModelFallback && (
              <p role="status" className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-xs sm:text-sm text-ink break-words">
                Your saved Writing Model (<span className="font-mono">{writingModelFallback.removed}</span>)
                was removed from the built-in catalog, so the Built-in Default is in use. Save to record
                this choice, or pick another model above.
              </p>
            )}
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

            {config && document ? (
              <div id="settings-writing-catalog" className="scroll-mt-4 border-t border-hairline pt-4">
                <WritingCatalogTable
                  entries={catalog}
                  builtIn={writingCatalogEntries(config.default_document.models?.writing)}
                  selected={writingModel}
                  defaultSelected={String(config.default_document.writing_model?.selected ?? "")}
                  entrySchema={catalogEntrySchema}
                  definitions={catalogDefinitions}
                  reappeared={config.models_reappeared ?? []}
                  shadowed={config.writing_shadowed_additions ?? []}
                  busy={saving}
                  canReset={canResetCatalog}
                  onChange={handleCatalogChange}
                  onReset={() => void resetCatalog()}
                />
              </div>
            ) : (
              <div id="settings-writing-catalog" className="scroll-mt-4 border-t border-hairline pt-4 space-y-2">
                <h4 className="text-base font-semibold text-ink">Writing Model catalog</h4>
                <p className="text-sm text-muted">Loading Writing Model catalog…</p>
              </div>
            )}

            <p className="text-xs text-muted">
              Saving affects Scratchpad Issues immediately and every sandbox launched afterwards,
              including snapshot resumes. Running sandboxes keep their current T3 settings until you
              apply it below.
            </p>
          </section>

          <section
            id="settings-default-repository"
            className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
          >
            <div>
              <h4 className="text-base font-semibold text-ink">Default Repository</h4>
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
                onChange={(e) => setDraft({ defaultRepo: e.target.value })}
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
                disabled={settings.refreshingRepositories}
                onClick={() => void settings.refreshRepositories()}
              >
                <RefreshCw className={`w-3.5 h-3.5 ${settings.refreshingRepositories ? "animate-spin" : ""}`} />
                {settings.refreshingRepositories ? "Refreshing…" : "Refresh repositories"}
              </button>
            </div>
            <BlockedNotice featureId="repository-catalog" />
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
              <h4 className="text-sm font-semibold text-ink">Apply results</h4>
              <ApplyResultsList results={results} />
            </section>
          )}
        </>
      )}
    </SettingsSection>
  );
}
