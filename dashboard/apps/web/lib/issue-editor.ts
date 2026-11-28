import { IssueDraftSchema, IssueFieldsSchema, issueFields, type IssueDraft, type IssueFields } from "@dashboard/types";

type Action = "improve" | "publish" | "reconcile" | "discard";
export class IssueApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}
export type IssueRequest = (path: string, body?: unknown) => Promise<unknown>;

export const issueRequest: IssueRequest = async (path, body) => {
  const response = await fetch(`/api/scratchpad/issues${path}`, {
    method: body === undefined ? "GET" : "POST", cache: "no-store",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new IssueApiError(typeof data.detail === "string" ? data.detail : "Issue request failed", response.status);
  return data;
};

interface Backup { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void }
interface EditorState {
  drafts: IssueDraft[]; current: IssueDraft | null; fields: IssueFields | null;
  loaded: boolean; saving: boolean; busy: string; error: string; conflict: boolean;
}
const backupKey = "factory-issue-draft-editor";
const equal = (a: IssueFields, b: IssueFields) => JSON.stringify(issueFields(a)) === JSON.stringify(issueFields(b));

/** Serializes autosaves and preserves local edits across AI results, failures, and reloads. */
export class IssueEditor {
  private view: EditorState = { drafts: [], current: null, fields: null, loaded: false, saving: false, busy: "", error: "", conflict: false };
  private listeners = new Set<() => void>();
  private timer: ReturnType<typeof setTimeout> | undefined;
  private saving: Promise<IssueDraft> | null = null;
  private sequence = 0;
  private backup?: Backup;
  private starting?: Promise<void>;
  constructor(private request: IssueRequest = issueRequest) {}
  snapshot = () => this.view;
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  private set(patch: Partial<EditorState>) {
    this.view = { ...this.view, ...patch };
    this.persist();
    this.listeners.forEach((listener) => listener());
  }
  private persist() {
    try {
      const { current, fields } = this.view;
      if (current && fields && current.status === "draft") {
        this.backup?.setItem(backupKey, JSON.stringify({ id: current.id, version: current.version, record: current, fields }));
      } else if (current) this.backup?.removeItem(backupKey);
    } catch { /* Backend autosave is authoritative; the reload buffer is best effort. */ }
  }
  get dirty() {
    return !!this.view.current && !!this.view.fields && !equal(this.view.current, this.view.fields);
  }
  private accept(record: IssueDraft, replaceFields = true) {
    const drafts = this.view.drafts.filter((d) => d.id !== record.id);
    if (!["published", "discarded"].includes(record.status)) drafts.unshift(record);
    this.set({ current: record, fields: replaceFields ? issueFields(record) : this.view.fields, drafts });
  }
  start(backup?: Backup): Promise<void> {
    this.backup = backup;
    if (this.view.loaded) {
      this.schedule();
      return this.refresh().catch((error) => this.fail(error));
    }
    this.starting ??= this.restore();
    return this.starting;
  }
  private async restore() {
    try {
      let retained: string | null = null;
      try { retained = this.backup?.getItem(backupKey) ?? null; } catch {}
      if (retained) {
        // Make the reload buffer visible even when the backend is temporarily unavailable.
        const cached = JSON.parse(retained);
        if (cached.record) {
          this.set({ current: IssueDraftSchema.parse(cached.record), fields: IssueFieldsSchema.parse(cached.fields) });
        }
      }
      await this.refresh();
      if (retained) {
        const saved = JSON.parse(retained);
        const fields = IssueFieldsSchema.parse(saved.fields);
        const record = IssueDraftSchema.parse(await this.request(`/${encodeURIComponent(saved.id)}`));
        this.accept(record);
        if (record.status === "draft") {
          this.set({ fields, conflict: record.version !== saved.version && !equal(fields, record),
            error: record.version !== saved.version && !equal(fields, record) ? "The saved draft changed. Your local text is preserved; copy it before loading the saved version." : "" });
          this.schedule();
        }
      }
    } catch (error) { this.fail(error); }
    finally { this.set({ loaded: true }); }
  }
  async refresh() {
    const data = await this.request("");
    this.set({ drafts: IssueDraftSchema.array().parse(data) });
  }
  private fail(error: unknown) {
    this.set({ error: error instanceof Error ? error.message : "Issue operation failed",
      conflict: this.view.conflict || (error instanceof IssueApiError && error.status === 409) });
  }
  change(patch: Partial<IssueFields>) {
    if (!this.view.fields || this.view.current?.status !== "draft" || (this.view.busy && this.view.busy !== "improve")) return;
    this.sequence++;
    this.set({ fields: { ...this.view.fields, ...patch } });
    this.schedule();
  }
  private schedule() {
    clearTimeout(this.timer);
    if (this.view.conflict || this.view.busy || !this.dirty) return;
    this.timer = setTimeout(() => { void this.flush().catch(() => {}); }, 500);
  }
  async flush(): Promise<IssueDraft> {
    if (this.saving) { await this.saving; return this.flush(); }
    const { current, fields, conflict } = this.view;
    if (!current || !fields) throw new Error("Choose a draft first");
    if (conflict) throw new Error("Resolve the saved-draft conflict before continuing");
    if (!this.dirty || current.status !== "draft") return current;
    const sequence = this.sequence;
    this.set({ saving: true });
    const task = this.request(`/${current.id}/save`, { version: current.version, fields })
      .then((data) => {
        const saved = IssueDraftSchema.parse(data);
        this.accept(saved, sequence === this.sequence);
        this.set({ error: "" });
        return saved;
      });
    this.saving = task;
    try { await task; }
    catch (error) { this.fail(error); throw error; }
    finally { this.saving = null; this.set({ saving: false }); }
    return this.dirty ? this.flush() : this.view.current!;
  }
  async open(id: string) {
    if (this.view.busy) return;
    this.set({ busy: "open" });
    try {
      if (this.view.current?.status === "draft") await this.flush();
      this.accept(IssueDraftSchema.parse(await this.request(`/${id}`)));
      this.set({ error: "", conflict: false });
    } catch (error) { this.fail(error); }
    finally { this.set({ busy: "" }); this.schedule(); }
  }
  async create(repo: string) {
    if (!repo || this.view.busy) return;
    this.set({ busy: "new" });
    try {
      if (this.view.current?.status === "draft") await this.flush();
      const fields: IssueFields = { repo, kind: "auto", title: "", body: "", raw_text: "", answers: "", acknowledge_unknowns: false };
      this.accept(IssueDraftSchema.parse(await this.request("", fields)));
      this.set({ error: "", conflict: false });
    } catch (error) { this.fail(error); }
    finally { this.set({ busy: "" }); }
  }
  async loadSaved() {
    if (!this.view.current || this.view.busy) return;
    try {
      this.accept(IssueDraftSchema.parse(await this.request(`/${this.view.current.id}`)));
      this.set({ conflict: false, error: "" });
    } catch (error) { this.fail(error); }
  }
  async act(action: Action) {
    if (this.view.busy || !this.view.current) return;
    clearTimeout(this.timer);
    this.set({ busy: action, error: "" });
    try {
      const draft = action === "reconcile" ? this.view.current : await this.flush();
      const sequence = this.sequence;
      const data = await this.request(`/${draft.id}/${action}`, { version: draft.version });
      const result = IssueDraftSchema.parse(data);
      this.accept(result, sequence === this.sequence);
      this.set({ error: result.error || (sequence !== this.sequence ? "AI result skipped because you edited the draft. Your text is preserved; Improve again when ready." : "") });
    } catch (error) {
      this.fail(error);
      if (action === "publish") {
        try {
          const latest = IssueDraftSchema.parse(await this.request(`/${this.view.current!.id}`));
          if (latest.status !== "draft") {
            this.accept(latest);
            this.set({ error: latest.status === "published" ? "" : latest.error || this.view.error });
          }
        } catch { /* Keep the draft and expose reload/recovery instead of retrying creation. */ }
      }
    } finally { this.set({ busy: "" }); this.schedule(); }
  }
  dispose() { clearTimeout(this.timer); }
}
