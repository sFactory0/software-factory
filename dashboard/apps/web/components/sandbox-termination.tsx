import type { SandboxTermination } from "@dashboard/types";
import { formatDate, formatTimeout } from "@/lib/format";

export interface TerminationEvidenceFallback {
  exitCode?: number | null;
  timeoutSecs?: number | null;
  createdAt?: string | null;
  backend?: SandboxTermination["backend"];
}

export function terminationReasonLabel(reason: SandboxTermination["reason"]): string {
  switch (reason) {
    case "operator_terminated":
      return "Terminated by operator";
    case "lifetime_reached":
      return "Lifetime reached";
    case "unknown":
    default:
      return "Unknown";
  }
}

export function terminationBackendLabel(backend: SandboxTermination["backend"]): string {
  if (backend === "modal") return "Modal";
  if (backend === "openshell") return "OpenShell";
  if (backend === "docker") return "Docker Cloud";
  return "backend";
}

export function terminationSourceLabel(
  source: SandboxTermination["source"],
  backend: SandboxTermination["backend"],
): string {
  if (source === "factory") return "Recorded by Factory Backend";
  return `Observed from ${terminationBackendLabel(backend)}`;
}

export function terminationEvidence(
  termination: SandboxTermination,
  fallback: TerminationEvidenceFallback = {},
): string[] {
  const lines: string[] = [];

  if (termination.stopped_at) {
    lines.push(`Stopped ${formatDate(termination.stopped_at)}`);
  } else {
    lines.push(`Detected stopped ${formatDate(termination.observed_at)}`);
  }

  const exitCode = termination.exit_code ?? fallback.exitCode;
  if (exitCode !== null && exitCode !== undefined) {
    lines.push(`Exit code ${exitCode}`);
  }

  const timeoutSecs = termination.timeout_secs ?? fallback.timeoutSecs;
  if (timeoutSecs) {
    lines.push(`Lifetime: ${formatTimeout(timeoutSecs)}`);
  }

  const createdAt = termination.created_at ?? fallback.createdAt;
  if (createdAt) {
    lines.push(`Started ${formatDate(createdAt)}`);
  }

  const backend = termination.backend ?? fallback.backend;
  lines.push(terminationSourceLabel(termination.source, backend));

  return lines;
}

/** Compact reason and evidence for a stopped sandbox; never claims a cause the evidence does not support. */
export function SandboxTermination({
  termination,
  exitCode,
  timeoutSecs,
  createdAt,
  backend,
}: {
  termination: SandboxTermination;
} & TerminationEvidenceFallback) {
  const reason = terminationReasonLabel(termination.reason);
  const evidence = terminationEvidence(termination, { exitCode, timeoutSecs, createdAt, backend });
  const unknown = termination.reason === "unknown";

  return (
    <div
      data-testid="sandbox-termination"
      data-reason={termination.reason}
      className="space-y-1 font-sans text-xs"
    >
      <div className={unknown ? "font-medium text-muted" : "font-medium text-ink"}>{reason}</div>
      <div className="space-y-0.5 text-[11px] leading-snug text-muted">
        {evidence.map((line) => (
          <div key={line}>{line}</div>
        ))}
      </div>
    </div>
  );
}
