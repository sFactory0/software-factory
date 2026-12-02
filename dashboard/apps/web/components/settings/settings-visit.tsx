"use client";

import { createContext, useContext, useEffect, useState, useSyncExternalStore } from "react";
import { createSettingsVisit } from "@/lib/settings-visit";

const Visit = createContext<ReturnType<typeof createSettingsVisit> | null>(null);
export const useSettingsVisit = () => useContext(Visit);
const direct = async (action: () => Promise<unknown>) => {
  await action();
};
export const useSettingsOperation = () => useSettingsVisit()?.run ?? direct;

export function useSettingsDraft(key: string, dirty: boolean, reset: () => void | Promise<void>) {
  const visit = useSettingsVisit();
  useEffect(() => visit?.register(key, { dirty, reset }), [visit, key, dirty, reset]);
}

export function SettingsVisit({ children }: { children: React.ReactNode }) {
  const [visit] = useState(createSettingsVisit);
  return <Visit.Provider value={visit}>{children}</Visit.Provider>;
}

export function SettingsPanel({ selected, id, children }: { selected: string; id: string; children: React.ReactNode }) {
  const visit = useSettingsVisit();
  const busy = useSyncExternalStore(
    visit!.subscribe,
    () => visit!.snapshot().busy,
    () => false,
  );
  return (
    <div hidden={selected !== id} data-settings-panel={id}>
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        {children}
      </fieldset>
    </div>
  );
}
