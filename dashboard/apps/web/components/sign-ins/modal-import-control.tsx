"use client";

import { useState } from "react";
import type { ModalImportItem, ModalImportReport } from "@/lib/sign-ins/types";
import { secondaryButton } from "./disclosures";

const SKIP_REASONS: Record<string, string> = {
  in_use: "In use by a sandbox or run",
  no_saved_login: "No saved login",
  no_identity: "No account identity found",
  refused: "Refused by the Sign-in store",
};

function providerTitle(provider: string): string {
  return provider ? `${provider.charAt(0).toUpperCase()}${provider.slice(1)}` : "Provider";
}

function skipText(reason: string | null | undefined): string {
  if (!reason) return "Skipped";
  return SKIP_REASONS[reason] ?? reason.replace(/_/g, " ");
}

function itemLine(item: ModalImportItem, outcome: "imported" | "already_present" | "skipped"): string {
  const label = `${providerTitle(item.provider)} · ${item.volume}`;
  if (outcome === "skipped") return `${label} — ${skipText(item.reason)}`;
  return item.account ? `${label} — ${item.account}` : label;
}

function ReportList({
  heading,
  items,
  outcome,
}: {
  heading: string;
  items: ModalImportItem[];
  outcome: "imported" | "already_present" | "skipped";
}) {
  if (items.length === 0) return null;
  return (
    <div className="space-y-1">
      <h4 className="text-sm font-medium">{heading}</h4>
      <ul className="list-disc space-y-1 pl-5 text-sm text-muted">
        {items.map((item, index) => (
          <li key={`${item.provider}:${item.volume}:${index}`} className="break-words">
            {itemLine(item, outcome)}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The names, volumes, and counts the backend reported; never credential content. */
export function ModalImportReportView({ report }: { report: ModalImportReport }) {
  const { counts } = report;
  return (
    <div role="status" className="space-y-3 rounded-lg border border-hairline bg-canvas p-3 text-sm">
      <p className="font-medium">
        {`Imported ${counts.imported} · Already present ${counts.already_present} · Skipped ${counts.skipped}`}
      </p>
      <ReportList heading="Imported" items={report.imported} outcome="imported" />
      <ReportList heading="Already present" items={report.already_present} outcome="already_present" />
      <ReportList heading="Skipped" items={report.skipped} outcome="skipped" />
    </div>
  );
}

/**
 * The one-time upgrade control on the Codex and Claude tabs: imports saved logins from the configured Modal
 * working volumes and lists what the backend reported. It never receives or shows credential content.
 */
export function ModalImportControl({
  disabled,
  onImport,
}: {
  disabled: boolean;
  onImport: () => Promise<ModalImportReport | null>;
}) {
  const [pending, setPending] = useState(false);
  const [report, setReport] = useState<ModalImportReport | null>(null);

  async function runImport() {
    setPending(true);
    const result = await onImport();
    setPending(false);
    if (result) setReport(result);
  }

  return (
    <section aria-labelledby="modal-login-import" className="space-y-3 rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 id="modal-login-import" className="font-semibold">Saved Modal logins</h3>
          <p className="mt-1 text-sm text-muted">
            Import saved Codex and Claude logins from the configured Modal working volumes once. Only names and counts
            are reported, never credential content.
          </p>
        </div>
        <button type="button" disabled={disabled || pending} onClick={() => void runImport()} className={secondaryButton}>
          Import saved Modal logins
        </button>
      </div>
      {report && <ModalImportReportView report={report} />}
    </section>
  );
}
