"use client";

import { useContext, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { DashboardContext, useFactorySettings } from "@/hooks/use-dashboard";
import { fetchAgentConfig, savePromptsViaSpec } from "@/lib/agent-config";
import { IssueImprovementSection } from "./issue-improvement-section";
import { SettingsSection } from "./section-nav";
import { settingsSectionMeta } from "./sections";
import { useOptionalSettingsDrafts, type PromptsSpecBaseline } from "./settings-drafts";

export const PROMPTS_SECTION_ID = "settings-prompts";

const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";

/** Prompts section: the Issue Improvement Prompt, reading and saving through the Orchestration Spec (ADR 0145, ADR 0155, ADR 0239). */
export function PromptsSection() {
  const dashboard = useContext(DashboardContext);
  const settings = useFactorySettings();
  const drafts = useOptionalSettingsDrafts();
  const saved = settings.settings;

  const [localDraft, setLocalDraft] = useState<{ issueImprovement?: string }>({});
  const [localSpecBaseline, setLocalSpecBaseline] = useState<PromptsSpecBaseline | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      void fetchAgentConfig()
        .then((spec) => {
          if (!active) return;
          const prompts = spec.document.prompts;
          const defaultPrompts = spec.default_document.prompts;
          if (prompts && defaultPrompts) {
            const baseline: PromptsSpecBaseline = {
              retiredWorkOnIssuesTemplate: String(prompts.work_on_issues_template ?? ""),
              issueImprovementPrompt: String(prompts.issue_improvement_prompt ?? ""),
              issueImprovementDefault: String(defaultPrompts.issue_improvement_prompt ?? ""),
            };
            setLocalSpecBaseline(baseline);
            drafts?.setSpecPrompts(baseline);
          }
          drafts?.syncOrchestrationServer(spec.document);
          drafts?.syncOrchestrationYamlServer(spec.yaml);
        })
        .catch(() => {
          // Keep SSR or initial settings snapshot if unavailable.
        });
    }, 0);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const draft = drafts ? drafts.prompts : localDraft;
  const setDraft = (patch: { issueImprovement?: string }) =>
    drafts ? drafts.setPrompts(patch) : setLocalDraft((d) => ({ ...d, ...patch }));
  const clearDraft = () => (drafts ? drafts.clearPrompts() : setLocalDraft({}));

  const baseline = localSpecBaseline ?? drafts?.specPrompts ?? (saved
    ? {
        retiredWorkOnIssuesTemplate: saved.work_on_issues_template ?? "",
        issueImprovementPrompt: saved.issue_improvement_prompt ?? "",
        issueImprovementDefault: saved.issue_improvement_default ?? "",
      }
    : null);

  const issueImprovement = draft.issueImprovement ?? baseline?.issueImprovementPrompt ?? "";
  const dirty = !!baseline && issueImprovement !== baseline.issueImprovementPrompt;
  const textEmpty = !issueImprovement.trim();

  async function save() {
    if (!baseline || saving || !dirty || textEmpty) return;
    setSaving(true);
    setError("");
    try {
      const nextSpec = await savePromptsViaSpec({
        retiredWorkOnIssuesTemplate: baseline.retiredWorkOnIssuesTemplate,
        issueImprovementPrompt: issueImprovement,
        reloadSettings: settings.load,
        notify: dashboard?.feedback.notify ?? (() => undefined),
      });
      const prompts = nextSpec.document.prompts;
      const defaultPrompts = nextSpec.default_document.prompts;
      if (prompts && defaultPrompts) {
        const nextBaseline: PromptsSpecBaseline = {
          retiredWorkOnIssuesTemplate: String(prompts.work_on_issues_template ?? ""),
          issueImprovementPrompt: String(prompts.issue_improvement_prompt ?? ""),
          issueImprovementDefault: String(defaultPrompts.issue_improvement_prompt ?? ""),
        };
        setLocalSpecBaseline(nextBaseline);
        drafts?.setSpecPrompts(nextBaseline);
      }
      drafts?.syncOrchestrationServer(nextSpec.document, ["prompts"]);
      drafts?.syncOrchestrationYamlServer(nextSpec.yaml);
      clearDraft();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  const meta = settingsSectionMeta("prompts");

  return (
    <SettingsSection
      id={PROMPTS_SECTION_ID}
      title={meta.label}
      groupLabel="Workspace"
      description={meta.description}
    >
      {!baseline ? (
        <div className="py-10 text-center text-sm text-muted">Loading prompts…</div>
      ) : (
        <>
          <IssueImprovementSection
            value={issueImprovement}
            defaultText={baseline.issueImprovementDefault}
            onChange={(value) => setDraft({ issueImprovement: value })}
          />

          {error && (
            <div role="alert" className="p-3 rounded-lg bg-error/10 border border-error/30 text-xs text-error break-words">
              {error}
            </div>
          )}

          <div className="flex flex-col sm:flex-row sm:items-center gap-2.5">
            <button
              id="settings-prompts-save-btn"
              type="button"
              disabled={saving || !dirty || textEmpty}
              onClick={() => void save()}
              className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
            >
              {saving && <Loader2 className="w-4 h-4 animate-spin" />}
              {saving ? "Saving…" : "Save prompts"}
            </button>
            {dirty && !saving && <span className="text-xs text-muted">Unsaved changes</span>}
          </div>
        </>
      )}
    </SettingsSection>
  );
}
