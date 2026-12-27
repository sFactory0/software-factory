"use client";

import { useContext, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { DashboardContext } from "@/hooks/use-dashboard";
import {
  AgentConfigSaveError,
  canonicalEqual,
  fetchAgentConfig,
  fetchAgentConfigSchema,
  keepAgentConfigSection,
  resetAgentConfigSection,
  saveAgentConfigSections,
  saveAgentConfigYaml,
  validateAgentConfigYaml,
  type AgentConfigResponse,
  type AgentConfigValidationResult,
  type SectionSchema,
} from "@/lib/agent-config";
import { ApplyResultsList, DriftNotice, RawYamlEditor } from "./settings-controls";
import { SchemaField, setAtPath } from "./orchestration-schema-field";
import { SettingsSection } from "./section-nav";
import { settingsSectionMeta } from "./sections";
import { standaloneOrchestrationFromServer, useOptionalSettingsDrafts } from "./settings-drafts";

export { SchemaField };
export { diffLines as diff } from "@/lib/text-diff";
export { ApplyResultsList, DriftNotice, RawYamlEditor };

const button =
  "inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors disabled:opacity-50";

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

/** Orchestration: T3 structured defaults and the advanced whole-spec Raw YAML editor (ADR 0145, ADR 0155). */
export function OrchestrationSection() {
  const dashboard = useContext(DashboardContext);
  const drafts = useOptionalSettingsDrafts();
  const [schemas, setSchemas] = useState<SectionSchema[]>([]);
  const [config, setConfig] = useState<AgentConfigResponse | null>(null);
  const [localDoc, setLocalDoc] = useState<Record<string, Record<string, unknown>> | null>(null);
  const [localRaw, setLocalRaw] = useState("");
  // The writing catalog hash the raw text was read with, kept with localRaw when no settings drafts are mounted.
  const [localRawBase, setLocalRawBase] = useState<string | null>(null);
  const [validation, setValidation] = useState<AgentConfigValidationResult | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [validating, setValidating] = useState(false);

  const meta = settingsSectionMeta("orchestration");
  const document = drafts?.orchestration ?? localDoc ?? config?.document ?? null;
  const raw = drafts?.orchestrationYaml ?? localRaw;
  const t3Schema = schemas.find((section) => section.name === "t3");
  // The raw text is saved and validated with the base it was read with, which a models edit can move past.
  const yamlWritingBase = drafts ? drafts.orchestrationYamlWritingBase : localRawBase;

  function applySpecSnapshot(body: AgentConfigResponse, replaceSections: string[] = [], forceRaw = false) {
    setConfig(body);
    setLocalDoc(clone(body.document));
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
      drafts.syncOrchestrationServer(configBody.document, [], configBody.writing_base_hash ?? null);
      drafts.syncOrchestrationYamlServer(configBody.yaml, configBody.writing_base_hash ?? null);
    } else {
      const standalone = standaloneOrchestrationFromServer(configBody.document, configBody.writing_base_hash ?? null);
      setLocalDoc(standalone.document);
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
    if (!document || !t3Schema) return;
    setSaving(true);
    setError("");
    try {
      const next = await saveAgentConfigSections({ t3: document.t3 });
      applySpecSnapshot(next, ["t3"]);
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

  async function resetSection() {
    if (!window.confirm("Reset T3 to the Built-in Default? This removes any customizations.")) return;
    setSaving(true);
    setError("");
    try {
      const status = config?.sections.t3?.state;
      if (status === "customized") {
        const next = await resetAgentConfigSection("t3");
        applySpecSnapshot(next, ["t3"]);
        refreshDashboardAdapters();
      } else if (config?.document.t3) {
        // Discard local unsaved edits for a following section.
        applySpecSnapshot(config, ["t3"]);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function keepSection() {
    setSaving(true);
    setError("");
    try {
      const next = await keepAgentConfigSection("t3");
      applySpecSnapshot(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  const sectionStatus = config?.sections.t3;
  const drift = Boolean(sectionStatus?.default_changed);
  const sectionDirty = drafts
    ? Boolean(drafts.orchestrationDirtySections.t3)
    : !canonicalEqual(document?.t3, config?.document.t3);
  const canReset = sectionStatus?.state === "customized" || sectionDirty;
  const currentYaml = config?.section_yaml?.t3 ?? "";
  const defaultYaml = config?.default_section_yaml?.t3 ?? "";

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
      {!config || !document || !t3Schema ? (
        <p className="py-8 text-sm text-muted">Loading Orchestration Spec…</p>
      ) : (
        <div className="space-y-6">
          <section className="space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h3 className="text-lg font-semibold text-ink">{t3Schema.title}</h3>
                <p className="text-sm text-muted">{t3Schema.description}</p>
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
                onKeep={() => void keepSection()}
                onReset={() => void resetSection()}
              />
            )}

            <SchemaField
              name="t3"
              schema={t3Schema.schema}
              value={document.t3}
              path={["t3"]}
              definitions={t3Schema.schema.$defs ?? {}}
              isRoot
              onChange={change}
            />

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
              <button
                type="button"
                disabled={saving || !canReset}
                className={`${button} border border-hairline bg-surface-card text-ink hover:bg-canvas`}
                onClick={() => void resetSection()}
              >
                Reset to default
              </button>
              {sectionDirty && !saving && (
                <span className="text-xs text-muted">Unsaved changes</span>
              )}
            </div>
          </section>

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
        </div>
      )}
    </SettingsSection>
  );
}
