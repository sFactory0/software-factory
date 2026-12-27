"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import {
  canonicalEqual,
  fetchAgentConfig,
  fetchAgentConfigSchema,
  keepAgentConfigSection,
  resetAgentConfigSection,
  saveAgentConfigSections,
  type AgentConfigResponse,
  type SectionSchema,
} from "@/lib/agent-config";
import { DriftNotice } from "./settings-controls";
import { SchemaField, setAtPath } from "./orchestration-schema-field";
import { SettingsSection } from "./section-nav";
import { settingsSectionMeta } from "./sections";
import {
  mergeOrchestrationServer,
  useOptionalSettingsDrafts,
  type OrchestrationDraftState,
} from "./settings-drafts";

export const OPENCODE_SECTION_ID = "settings-opencode-settings";
const OPENCODE_RESET_MESSAGE =
  "Reset OpenCode to the Built-in Default? This removes any OpenCode MCP, formatter, web search, language server, and provider settings.";

const button =
  "inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors disabled:opacity-50";

export interface OpenCodeSettingsPanelProps {
  schema: SectionSchema;
  config: AgentConfigResponse;
  document: Record<string, Record<string, unknown>>;
  saving: boolean;
  sectionDirty: boolean;
  canReset: boolean;
  drift: boolean;
  onChange: (path: (string | number)[], value: unknown) => void;
  onSave: () => void;
  onReset: () => void;
  onKeep: () => void;
}

/** Structured non-secret `opencode.settings` controls with Save, Reset, and Default changed drift handling. */
export function OpenCodeSettingsPanel({
  schema,
  config,
  document,
  saving,
  sectionDirty,
  canReset,
  drift,
  onChange,
  onSave,
  onReset,
  onKeep,
}: OpenCodeSettingsPanelProps) {
  const status = config.sections.opencode;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-base font-semibold text-ink">{schema.title} settings</h4>
          <p className="text-sm text-muted">{schema.description}</p>
        </div>
        {status && (
          <span
            className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
              status.default_changed
                ? "border-warning/50 bg-warning/15 text-ink"
                : status.state === "customized"
                  ? "border-hairline bg-surface-soft text-ink"
                  : "border-hairline bg-canvas text-muted"
            }`}
          >
            {status.default_changed
              ? "Default changed"
              : status.state === "customized"
                ? "Customized"
                : "Following default"}
          </span>
        )}
      </div>

      {drift && (
        <DriftNotice
          savedYaml={config.section_yaml?.opencode ?? ""}
          defaultYaml={config.default_section_yaml?.opencode ?? ""}
          busy={saving}
          onKeep={onKeep}
          onReset={onReset}
        />
      )}

      <SchemaField
        name={schema.name}
        schema={schema.schema}
        value={document.opencode ?? {}}
        path={["opencode"]}
        definitions={schema.schema.$defs ?? {}}
        isRoot
        onChange={onChange}
      />

      <div className="flex flex-wrap items-center gap-2">
        <button
          id="settings-opencode-save-btn"
          type="button"
          className={`${button} bg-primary text-on-primary hover:bg-primary-active`}
          disabled={saving || !sectionDirty}
          onClick={onSave}
        >
          {saving && <Loader2 className="h-4 w-4 animate-spin" />}
          {saving ? "Saving…" : "Save"}
        </button>
        <button
          id="settings-opencode-reset-btn"
          type="button"
          disabled={saving || !canReset}
          className={`${button} border border-hairline bg-surface-card text-ink hover:bg-canvas`}
          onClick={onReset}
        >
          Reset to default
        </button>
        {sectionDirty && !saving && <span className="text-xs text-muted">Unsaved changes</span>}
      </div>
    </div>
  );
}

/** Workspace → OpenCode: the non-secret `opencode.settings` section of the Orchestration Spec. */
export function OpenCodeSection() {
  const drafts = useOptionalSettingsDrafts();
  const [schemas, setSchemas] = useState<SectionSchema[]>([]);
  const [config, setConfig] = useState<AgentConfigResponse | null>(null);
  const [localOrchestration, setLocalOrchestration] = useState<OrchestrationDraftState>({
    draft: null,
    baseline: null,
    writingBase: null,
  });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  function applySpecSnapshot(body: AgentConfigResponse, replaceSections: string[] = []) {
    setConfig(body);
    setLocalOrchestration((prev) =>
      mergeOrchestrationServer(prev, body.document, replaceSections, body.writing_base_hash ?? null),
    );
    if (drafts) {
      drafts.syncOrchestrationServer(body.document, replaceSections, body.writing_base_hash ?? null);
      drafts.syncOrchestrationYamlServer(body.yaml, body.writing_base_hash ?? null);
      const selected = body.document.writing_model?.selected;
      if (typeof selected === "string") drafts.setSpecWritingModel(selected);
      const effort = body.document.writing_model?.effort;
      if (typeof effort === "string") drafts.setSpecWritingEffort(effort);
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
      void Promise.all([fetchAgentConfig(), fetchAgentConfigSchema()])
        .then(([configBody, schemaBody]) => {
          if (!active) return;
          setSchemas(schemaBody.sections);
          applySpecSnapshot(configBody);
        })
        .catch((reason: unknown) => {
          if (active) setError(reason instanceof Error ? reason.message : String(reason));
        });
    }, 0);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const document = drafts ? drafts.orchestration : localOrchestration.draft;
  const openCodeSchema = schemas.find((section) => section.name === "opencode");
  const status = config?.sections.opencode;
  const sectionDirty = drafts
    ? Boolean(drafts.orchestrationDirtySections.opencode)
    : Boolean(config && document && !canonicalEqual(document.opencode, config.document.opencode));
  const drift = Boolean(status?.default_changed);
  const canReset = status?.state === "customized" || sectionDirty;

  function change(path: (string | number)[], value: unknown) {
    if (!document) return;
    const next = setAtPath(document, path, value) as Record<string, Record<string, unknown>>;
    if (drafts) drafts.setOrchestration(next);
    else setLocalOrchestration((prev) => ({ ...prev, draft: next }));
  }

  async function save() {
    if (!document || saving || !sectionDirty) return;
    setSaving(true);
    setError("");
    try {
      const next = await saveAgentConfigSections({ opencode: document.opencode });
      applySpecSnapshot(next, ["opencode"]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function resetSection() {
    if (saving || !canReset) return;
    if (!window.confirm(OPENCODE_RESET_MESSAGE)) return;
    setSaving(true);
    setError("");
    try {
      const next = await resetAgentConfigSection("opencode");
      applySpecSnapshot(next, ["opencode"]);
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
      const next = await keepAgentConfigSection("opencode");
      applySpecSnapshot(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  const meta = settingsSectionMeta("opencode");

  return (
    <SettingsSection
      id={OPENCODE_SECTION_ID}
      title={meta.label}
      groupLabel="Workspace"
      description={meta.description}
    >
      {error && (
        <div role="alert" className="rounded-lg border border-error/30 bg-error/10 p-3 text-sm text-error">
          {error}
        </div>
      )}
      {!config || !document || !openCodeSchema ? (
        <p className="py-8 text-sm text-muted">Loading OpenCode settings…</p>
      ) : (
        <OpenCodeSettingsPanel
          schema={openCodeSchema}
          config={config}
          document={document}
          saving={saving}
          sectionDirty={sectionDirty}
          canReset={canReset}
          drift={drift}
          onChange={change}
          onSave={() => void save()}
          onReset={() => void resetSection()}
          onKeep={() => void keepSection()}
        />
      )}
    </SettingsSection>
  );
}
