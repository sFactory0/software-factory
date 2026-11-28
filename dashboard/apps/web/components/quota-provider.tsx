"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import type { QuotaState } from "@dashboard/types";
import { extractApiError } from "@/lib/format";

interface QuotaContextValue {
  state: QuotaState | null;
  error: string | null;
  busy: boolean;
  run: (source: "manual" | "check") => Promise<void>;
  setEnabled: (enabled: boolean) => Promise<void>;
}

const QuotaContext = createContext<QuotaContextValue | null>(null);

export function useQuotas() {
  const context = useContext(QuotaContext);
  if (!context) throw new Error("useQuotas requires QuotaProvider");
  return context;
}

export function QuotaProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<QuotaState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const response = await fetch("/api/quotas", { cache: "no-store" });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      setState(await response.json());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Quota status unavailable");
    }
  }, []);

  const activeRunId = state?.active_run?.id;
  useEffect(() => {
    const initial = setTimeout(() => void load(), 0);
    const timer = setInterval(() => void load(), activeRunId ? 2000 : 30000);
    return () => { clearTimeout(initial); clearInterval(timer); };
  }, [load, activeRunId]);

  const post = useCallback(async (path: string, payload: object) => {
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(`/api/quotas/${path}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Quota action failed");
    } finally {
      setBusy(false);
    }
  }, [load]);

  return (
    <QuotaContext.Provider value={{ state, error, busy,
      run: (source) => post("refresh", { source }),
      setEnabled: (enabled) => post("settings", { enabled }),
    }}>
      {children}
    </QuotaContext.Provider>
  );
}
