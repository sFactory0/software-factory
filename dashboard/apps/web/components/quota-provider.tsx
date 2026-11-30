"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { QuotaState } from "@dashboard/types";
import { extractApiError } from "@/lib/format";

interface QuotaContextValue {
  state: QuotaState | null;
  error: string | null;
  busy: boolean;
  refreshing: boolean;
  reload: () => Promise<void>;
  run: (source: "manual" | "check") => Promise<void>;
  setEnabled: (enabled: boolean) => Promise<void>;
  setHistoryPage: (page: number) => Promise<void>;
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
  const [refreshing, setRefreshing] = useState(false);
  const pageRef = useRef(1);
  const requestRef = useRef(0);
  const inFlightRef = useRef<{ page: number; id: number } | null>(null);

  const load = useCallback(async ({ manual = false, force = false }: { manual?: boolean; force?: boolean } = {}) => {
    const page = pageRef.current;
    if (!force && inFlightRef.current?.page === page) return;
    const id = ++requestRef.current;
    inFlightRef.current = { page, id };
    if (manual) setRefreshing(true);
    try {
      const response = await fetch(`/api/quotas?page=${page}`, { cache: "no-store" });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      const next: QuotaState = await response.json();
      if (id !== requestRef.current) return;
      pageRef.current = next.history_page;
      setState(next);
      setError(null);
    } catch (err) {
      if (id === requestRef.current) setError(err instanceof Error ? err.message : "Quota status unavailable");
    } finally {
      if (id === requestRef.current) {
        inFlightRef.current = null;
        setRefreshing(false);
      }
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
      await load({ force: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Quota action failed");
    } finally {
      setBusy(false);
    }
  }, [load]);

  return (
    <QuotaContext.Provider value={{ state, error, busy, refreshing,
      reload: () => load({ manual: true }),
      run: (source) => post("refresh", { source }),
      setEnabled: (enabled) => post("settings", { enabled }),
      setHistoryPage: async (page) => {
        pageRef.current = Math.max(1, page);
        await load({ manual: true });
      },
    }}>
      {children}
    </QuotaContext.Provider>
  );
}
