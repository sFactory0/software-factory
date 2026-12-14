import type {
  ScratchpadCatalogResponse,
  ScratchpadNoteDetailView,
  ScratchpadSaveResponse,
  ScratchpadSection,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import type { Confirm, Notify } from "./feedback";
import { createStore, type Observable } from "./store";

export interface RawDraft {
  title: string;
  content: string;
}

export interface ScratchpadNotesState {
  /** The Raw Notes as the Factory Config Store last listed them. */
  catalog: ScratchpadCatalogResponse;
  loaded: boolean;
  /** A reload from the Factory Config Store is in flight. */
  loading: boolean;
  selectedNotes: Record<ScratchpadSection, ScratchpadNoteDetailView | null>;
  /** The Raw Note being typed; kept while the operator visits other pages. */
  rawDraft: RawDraft;
}

export type SaveRawOutcome = { ok: true } | { ok: false; error: string };

/**
 * Raw Notes in the Scratchpad: the listed notes, the selected note, the draft being typed, and
 * every flow that changes them (reload, select, delete, commit). Raw Notes live in the Factory
 * Config Store on the Factory Host, so a reload reads the host directly (ADR 0211). Callers edit
 * the draft through `editRawDraft`; nothing outside the module writes the selection.
 */
export interface ScratchpadNotes extends Observable<ScratchpadNotesState> {
  /** Load the Raw Notes. Quiet on failure. */
  load(): Promise<void>;
  /** Re-read the Raw Notes from the Factory Config Store, then reconcile the selected note with what changed. */
  reload(): Promise<void>;
  select(section: ScratchpadSection, filename: string): Promise<void>;
  /** Ask first, then delete a note and drop it from the catalog and selection. */
  remove(section: ScratchpadSection, filename: string, title?: string): Promise<void>;
  editRawDraft(patch: Partial<RawDraft>): void;
  /** Commit the draft as a Raw Note, select it, reload the catalog. Never throws. */
  saveRaw(): Promise<SaveRawOutcome>;
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

export function createScratchpadNotes(
  { notify, confirm }: { notify: Notify; confirm: Confirm },
  initial: Partial<ScratchpadNotesState> = {},
): ScratchpadNotes {
  const store = createStore<ScratchpadNotesState>({
    catalog: { raw_directory: "raw", raw: [] },
    loaded: false,
    loading: false,
    selectedNotes: { raw: null },
    rawDraft: { title: "", content: "" },
    ...initial,
  });

  const setSelected = (section: ScratchpadSection, note: ScratchpadNoteDetailView | null) =>
    store.update((s) => ({ ...s, selectedNotes: { ...s.selectedNotes, [section]: note } }));

  async function load() {
    try {
      const res = await fetch("/api/scratchpad/notes", { cache: "no-store" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      store.set({ catalog: (await res.json()) as ScratchpadCatalogResponse, loaded: true });
    } catch (err) {
      console.error("Failed loading Scratchpad notes:", err);
    }
  }

  async function select(section: ScratchpadSection, filename: string) {
    if (!filename) return;
    try {
      const res = await fetch(
        `/api/scratchpad/notes/${encodeURIComponent(filename)}?section=${encodeURIComponent(section)}`,
        { cache: "no-store" },
      );
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      setSelected(section, (await res.json()) as ScratchpadNoteDetailView);
    } catch (err) {
      notify(`Failed loading note: ${message(err)}`, "error");
    }
  }

  async function reload() {
    if (store.snapshot().loading) return;
    store.set({ loading: true });
    try {
      const res = await fetch("/api/scratchpad/notes", { cache: "no-store" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const data = (await res.json()) as ScratchpadCatalogResponse;
      store.set({ catalog: data, loaded: true });

      for (const section of ["raw"] as const) {
        const current = store.snapshot().selectedNotes[section];
        if (!current) continue;
        const match = (data.raw || []).find((item) => item.filename === current.filename);
        if (!match) setSelected(section, null);
        else if (match.sha !== current.sha) await select(section, current.filename);
      }
      notify(`Loaded ${(data.raw || []).length} Raw note(s).`);
    } catch (err) {
      notify(`Scratchpad reload failed: ${message(err)}`, "error");
    } finally {
      store.set({ loading: false });
    }
  }

  async function remove(section: ScratchpadSection, filename: string, title?: string) {
    const displayTitle = title || filename;
    const accepted = await confirm({
      title: "Delete Note",
      message: `Permanently delete "${displayTitle}" from the Raw notes?`,
      confirmLabel: "Delete",
      destructive: true,
    });
    if (!accepted) return;
    try {
      const res = await fetch(
        `/api/scratchpad/notes/${encodeURIComponent(filename)}?section=${encodeURIComponent(section)}`,
        { method: "DELETE" },
      );
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      store.update((s) => ({
        ...s,
        catalog: { ...s.catalog, raw: (s.catalog.raw ?? []).filter((n) => n.filename !== filename) },
        selectedNotes:
          s.selectedNotes[section]?.filename === filename
            ? { ...s.selectedNotes, [section]: null }
            : s.selectedNotes,
      }));
      notify(`Deleted "${displayTitle}".`);
    } catch (err) {
      notify(`Delete failed: ${message(err)}`, "error");
    }
  }

  async function saveRaw(): Promise<SaveRawOutcome> {
    const { rawDraft } = store.snapshot();
    try {
      const res = await fetch("/api/scratchpad/notes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: rawDraft.title.trim(),
          content: rawDraft.content,
          section: "raw",
          mode: "raw",
        }),
      });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const saved = (await res.json()) as ScratchpadSaveResponse;
      store.set({ rawDraft: { title: "", content: "" } });
      setSelected("raw", {
        section: "raw",
        filename: saved.filename,
        slug: saved.slug,
        path: saved.path,
        title: saved.title,
        sha: saved.sha,
        content: saved.content,
      });
      await load();
      notify(`Committed ${saved.path} to the Factory Config Store.`, "success");
      return { ok: true };
    } catch (err) {
      const error = `Failed committing raw note: ${message(err)}`;
      notify(error, "error");
      return { ok: false, error };
    }
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    load,
    reload,
    select,
    remove,
    editRawDraft: (patch) => store.update((s) => ({ ...s, rawDraft: { ...s.rawDraft, ...patch } })),
    saveRaw,
  };
}
