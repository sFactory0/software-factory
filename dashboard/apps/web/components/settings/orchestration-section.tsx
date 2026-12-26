"use client";

import { useContext, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { DashboardContext } from "@/hooks/use-dashboard";
import {
  AgentConfigSaveError,
  applyAgentConfig,
  canonicalEqual,
  fetchAgentConfig,
  fetchAgentConfigSchema,
  keepAgentConfigSection,
  resetAgentConfigSection,
  saveAgentConfigSections,
  saveAgentConfigYaml,
  validateAgentConfigYaml,
  builderSectionYaml,
  writingCatalogEntries,
  type AgentConfigApplyResult,
  type AgentConfigResponse,
  type AgentConfigValidationResult,
  type SectionSchema,
} from "@/lib/agent-config";
import { diffLines } from "@/lib/text-diff";
import { SchemaField, setAtPath } from "./orchestration-schema-field";
import { SettingsSection } from "./section-nav";
import { settingsSectionMeta, type SettingsPanelProps } from "./sections";
import { standaloneOrchestrationFromServer, useOptionalSettingsDrafts } from "./settings-drafts";
import { WritingCatalogTable } from "./writing-catalog-table";

export { SchemaField };
export { diffLines as diff };

const button =
  "inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors disabled:opacity-50";
const field =
  "w-full rounded-lg border border-hairline bg-surface-card px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none";
/** One Reset clears every model catalog delta and the Builder catalog record; the backend resets `models` as one record. */
const MODEL_RESET_MESSAGE =
  "Reset the model catalogs to the Built-in Default? This clears every Writing Model override, custom entry and hide, and any Builder catalog customization.";

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

export function DriftNotice({
  savedYaml,
  defaultYaml,
  busy = false,
  onKeep,
  onReset,
}: {
  savedYaml: string;
  defaultYaml: string;
  busy?: boolean;
  onKeep?: () => void;
  onReset?: () => void;
}) {
  return (
    <div className="rounded-xl border border-warning/40 bg-warning/10 p-3.5 space-y-2.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <strong className="text-sm font-semibold text-ink">Built-in Default changed</strong>
          <p className="text-xs text-muted">
            The Built-in Default moved since this Customized Section was saved. Review the diff and
            choose whether to keep your copy or reset to the default.
          </p>
        </div>
        {(onKeep || onReset) && (
          <div className="flex flex-wrap gap-2">
            {onKeep && (
              <button
                type="button"
                disabled={busy}
                onClick={onKeep}
                className="rounded-lg border border-hairline bg-surface-card px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas disabled:opacity-50"
              >
                Keep current copy
              </button>
            )}
            {onReset && (
              <button
                type="button"
                disabled={busy}
                onClick={onReset}
                className="rounded-lg border border-warning/50 bg-surface-card px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas disabled:opacity-50"
              >
                Reset to default
              </button>
            )}
          </div>
        )}
      </div>
      <pre className="max-h-56 overflow-auto rounded-lg bg-canvas p-2.5 whitespace-pre-wrap font-mono text-xs text-ink">
        {diffLines(savedYaml, defaultYaml, "saved", "default")}
      </pre>
    </div>
  );
}

export function ApplyResultsList({ results }: { results: AgentConfigApplyResult[] }) {
  if (results.length === 0) {
    return <p className="text-sm text-muted">No running sandboxes.</p>;
  }
  return (
    <ul className="space-y-3">
      {results.map((result) => (
        <li
          key={result.sandbox.id}
          className="rounded-xl border border-hairline bg-surface-soft p-3.5 text-sm space-y-1.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <strong className="text-ink">{result.sandbox.name || result.sandbox.id}</strong>
            <span
              className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                result.ok
                  ? "bg-success/15 text-ink border border-success/30"
                  : "bg-error/10 text-error border border-error/30"
              }`}
            >
              {result.ok ? "Applied" : "Failed"}
            </span>
          </div>
          {result.message && <p className="text-xs text-muted">{result.message}</p>}
          <p className="text-xs text-ink">
            <span className="font-medium">Applied:</span> {result.applied.join(", ") || "none"}
          </p>
          <p className="text-xs text-ink">
            <span className="font-medium">Needs new session:</span>{" "}
            {result.needs_new_session.join(", ") || "none"}
          </p>
          <p className="text-xs text-ink">
            <span className="font-medium">Needs relaunch:</span>{" "}
            {result.needs_relaunch.join(", ") || "none"}
          </p>
          <p className="text-xs text-ink">
            <span className="font-medium">Needs new sandbox:</span>{" "}
            {result.needs_new_sandbox.join(", ") || "none"}
          </p>
        </li>
      ))}
    </ul>
  );
}

export function RawYamlEditor({
  raw,
  storedYaml,
  defaultYaml,
  validation,
  saving,
  validating = false,
  onChange,
  onValidate,
  onSave,
}: {
  raw: string;
  storedYaml: string;
  defaultYaml: string;
  validation: AgentConfigValidationResult | null;
  saving: boolean;
  validating?: boolean;
  onChange: (value: string) => void;
  onValidate: () => void;
  onSave: () => void;
}) {
  return (
    <section id="settings-orchestration-yaml" className="space-y-3 border-t border-hairline pt-5">
      <div>
        <h3 className="text-lg font-semibold text-ink">Raw YAML editor</h3>
        <p className="text-sm text-muted">
          This edits the same spec as the structured controls. <code>models.writing</code> is shown as its stored
          delta: overrides, additions and hides. The merged Writing Model catalog is read-only here; edit it in the
          Models table.
        </p>
      </div>
      <textarea
        className={`${field} min-h-80 font-mono text-xs resize-y`}
        aria-label="Orchestration Spec YAML"
        value={raw}
        onChange={(event) => onChange(event.target.value)}
      />
      <div className="flex flex-wrap gap-2">
        <button
          className={`${button} border border-hairline bg-surface-card text-ink hover:bg-canvas`}
          type="button"
          onClick={onValidate}
          disabled={validating || saving}
        >
          {validating && <Loader2 className="h-4 w-4 animate-spin" />}
          {validating ? "Validating…" : "Validate YAML"}
        </button>
        <button
          className={`${button} bg-primary text-on-primary hover:bg-primary-active`}
          type="button"
          onClick={onSave}
          disabled={saving || validating}
        >
          {saving && <Loader2 className="h-4 w-4 animate-spin" />}
          {saving ? "Saving…" : "Save YAML"}
        </button>
        <button
          className={`${button} border border-hairline bg-surface-card text-ink hover:bg-canvas`}
          type="button"
          onClick={() => {
            const blob = new Blob([raw], { type: "text/yaml" });
            const url = URL.createObjectURL(blob);
            const anchor = window.document.createElement("a");
            anchor.href = url;
            anchor.download = "agent-config.yaml";
            anchor.click();
            URL.revokeObjectURL(url);
          }}
        >
          Download
        </button>
        <label className={`${button} cursor-pointer border border-hairline bg-surface-card text-ink hover:bg-canvas`}>
          Upload
          <input
            type="file"
            accept=".yaml,.yml,text/yaml"
            className="sr-only"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) void file.text().then(onChange);
            }}
          />
        </label>
      </div>
      {validation && (
        <div role="status" className="rounded-xl border border-hairline bg-surface-soft p-3 text-sm">
          {validation.valid ? (
            <span className="text-ink">YAML is valid.</span>
          ) : (
            <ul className="space-y-1 text-error">
              {validation.errors.map((item, index) => (
                <li key={`${item.path}-${index}`}>
                  <strong>{item.section}</strong> · {item.path}: {item.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <details>
        <summary className="cursor-pointer text-sm text-ink">Diff against stored spec</summary>
        <pre className="mt-2 max-h-56 overflow-auto rounded-lg border border-hairline bg-canvas p-2.5 whitespace-pre-wrap font-mono text-xs text-ink">
          {diffLines(storedYaml, raw, "stored", "editor")}
        </pre>
      </details>
      <details>
        <summary className="cursor-pointer text-sm text-ink">Diff against Built-in Default</summary>
        <pre className="mt-2 max-h-56 overflow-auto rounded-lg border border-hairline bg-canvas p-2.5 whitespace-pre-wrap font-mono text-xs text-ink">
          {diffLines(defaultYaml, raw, "default", "editor")}
        </pre>
      </details>
    </section>
  );
}

/** The schema tab is the URL's `schema` parameter; without a valid one the first schema shows. */
export function OrchestrationSection({ params, setParam }: SettingsPanelProps = {}) {
  const dashboard = useContext(DashboardContext);
  const drafts = useOptionalSettingsDrafts();
  const [schemas, setSchemas] = useState<SectionSchema[]>([]);
  const [config, setConfig] = useState<AgentConfigResponse | null>(null);
  const [localDoc, setLocalDoc] = useState<Record<string, Record<string, unknown>> | null>(null);
  // The built-in writing catalog hash that localDoc was loaded against, used when no settings drafts are mounted.
  const [localBase, setLocalBase] = useState<string | null>(null);
  const [localRaw, setLocalRaw] = useState("");
  // The writing catalog hash the raw text was read with, kept with localRaw when no settings drafts are mounted.
  const [localRawBase, setLocalRawBase] = useState<string | null>(null);
  const [validation, setValidation] = useState<AgentConfigValidationResult | null>(null);
  const [applyResults, setApplyResults] = useState<AgentConfigApplyResult[] | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [validating, setValidating] = useState(false);
  const [applying, setApplying] = useState(false);

  const meta = settingsSectionMeta("orchestration");
  const document = drafts?.orchestration ?? localDoc ?? config?.document ?? null;
  const raw = drafts?.orchestrationYaml ?? localRaw;
  const active = schemas.find((section) => section.name === params?.schema)?.name ?? schemas[0]?.name ?? "";
  // The built-in writing catalog hash the models edits were made against; a whole-catalog save sends it (ADR 0235 decision 2).
  const writingBase = drafts ? drafts.orchestrationWritingBase : localBase;
  // The raw text is saved and validated with the base it was read with, which a models edit can move past.
  const yamlWritingBase = drafts ? drafts.orchestrationYamlWritingBase : localRawBase;

  function applySpecSnapshot(body: AgentConfigResponse, replaceSections: string[] = [], forceRaw = false) {
    setConfig(body);
    setLocalDoc(clone(body.document));
    setLocalBase(body.writing_base_hash ?? null);
    if (forceRaw) {
      setLocalRaw(body.yaml);
      setLocalRawBase(body.writing_base_hash ?? null);
    }
    if (drafts) {
      drafts.syncOrchestrationServer(body.document, replaceSections, body.writing_base_hash ?? null);
      drafts.syncOrchestrationYamlServer(body.yaml, body.writing_base_hash ?? null, forceRaw);
      const writingSelected = body.document.writing_model?.selected;
      if (typeof writingSelected === "string") drafts.setSpecWritingModel(writingSelected);
      const writingEffort = body.document.writing_model?.effort;
      if (typeof writingEffort === "string") drafts.setSpecWritingEffort(writingEffort);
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

  function refreshDashboardAdapters() {
    if (!dashboard) return;
    void dashboard.factorySettings.load();
  }

  async function load() {
    const [schemaBody, configBody] = await Promise.all([fetchAgentConfigSchema(), fetchAgentConfig()]);
    setSchemas(schemaBody.sections);
    setConfig(configBody);
    if (drafts) {
      setLocalDoc((current) => current ?? clone(configBody.document));
      setLocalBase((current) => current ?? configBody.writing_base_hash ?? null);
      drafts.syncOrchestrationServer(configBody.document, [], configBody.writing_base_hash ?? null);
      drafts.syncOrchestrationYamlServer(configBody.yaml, configBody.writing_base_hash ?? null);
    } else {
      const standalone = standaloneOrchestrationFromServer(configBody.document, configBody.writing_base_hash ?? null);
      setLocalDoc(standalone.document);
      setLocalBase(standalone.writingBase);
      setLocalRaw(configBody.yaml);
      setLocalRawBase(configBody.writing_base_hash ?? null);
    }
  }

  // Reload the spec when mounted (e.g., returning from another Settings section) without discarding dirty drafts.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      void load().catch((reason: unknown) =>
        setError(reason instanceof Error ? reason.message : String(reason)),
      );
    }, 0);
    return () => window.clearTimeout(timer);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  function change(path: (string | number)[], value: unknown) {
    if (!document) return;
    const next = setAtPath(document, path, value) as Record<string, Record<string, unknown>>;
    setLocalDoc(next);
    drafts?.setOrchestration(next);
  }

  async function saveSection() {
    if (!document || !active) return;
    setSaving(true);
    setError("");
    try {
      const base = active === "models" ? writingBase ?? undefined : undefined;
      const next = await saveAgentConfigSections({ [active]: document[active] }, false, base);
      applySpecSnapshot(next, [active]);
      refreshDashboardAdapters();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function validateRaw() {
    setValidating(true);
    setError("");
    try {
      setValidation(await validateAgentConfigYaml(raw, yamlWritingBase ?? undefined));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setValidating(false);
    }
  }

  async function saveRaw() {
    setSaving(true);
    setError("");
    try {
      const body = await saveAgentConfigYaml(raw, yamlWritingBase ?? undefined);
      applySpecSnapshot(body, Object.keys(body.document), true);
      setValidation({ valid: true, errors: [] });
      refreshDashboardAdapters();
    } catch (reason) {
      if (reason instanceof AgentConfigSaveError && reason.validation) {
        setValidation(reason.validation);
      }
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function resetSection(name: string, message = `Reset ${name} to the Built-in Default? This removes any customizations.`) {
    if (!window.confirm(message)) return;
    setSaving(true);
    setError("");
    try {
      const status = config?.sections[name]?.state;
      if (status === "customized") {
        const next = await resetAgentConfigSection(name);
        applySpecSnapshot(next, [name]);
        refreshDashboardAdapters();
      } else if (config?.document[name]) {
        // Discard local unsaved edits for a following section.
        applySpecSnapshot(config, [name]);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function keepSection(name: string) {
    setSaving(true);
    setError("");
    try {
      const next = await keepAgentConfigSection(name);
      applySpecSnapshot(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function apply() {
    setApplying(true);
    setError("");
    try {
      setApplyResults(await applyAgentConfig());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setApplying(false);
    }
  }

  const activeSchema = schemas.find((section) => section.name === active);
  const isModels = active === "models";
  const sectionYaml = config?.section_yaml?.[active] ?? "";
  const defaultSectionYaml = config?.default_section_yaml?.[active] ?? "";
  // The models drift notice covers Builder catalogs only; Writing Model entries are per-entry deltas (ADR 0235).
  const currentYaml = isModels ? builderSectionYaml(sectionYaml) : sectionYaml;
  const defaultYaml = isModels ? builderSectionYaml(defaultSectionYaml) : defaultSectionYaml;
  const sectionStatus = config?.sections[active];
  const drift = Boolean(sectionStatus?.default_changed);
  const sectionDirty = drafts
    ? Boolean(drafts.orchestrationDirtySections[active])
    : !canonicalEqual(document?.[active], config?.document[active]);
  const canReset = sectionStatus?.state === "customized" || sectionDirty;

  return (
    <SettingsSection
      id="settings-orchestration-structured"
      title={meta.label}
      groupLabel="Workspace"
      description={meta.description}
    >
      {error && (
        <div role="alert" className="rounded-lg border border-error/30 bg-error/10 p-3 text-sm text-error">
          {error}
        </div>
      )}
      {!config || !document ? (
        <p className="py-8 text-sm text-muted">Loading Orchestration Spec…</p>
      ) : (
        <div className="space-y-6">
          <div className="flex flex-wrap gap-2 border-b border-hairline pb-3">
            {schemas.map((section) => {
              const status = config.sections[section.name];
              const isDirty = drafts
                ? Boolean(drafts.orchestrationDirtySections[section.name])
                : !canonicalEqual(document[section.name], config.document[section.name]);
              const isSelected = active === section.name;
              return (
                <button
                  id={`settings-orchestration-schema-${section.name}`}
                  key={section.name}
                  type="button"
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                    isSelected
                      ? "bg-primary text-on-primary"
                      : "bg-surface-soft text-ink hover:bg-canvas border border-hairline/70"
                  }`}
                  onClick={() => setParam?.("schema", section.name)}
                >
                  <span>{section.title}</span>
                  {status?.default_changed && (
                    <span className="rounded-full bg-warning/25 px-1.5 py-0.5 text-[10px] font-semibold text-ink">
                      Default changed
                    </span>
                  )}
                  {!status?.default_changed && status?.state === "customized" && (
                    <span
                      className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                        isSelected ? "bg-surface-card/20 text-on-primary" : "bg-canvas text-muted"
                      }`}
                    >
                      Customized
                    </span>
                  )}
                  {isDirty && (
                    <span
                      aria-label={`${section.title} unsaved`}
                      className={`h-2 w-2 rounded-full ${isSelected ? "bg-on-primary" : "bg-primary"}`}
                    />
                  )}
                </button>
              );
            })}
          </div>

          {activeSchema && (
            <section className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h3 className="text-lg font-semibold text-ink">{activeSchema.title}</h3>
                  <p className="text-sm text-muted">{activeSchema.description}</p>
                </div>
                {sectionStatus && (
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                      sectionStatus.default_changed
                        ? "border-warning/50 bg-warning/15 text-ink"
                        : sectionStatus.state === "customized"
                          ? "border-hairline bg-surface-soft text-ink"
                          : "border-hairline bg-canvas text-muted"
                    }`}
                  >
                    {sectionStatus.default_changed
                      ? "Default changed"
                      : sectionStatus.state === "customized"
                        ? "Customized"
                        : "Following default"}
                  </span>
                )}
              </div>

              {drift && (
                <DriftNotice
                  savedYaml={currentYaml}
                  defaultYaml={defaultYaml}
                  busy={saving}
                  onKeep={() => void keepSection(active)}
                  onReset={() => void resetSection(active, isModels ? MODEL_RESET_MESSAGE : undefined)}
                />
              )}

              {isModels ? (
                <>
                  {activeSchema.schema.properties?.builder && (
                    <SchemaField
                      name="builder"
                      schema={activeSchema.schema.properties.builder}
                      value={document[active]?.builder}
                      path={[active, "builder"]}
                      definitions={activeSchema.schema.$defs ?? {}}
                      onChange={change}
                    />
                  )}
                  <WritingCatalogTable
                    entries={writingCatalogEntries(document[active]?.writing)}
                    builtIn={writingCatalogEntries(config.default_document[active]?.writing)}
                    selected={String(document.writing_model?.selected ?? "")}
                    defaultSelected={String(config.default_document.writing_model?.selected ?? "")}
                    entrySchema={activeSchema.schema.properties?.writing?.items ?? {}}
                    definitions={activeSchema.schema.$defs ?? {}}
                    reappeared={config.models_reappeared ?? []}
                    shadowed={config.writing_shadowed_additions ?? []}
                    busy={saving}
                    canReset={canReset}
                    onChange={(next) => change([active, "writing"], next)}
                    onReset={() => void resetSection(active, MODEL_RESET_MESSAGE)}
                  />
                </>
              ) : (
                <SchemaField
                  name={activeSchema.name}
                  schema={activeSchema.schema}
                  value={document[active]}
                  path={[active]}
                  definitions={activeSchema.schema.$defs ?? {}}
                  isRoot
                  onChange={change}
                />
              )}

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className={`${button} bg-primary text-on-primary hover:bg-primary-active`}
                  disabled={saving || !sectionDirty}
                  onClick={() => void saveSection()}
                >
                  {saving && <Loader2 className="h-4 w-4 animate-spin" />}
                  Save section
                </button>
                {!isModels && (
                  <button
                    type="button"
                    disabled={saving || !canReset}
                    className={`${button} border border-hairline bg-surface-card text-ink hover:bg-canvas`}
                    onClick={() => void resetSection(active)}
                  >
                    Reset to default
                  </button>
                )}
                {sectionDirty && !saving && (
                  <span className="text-xs text-muted">Unsaved changes</span>
                )}
              </div>
            </section>
          )}

          <RawYamlEditor
            raw={raw}
            storedYaml={config.yaml}
            defaultYaml={config.default_yaml}
            validation={validation}
            saving={saving}
            validating={validating}
            onChange={(value) => {
              setLocalRaw(value);
              drafts?.setOrchestrationYaml(value);
              if (validation) setValidation(null);
            }}
            onValidate={() => void validateRaw()}
            onSave={() => void saveRaw()}
          />

          <section id="settings-orchestration-apply" className="space-y-3 border-t border-hairline pt-5">
            <div>
              <h3 className="text-lg font-semibold text-ink">Apply to running sandboxes</h3>
              <p className="text-sm text-muted">
                Saving affects new sandboxes. Apply explicitly updates eligible running sandboxes.
              </p>
            </div>
            <button
              type="button"
              disabled={applying}
              className={`${button} bg-primary text-on-primary hover:bg-primary-active`}
              onClick={() => void apply()}
            >
              {applying && <Loader2 className="h-4 w-4 animate-spin" />}
              {applying ? "Applying…" : "Apply to running sandboxes"}
            </button>
            {applyResults && <ApplyResultsList results={applyResults} />}
          </section>
        </div>
      )}
    </SettingsSection>
  );
}
