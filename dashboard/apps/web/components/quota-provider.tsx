"use client";

import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import type { QuotaState } from "@dashboard/types";
import { createQuotaState, type QuotaModule } from "@/lib/quota-state";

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
  const [quotas] = useState<QuotaModule>(() => createQuotaState());
  const view = useSyncExternalStore(quotas.subscribe, quotas.snapshot, quotas.snapshot);
  useEffect(() => quotas.start(), [quotas]);

  return (
    <QuotaContext.Provider value={{
      state: view.state,
      error: view.error,
      busy: view.busy,
      refreshing: view.refreshing,
      reload: quotas.reload,
      run: quotas.run,
      setHistoryPage: quotas.setHistoryPage,
    }}>
      {children}
    </QuotaContext.Provider>
  );
}
