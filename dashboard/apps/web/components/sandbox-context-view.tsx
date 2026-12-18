import type { ReactNode } from "react";
import type { SandboxContextResponse } from "@dashboard/types";
import { AlertCircle, Copy } from "lucide-react";
import { providerLabel } from "@/lib/provider-ui";
import {
  asObject,
  instructionStateView,
  orientationSections,
  WORKSTATION_JSON_PATH,
  WORKSTATION_MARKDOWN_PATH,
  workstationRows,
  type DetailRow,
  type DetailSection,
} from "@/lib/sandbox-context";

export interface SandboxContextViewProps {
  response: SandboxContextResponse;
  onCopy: (text: string, label: string) => void;
}

/** What a running sandbox holds: the stored Workstation Context, each agent's copy of it, and the check-sf report. */
export function SandboxContextView({ response, onCopy }: SandboxContextViewProps) {
  if (!response.available) {
    return <Notice>{response.reason ?? "This sandbox has no Workstation Context to show."}</Notice>;
  }
  const document = response.workstation?.document ?? null;
  const markdown = response.workstation?.markdown ?? null;
  const report = response.orientation?.report ?? null;
  const jsonPath = response.workstation?.json_path ?? WORKSTATION_JSON_PATH;
  const markdownPath = response.workstation?.markdown_path ?? WORKSTATION_MARKDOWN_PATH;
  return (
    <div className="space-y-6">
      <Section title="Workstation Context" caption={`${jsonPath} and ${markdownPath}`}>
        {response.workstation?.error && <Notice tone="warn">{response.workstation.error}</Notice>}
        {document && <DetailRows rows={workstationRows(asObject(document))} />}
        {markdown && <CopyBlock title="Context text" text={markdown} onCopy={onCopy} />}
      </Section>

      <Section
        title="Agent instructions"
        caption="The Workstation Context block each agent reads from its managed instruction file."
      >
        {response.instructions.length === 0 && <Notice>No managed instruction files were reported.</Notice>}
        {response.instructions.map((copy) => {
          const view = instructionStateView(copy.state);
          return (
            <div key={copy.agent} className="space-y-2 rounded-lg border border-hairline bg-canvas p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium text-ink">{providerLabel(copy.agent)}</span>
                <code className="break-all text-[11px] text-muted">{copy.path}</code>
                <StateBadge tone={view.tone}>{view.label}</StateBadge>
              </div>
              {copy.error && <Notice tone="warn">{copy.error}</Notice>}
              {copy.markdown && (
                <CopyBlock title={`${providerLabel(copy.agent)} copy`} text={copy.markdown} onCopy={onCopy} />
              )}
            </div>
          );
        })}
      </Section>

      <Section title="Orientation report" caption={inspectionCaption(response.inspected_from)}>
        {response.orientation?.error && <Notice tone="warn">{response.orientation.error}</Notice>}
        {report &&
          orientationSections(asObject(report)).map((section) => (
            <OrientationGroup key={section.title} section={section} />
          ))}
        {report && (
          <div>
            <button
              type="button"
              onClick={() => onCopy(JSON.stringify(report, null, 2), "Orientation report JSON")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-surface-soft px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-card"
            >
              <Copy className="h-3.5 w-3.5" />
              Copy report JSON
            </button>
          </div>
        )}
      </Section>
    </div>
  );
}

function inspectionCaption(inspectedFrom: string | null | undefined): string {
  return inspectedFrom
    ? `check-sf --context --json, run from ${inspectedFrom}.`
    : "check-sf --context --json, run in the sandbox's default directory because no checkout was recorded.";
}

function Section({ title, caption, children }: { title: string; caption?: string; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <div>
        <h4 className="text-sm font-semibold text-ink">{title}</h4>
        {caption && <p className="mt-0.5 break-words text-xs text-muted">{caption}</p>}
      </div>
      {children}
    </section>
  );
}

function Notice({ tone = "muted", children }: { tone?: "muted" | "warn" | "error"; children: ReactNode }) {
  const classes = {
    muted: "border-hairline bg-surface-soft text-muted",
    warn: "border-warning/40 bg-warning/10 text-warning",
    error: "border-error/30 bg-error/10 text-error",
  }[tone];
  return (
    <div
      role={tone === "error" ? "alert" : undefined}
      className={`flex items-start gap-2 rounded-lg border px-3 py-2.5 text-xs ${classes}`}
    >
      {tone !== "muted" && <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />}
      <span className="min-w-0 break-words">{children}</span>
    </div>
  );
}

function StateBadge({ tone, children }: { tone: "ok" | "warn" | "muted"; children: ReactNode }) {
  const classes = {
    ok: "border-success/40 bg-success/15 text-ink",
    warn: "border-warning/40 bg-warning/10 text-warning",
    muted: "border-hairline bg-surface-card text-muted",
  }[tone];
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${classes}`}>
      {children}
    </span>
  );
}

function DetailRows({ rows }: { rows: DetailRow[] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 rounded-lg border border-hairline bg-canvas p-3 text-xs sm:grid-cols-[10rem_minmax(0,1fr)]">
      {rows.map((row, index) => (
        <div key={`${row.label}-${index}`} className="contents">
          <dt className="text-muted">{row.label}</dt>
          <dd className="min-w-0 break-words font-mono text-ink">{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function OrientationGroup({ section }: { section: DetailSection }) {
  return (
    <div className="space-y-1.5">
      <h5 className="text-[11px] font-semibold uppercase tracking-wider text-muted">{section.title}</h5>
      {section.rows.length > 0 && <DetailRows rows={section.rows} />}
      {section.notes.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-xs text-muted">
          {section.notes.map((note, index) => (
            <li key={`${index}-${note}`} className="break-words">
              {note}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CopyBlock({
  title,
  text,
  onCopy,
}: {
  title: string;
  text: string;
  onCopy: (text: string, label: string) => void;
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted">{title}</span>
        <button
          type="button"
          onClick={() => onCopy(text, title)}
          aria-label={`Copy ${title}`}
          className="inline-flex items-center gap-1 rounded-md border border-hairline bg-surface-soft px-2 py-1 text-xs text-ink hover:bg-surface-card"
        >
          <Copy className="h-3.5 w-3.5" />
          Copy
        </button>
      </div>
      <pre
        tabIndex={0}
        className="max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-hairline bg-canvas p-3 font-mono text-[11px] leading-relaxed text-ink"
      >
        {text}
      </pre>
    </div>
  );
}
