"use client";

import { useCallback, useEffect, useState } from "react";
import { ProviderPlanPreviewSchema, type ProviderAttachment, type ProviderPlanPreview } from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import { providerLabel } from "@/lib/provider-ui";

const PROVIDER_ORDER = ["antigravity", "opencode", "codex", "claude"] as const;

function describe(entry: ProviderAttachment): string {
  if (entry.attachment === "host-sign-in") return `Factory Host Sign-in${entry.name ? ` · ${entry.name}` : ""}`;
  if (entry.attachment === "host-accounts") return `${entry.accounts ?? 0} saved Antigravity account${entry.accounts === 1 ? "" : "s"}`;
  if (entry.attachment === "host-key") return "Saved Factory Host key";
  return "Manual sign-in required";
}

export function ProviderPlanPreview({ disabled }: { disabled: boolean }) {
  const [preview, setPreview] = useState<ProviderPlanPreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError("");
    try {
      const response = await fetch("/api/sandboxes/launch-providers", { cache: "no-store", signal });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      const parsed = ProviderPlanPreviewSchema.safeParse(await response.json());
      if (!parsed.success) throw new Error("Could not verify the Provider plan.");
      if (!signal?.aborted) setPreview(parsed.data);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      if (!signal?.aborted) {
        setPreview(null);
        setError(err instanceof Error ? err.message : "Provider plan unavailable.");
      }
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  return <section aria-label="Providers for this sandbox" className="rounded-xl border border-hairline bg-surface-soft p-3 space-y-2 text-xs">
    <div className="flex items-center justify-between gap-2">
      <h4 className="font-medium text-ink">Providers for this sandbox</h4>
      <button type="button" className="text-primary underline disabled:opacity-50" disabled={disabled || loading} onClick={() => void load()}>
        Refresh providers
      </button>
    </div>
    <div aria-live="polite">
      {loading ? <p className="text-muted">Checking Factory Host sign-ins…</p>
        : error ? <p role="alert" className="text-error">{error} Refresh providers before launching.</p>
          : preview && <dl className="space-y-2">
            {PROVIDER_ORDER.map((provider) => {
              const entry = preview.providers[provider];
              if (!entry) return null;
              return <div key={provider}>
                <dt className="font-medium text-ink">{providerLabel(provider)}</dt>
                <dd className="text-muted">{describe(entry)}</dd>
              </div>;
            })}
          </dl>}
    </div>
    <p className="text-muted">Saved Host Sign-ins are reserved for this sandbox when the launch starts.</p>
  </section>;
}
