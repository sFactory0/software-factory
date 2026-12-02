import type { SettingsTransferSection } from "@dashboard/types";
import { createStore } from "./dashboard/store";

/** Fields that the backend actually accepted, excluding skipped fields. */
export function importFields(sections: SettingsTransferSection[]): string[] {
  return sections.flatMap((s) =>
    s.fields
      .filter(
        (f) =>
          !s.skipped.some(
            (skip) =>
              skip.field === f.key ||
              skip.field === f.label ||
              (skip.field === "Ping Settings" && f.key.startsWith("ping.")),
          ),
      )
      .map((f) => `${s.id}.${f.key}`),
  );
}

/** One Settings visit: component-owned drafts register resets, operations share a lock. */
export function createSettingsVisit() {
  const store = createStore({ busy: false });
  const drafts = new Map<string, { dirty: boolean; reset: () => void | Promise<void> }>();
  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    register(key: string, draft: { dirty: boolean; reset: () => void | Promise<void> }) {
      drafts.set(key, draft);
      return () => {
        if (drafts.get(key) === draft) drafts.delete(key);
      };
    },
    dirty(keys: string[]) {
      return keys.some((key) => drafts.get(key)?.dirty);
    },
    async clear(keys: string[]) {
      const results = await Promise.allSettled(keys.map((key) => drafts.get(key)?.reset()));
      const failed = results.find((result) => result.status === "rejected");
      if (failed?.status === "rejected") throw failed.reason;
    },
    keys() {
      return [...drafts.keys()];
    },
    async run(action: () => Promise<unknown>) {
      if (store.snapshot().busy) return;
      store.set({ busy: true });
      try {
        await action();
      } finally {
        store.set({ busy: false });
      }
    },
  };
}

/** Resolve hidden drafts before import, then rebase only fields that imported and refreshed. */
export async function applySettingsImport({
  visit,
  sections,
  confirm,
  apply,
  refresh,
}: {
  visit: ReturnType<typeof createSettingsVisit>;
  sections: SettingsTransferSection[];
  confirm: () => Promise<boolean>;
  apply: () => Promise<import("@dashboard/types").SettingsTransferResult | null>;
  refresh: (sections: SettingsTransferSection[]) => Promise<SettingsTransferSection[]>;
}) {
  if (visit.dirty(importFields(sections)) && !(await confirm())) return;
  const result = await apply();
  if (!result) return;
  const accepted = result.sections.filter((s) => s.outcome !== "failed");
  await visit.clear(importFields(await refresh(accepted)));
}
