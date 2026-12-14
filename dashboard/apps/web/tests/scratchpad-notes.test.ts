import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  ScratchpadCatalogResponse,
  ScratchpadNoteDetailView,
  ScratchpadNoteSummaryView,
} from "@dashboard/types";
import { createScratchpadNotes } from "@/lib/dashboard/scratchpad-notes";
import { deferred } from "./support/render";

const summary = (filename: string, sha = "sha-1"): ScratchpadNoteSummaryView => ({
  section: "raw",
  filename,
  slug: filename.replace(/\.md$/, ""),
  path: `raw/${filename}`,
  title: filename.replace(/\.md$/, ""),
  sha,
  size: 10,
});
const detail = (filename: string, sha = "sha-1", content = "body"): ScratchpadNoteDetailView => ({
  section: "raw",
  filename,
  slug: filename.replace(/\.md$/, ""),
  path: `raw/${filename}`,
  title: filename.replace(/\.md$/, ""),
  sha,
  content,
});
const catalog = (...raw: ScratchpadNoteSummaryView[]): ScratchpadCatalogResponse => ({
  raw_directory: "raw",
  raw,
});

function setup(initial = {}, accept = true) {
  const notify = vi.fn();
  const confirm = vi.fn(async () => accept);
  const notes = createScratchpadNotes({ notify, confirm }, initial);
  return { notify, confirm, notes };
}

afterEach(() => vi.unstubAllGlobals());

describe("Scratchpad catalog", () => {
  it("loads the saved catalog quietly, and stays empty when that fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal("fetch", vi.fn(async () => Response.json(catalog(summary("a.md")))));
    const { notes, notify } = setup();
    await notes.load();
    expect(notes.snapshot()).toMatchObject({ loaded: true, catalog: { raw: [expect.objectContaining({ filename: "a.md" })] } });

    vi.stubGlobal("fetch", vi.fn(async () => new Response("boom", { status: 500 })));
    const failing = setup();
    await failing.notes.load();
    expect(failing.notes.snapshot().loaded).toBe(false);
    expect(notify).not.toHaveBeenCalled();
  });

  it("reloads the Raw Notes from the Factory Config Store once at a time and reports how many loaded", async () => {
    const reply = deferred<Response>();
    const fetchMock = vi.fn(() => reply.promise);
    vi.stubGlobal("fetch", fetchMock);
    const { notes, notify } = setup();
    const first = notes.reload();
    expect(notes.snapshot().loading).toBe(true);
    await notes.reload();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    reply.resolve(Response.json(catalog(summary("a.md"), summary("b.md"))));
    await first;
    expect(notes.snapshot()).toMatchObject({ loading: false, loaded: true });
    expect(notify).toHaveBeenCalledWith("Loaded 2 Raw note(s).");
  });

  it("reconciles the selected note: dropped when gone, reloaded when changed, kept when the same", async () => {
    const fetchMock = vi.fn(async (url: string) =>
      url.startsWith("/api/scratchpad/notes/changed.md")
        ? Response.json(detail("changed.md", "sha-2", "new body"))
        : Response.json(catalog(summary("changed.md", "sha-2"), summary("same.md", "sha-1"))),
    );
    vi.stubGlobal("fetch", fetchMock);

    const gone = setup({ selectedNotes: { raw: detail("gone.md") } });
    await gone.notes.reload();
    expect(gone.notes.snapshot().selectedNotes.raw).toBeNull();

    const changed = setup({ selectedNotes: { raw: detail("changed.md", "sha-1", "old body") } });
    await changed.notes.reload();
    expect(changed.notes.snapshot().selectedNotes.raw?.content).toBe("new body");

    const same = setup({ selectedNotes: { raw: detail("same.md", "sha-1", "kept") } });
    await same.notes.reload();
    expect(same.notes.snapshot().selectedNotes.raw?.content).toBe("kept");
  });

  it("reports a failed reload and leaves the notes alone", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "The Factory Config Store could not be used." }, { status: 502 })));
    const { notes, notify } = setup({ catalog: catalog(summary("a.md")) });
    await notes.reload();
    expect(notes.snapshot().catalog.raw).toHaveLength(1);
    expect(notes.snapshot().loading).toBe(false);
    expect(notify).toHaveBeenCalledWith("Scratchpad reload failed: The Factory Config Store could not be used.", "error");
  });
});

describe("selecting and deleting notes", () => {
  it("selects a note's detail, and toasts when it cannot be loaded", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      url.includes("a.md") ? Response.json(detail("a.md")) : Response.json({ detail: "Not found" }, { status: 404 }),
    ));
    const { notes, notify } = setup();
    await notes.select("raw", "a.md");
    expect(notes.snapshot().selectedNotes.raw?.filename).toBe("a.md");
    await notes.select("raw", "missing.md");
    expect(notes.snapshot().selectedNotes.raw?.filename).toBe("a.md");
    expect(notify).toHaveBeenCalledWith("Failed loading note: Not found", "error");
    await notes.select("raw", "");
    expect(notify).toHaveBeenCalledTimes(1);
  });

  it("does nothing when the operator declines the confirmation", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { notes, confirm } = setup({ catalog: catalog(summary("a.md")) }, false);
    await notes.remove("raw", "a.md", "My note");
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ destructive: true, message: 'Permanently delete "My note" from the Raw notes?' }));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(notes.snapshot().catalog.raw).toHaveLength(1);
  });

  it("deletes, drops the note from the catalog, and clears the selection only if it was that note", async () => {
    const fetchMock = vi.fn(async () => Response.json({ section: "raw", filename: "a.md", path: "raw/a.md", deleted: true }));
    vi.stubGlobal("fetch", fetchMock);
    const { notes, notify } = setup({
      catalog: catalog(summary("a.md"), summary("b.md")),
      selectedNotes: { raw: detail("a.md") },
    });
    await notes.remove("raw", "a.md");
    expect(fetchMock).toHaveBeenCalledWith("/api/scratchpad/notes/a.md?section=raw", { method: "DELETE" });
    expect(notes.snapshot().catalog.raw.map((n) => n.filename)).toEqual(["b.md"]);
    expect(notes.snapshot().selectedNotes.raw).toBeNull();
    expect(notify).toHaveBeenCalledWith('Deleted "a.md".');

    const other = setup({ catalog: catalog(summary("a.md"), summary("b.md")), selectedNotes: { raw: detail("b.md") } });
    await other.notes.remove("raw", "a.md");
    expect(other.notes.snapshot().selectedNotes.raw?.filename).toBe("b.md");
  });

  it("keeps the note and reports a failed delete", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "Locked" }, { status: 409 })));
    const { notes, notify } = setup({ catalog: catalog(summary("a.md")) });
    await notes.remove("raw", "a.md");
    expect(notes.snapshot().catalog.raw).toHaveLength(1);
    expect(notify).toHaveBeenCalledWith("Delete failed: Locked", "error");
  });
});

describe("the Raw Note draft", () => {
  it("merges edits into the draft", () => {
    const { notes } = setup();
    notes.editRawDraft({ title: "T" });
    notes.editRawDraft({ content: "C" });
    expect(notes.snapshot().rawDraft).toEqual({ title: "T", content: "C" });
  });

  it("commits the draft verbatim, selects the saved note, clears the draft and reloads the catalog", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (init?.method === "POST") {
        return Response.json({ ...detail("idea.md", "sha-9", "  raw body\n"), size: 11 });
      }
      return Response.json(catalog(summary("idea.md", "sha-9")));
    }));
    const { notes, notify } = setup({ rawDraft: { title: "  Idea  ", content: "  raw body\n" } });
    expect(await notes.saveRaw()).toEqual({ ok: true });
    const post = calls.find((c) => c.init?.method === "POST");
    expect(JSON.parse(String(post?.init?.body))).toEqual({ title: "Idea", content: "  raw body\n", section: "raw", mode: "raw" });
    expect(notes.snapshot()).toMatchObject({
      rawDraft: { title: "", content: "" },
      selectedNotes: { raw: { filename: "idea.md", sha: "sha-9" } },
      catalog: { raw: [expect.objectContaining({ filename: "idea.md" })] },
    });
    expect(notify).toHaveBeenCalledWith("Committed raw/idea.md to the Factory Config Store.", "success");
  });

  it("keeps the draft and returns the failure when the commit fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "Branch protected" }, { status: 403 })));
    const { notes, notify } = setup({ rawDraft: { title: "", content: "keep me" } });
    const outcome = await notes.saveRaw();
    expect(outcome).toEqual({ ok: false, error: "Failed committing raw note: Branch protected" });
    expect(notes.snapshot().rawDraft.content).toBe("keep me");
    expect(notify).toHaveBeenCalledWith("Failed committing raw note: Branch protected", "error");
  });
});
