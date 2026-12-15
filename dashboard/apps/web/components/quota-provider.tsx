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
  setHistoryPage: (page: number) => Promise<void>;
}

const QuotaContext = createContext<QuotaContextValue | null>(null);

/** Saved-state reads every 60s when idle and every 2s while a quota run is progressing (ADR 0199 decision 4). */
const QUOTA_IDLE_POLL_MS = 60_000;
const QUOTA_ACTIVE_POLL_MS = 2_000;

export function useQuotas() {
  const context = useContext(QuotaContext);
  if (!context) throw new Error("useQuotas requires QuotaProvider");
  return context;
}

/** The shared quota state when a QuotaProvider is mounted, otherwise null (pages rendered on their own). */
export function useOptionalQuotas() {
  return useContext(QuotaContext);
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
    // Saved quota state is read only while the tab is visible; a hidden tab reads it again when it returns.
    const visible = () => document.visibilityState === "visible";
    const onVisible = () => { if (visible()) void load(); };
    const initial = setTimeout(() => void load(), 0);
    const timer = setInterval(() => { if (visible()) void load(); }, activeRunId ? QUOTA_ACTIVE_POLL_MS : QUOTA_IDLE_POLL_MS);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearTimeout(initial);
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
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
      setHistoryPage: async (page) => {
        pageRef.current = Math.max(1, page);
        await load({ manual: true });
      },
    }}>
      {children}
    </QuotaContext.Provider>
  );
}
