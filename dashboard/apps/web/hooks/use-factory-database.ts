"use client";

import { useEffect, useMemo, useSyncExternalStore } from "react";
import { factoryDatabaseApi, type FactoryDatabaseApi } from "@/lib/factory-database-api";
import { createFactoryDatabaseStore } from "@/lib/factory-database-store";

/**
 * The Database page's state. The table list loads once when the page opens; everything else loads when the
 * operator asks for it (see the store). The store is created once per mounted page and is never polled.
 */
export function useFactoryDatabase(api: FactoryDatabaseApi = factoryDatabaseApi) {
  const store = useMemo(() => createFactoryDatabaseStore(api), [api]);
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);

  useEffect(() => {
    void store.loadOverview();
  }, [store]);

  return {
    ...snapshot,
    canGoPrevious: snapshot.history.length > 0,
    openTable: store.openTable,
    goNext: store.goNext,
    goPrevious: store.goPrevious,
    refresh: store.refresh,
    loadDetail: store.loadDetail,
    closeDetail: store.closeDetail,
  };
}

export type FactoryDatabaseState = ReturnType<typeof useFactoryDatabase>;
