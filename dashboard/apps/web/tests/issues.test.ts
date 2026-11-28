import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { issueFields, type IssueDraft } from "@dashboard/types";
import { IssueDraftForm } from "@/components/scratchpad/issue-form";
import { IssueApiError, IssueEditor, type IssueRequest } from "@/lib/issue-editor";

const base: IssueDraft = {
  id: "draft-1", repo: "owner/app", kind: "bug", raw_text: "Login fails", title: "Login failure", body: "## Bug\nDetails",
  answers: "", acknowledge_unknowns: false, version: 1, status: "draft", improved: true,
  questions: [], model: "primary", template: "bug.md", updated_at: "2026-11-28T12:00:00Z",
  attempt_id: null, issue_url: null, issue_number: null, error: null,
};
const editors: IssueEditor[] = [];
afterEach(() => { editors.forEach((editor) => editor.dispose()); editors.length = 0; });
function editorWith(request: IssueRequest) {
  const editor = new IssueEditor(request);
  editors.push(editor);
  return editor;
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}
class Buffer {
  data = new Map<string, string>();
  getItem(key: string) { return this.data.get(key) ?? null; }
  setItem(key: string, value: string) { this.data.set(key, value); }
  removeItem(key: string) { this.data.delete(key); }
}

describe("Issue draft editor", () => {
  it("serializes overlapping saves and keeps text typed during a save", async () => {
    let remote = { ...base };
    const firstSave = deferred<void>();
    let saves = 0;
    const request: IssueRequest = async (path, payload) => {
      if (!path) return [remote];
      if (path.endsWith("/save")) {
        const data = payload as { version: number; fields: ReturnType<typeof issueFields> };
        if (++saves === 1) await firstSave.promise;
        expect(data.version).toBe(remote.version);
        remote = { ...remote, ...data.fields, version: remote.version + 1 };
      }
      return remote;
    };
    const editor = editorWith(request);
    await editor.start(); await editor.open(base.id);
    editor.change({ body: "First edit" });
    const save = editor.flush();
    editor.change({ body: "Latest edit" });
    const second = editor.flush();
    firstSave.resolve();
    await Promise.all([save, second]);
    expect(remote.body).toBe("Latest edit");
    expect(editor.snapshot().fields?.body).toBe("Latest edit");
    expect(saves).toBe(2);
    expect(editor.dirty).toBe(false);
  });

  it("does not overwrite local edits with a late AI response", async () => {
    let remote = { ...base };
    const ai = deferred<IssueDraft>();
    const request = vi.fn<IssueRequest>(async (path, payload) => {
      if (!path) return [remote];
      if (path.endsWith("/improve")) return ai.promise;
      if (path.endsWith("/save")) {
        const fields = (payload as { fields: ReturnType<typeof issueFields> }).fields;
        remote = { ...remote, ...fields, version: remote.version + 1 };
      }
      return remote;
    });
    const editor = editorWith(request);
    await editor.start(); await editor.open(base.id);
    const improving = editor.act("improve");
    await vi.waitFor(() => expect(request.mock.calls.some(([path]) => path.endsWith("/improve"))).toBe(true));
    editor.change({ body: "User edit while AI runs" });
    remote = { ...remote, version: 2, body: "AI rewrite" };
    ai.resolve(remote);
    await improving;
    expect(editor.snapshot().fields?.body).toBe("User edit while AI runs");
    expect(editor.snapshot().error).toContain("AI result skipped");
    await editor.flush();
    expect(remote.body).toBe("User edit while AI runs");
  });

  it("preserves unsaved text on a conflict and after reloading the page", async () => {
    const buffer = new Buffer();
    const remote = { ...base };
    const request: IssueRequest = async (path) => {
      if (!path) return [remote];
      if (path.endsWith("/save")) throw new IssueApiError("Draft changed", 409);
      return remote;
    };
    const editor = editorWith(request);
    await editor.start(buffer); await editor.open(base.id);
    editor.change({ title: "My unsaved title", answers: "My answers" });
    remote.version = 2;
    await expect(editor.flush()).rejects.toThrow("Draft changed");
    expect(editor.snapshot().conflict).toBe(true);
    const reloaded = editorWith(request);
    await reloaded.start(buffer);
    expect(reloaded.snapshot().fields?.title).toBe("My unsaved title");
    expect(reloaded.snapshot().fields?.answers).toBe("My answers");
    expect(reloaded.snapshot().conflict).toBe(true);
    await reloaded.loadSaved();
    expect(reloaded.snapshot().fields?.title).toBe(base.title);
    expect(reloaded.snapshot().conflict).toBe(false);
  });

  it("retains a draft through model failure and removes it only after confirmed creation", async () => {
    let remote = { ...base };
    let failModel = true;
    const request: IssueRequest = async (path) => {
      if (!path) return [remote];
      if (path.endsWith("/improve") && failModel) throw new IssueApiError("Primary model unavailable", 502);
      if (path.endsWith("/publish")) remote = { ...remote, version: 2, status: "unknown" };
      if (path.endsWith("/reconcile")) remote = { ...remote, version: 3, status: "published", issue_number: 7, issue_url: "https://github.com/owner/app/issues/7" };
      return remote;
    };
    const editor = editorWith(request);
    await editor.start(); await editor.open(base.id);
    await editor.act("improve");
    expect(editor.snapshot().fields?.body).toBe(base.body);
    expect(editor.snapshot().error).toContain("Primary model unavailable");
    failModel = false;
    await editor.act("publish");
    expect(editor.snapshot().drafts).toHaveLength(1);
    editor.change({ body: "Cannot edit reserved content" });
    expect(editor.snapshot().fields?.body).toBe(base.body);
    await editor.act("reconcile");
    expect(editor.snapshot().drafts).toHaveLength(0);
    expect(editor.snapshot().current?.issue_number).toBe(7);
  });
  it("resumes the editor session on navigation and exposes the recovery copy during an outage", async () => {
    const buffer = new Buffer();
    let offline = false;
    const request: IssueRequest = async (path) => {
      if (offline) throw new IssueApiError("Backend unavailable", 502);
      return path ? base : [base];
    };
    const editor = editorWith(request);
    await editor.start(buffer); await editor.open(base.id);
    editor.change({ body: "Unsaved recovery content" });
    await editor.start(buffer); // Re-entering the section uses the same provider-owned session.
    expect(editor.snapshot().fields?.body).toBe("Unsaved recovery content");
    editor.dispose();
    offline = true;
    const reloaded = editorWith(request);
    await reloaded.start(buffer);
    expect(reloaded.snapshot().fields?.body).toBe("Unsaved recovery content");
    expect(reloaded.snapshot().error).toContain("Backend unavailable");
  });
  it("recovers a confirmed publication after a lost HTTP response without leaving a failure banner", async () => {
    let remote = { ...base };
    const request: IssueRequest = async (path) => {
      if (!path) return [remote];
      if (path.endsWith("/publish")) {
        remote = { ...remote, status: "published", issue_number: 8, issue_url: "https://github.com/owner/app/issues/8" };
        throw new IssueApiError("Connection lost", 502);
      }
      return remote;
    };
    const editor = editorWith(request);
    await editor.start(); await editor.open(base.id); await editor.act("publish");
    expect(editor.snapshot().current?.status).toBe("published");
    expect(editor.snapshot().error).toBe("");
    expect(editor.snapshot().drafts).toHaveLength(0);
  });
});

function render(record: IssueDraft, patch = {}) {
  return renderToStaticMarkup(createElement(IssueDraftForm, {
    draft: record, fields: { ...issueFields(record), ...patch }, repos: [{ full_name: "owner/app" }],
    busy: "", saving: false, dirty: false, conflict: false, onChange: () => {}, onAct: () => {},
  }));
}
function creationDisabled(html: string) {
  return /<button[^>]*\sdisabled=""[^>]*>Create GitHub issue<\/button>/.test(html);
}
describe("Issue review form", () => {
  it("requires improvement, target review, and explicit acknowledgment of unknown facts", () => {
    expect(creationDisabled(render({ ...base, improved: false }))).toBe(true);
    expect(creationDisabled(render(base, { repo: "owner/other" }))).toBe(true);
    expect(creationDisabled(render({ ...base, questions: ["Which browser?"] }))).toBe(true);
    const acknowledged = render({ ...base, questions: ["Which browser?"] }, { acknowledge_unknowns: true });
    expect(creationDisabled(acknowledged)).toBe(false);
    expect(acknowledged).toContain("Unknown / not confirmed: Which browser?");
    expect(creationDisabled(render(base))).toBe(false);
  });
  it("renders Markdown safely and blocks a second creation while the result is uncertain", () => {
    const html = render({ ...base, status: "unknown", body: "## Actual behavior\n<script>alert(1)</script>\n\n[bad](javascript:alert(1))" });
    expect(html).toContain("<h2>Actual behavior</h2>");
    expect(html).not.toContain("<script>");
    expect(html).not.toContain('href="javascript:');
    expect(html).toContain("Check GitHub again");
    expect(creationDisabled(html)).toBe(true);
    expect(html).not.toContain("software-factory-issue-draft");
  });
});
