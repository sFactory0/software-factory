import { describe, expect, it, vi } from "vitest";
import type { OpenIssue, OpenIssuePage } from "@dashboard/types";
import { createOpenIssues, type OpenIssuesRequest } from "@/lib/dashboard/open-issues";
import { deferred } from "./support/render";

const issue = (number: number, labels: string[] = []): OpenIssue => ({
  number,
  title: `Issue ${number}`,
  url: `https://github.com/sFactory0/app/issues/${number}`,
  labels,
  updated_at: "2026-11-30T10:00:00Z",
});
const page = (numbers: number[], next_cursor: string | null = null, repo = "sFactory0/app"): OpenIssuePage => ({
  repo,
  issues: numbers.map((n) => issue(n)),
  next_cursor,
});

function setup({
  request = vi.fn<OpenIssuesRequest>(async () => page([9, 8, 7, 6, 5], "c1")),
  template = "Work on:\n{{issues}}" as string | null,
  accept = true,
} = {}) {
  const notify = vi.fn();
  const builder = { loadIssueWork: vi.fn(async () => accept) };
  const settings = {
    snapshot: () => ({
      settings:
        template === null
          ? null
          : ({ work_on_issues_template: template, work_on_issues_default: "Default {{issues}}" } as never),
      catalog: {
        org: "sFactory0",
        refreshed_at: null,
        repos: [{ full_name: "sFactory0/app", name: "app", owner: "sFactory0", default_branch: "develop" }],
      } as never,
      refreshingRepositories: false,
    }),
  };
  const open = createOpenIssues({ request, builder, settings, notify });
  return { open, request, builder, notify };
}

describe("open issues list", () => {
  it("loads a repository's first five issues and continues with Load more", async () => {
    const request = vi.fn<OpenIssuesRequest>(async (_repo, cursor) =>
      cursor ? page([4, 3], null) : page([9, 8, 7, 6, 5], "c1"),
    );
    const { open } = setup({ request });
    await open.show("sFactory0/app");
    expect(request).toHaveBeenLastCalledWith("sFactory0/app", null);
    expect(open.snapshot()).toMatchObject({ loaded: true, nextCursor: "c1" });
    await open.loadMore();
    expect(request).toHaveBeenLastCalledWith("sFactory0/app", "c1");
    expect(open.snapshot().issues.map((i) => i.number)).toEqual([9, 8, 7, 6, 5, 4, 3]);
    expect(open.snapshot().nextCursor).toBeNull();
    await open.loadMore();
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("ignores an issue that moved onto the next page between loads", async () => {
    const request = vi.fn<OpenIssuesRequest>(async (_repo, cursor) =>
      cursor ? page([5, 4], null) : page([9, 8, 7, 6, 5], "c1"),
    );
    const { open } = setup({ request });
    await open.show("sFactory0/app");
    await open.loadMore();
    expect(open.snapshot().issues.map((i) => i.number)).toEqual([9, 8, 7, 6, 5, 4]);
  });

  it("does not reload the repository it already shows", async () => {
    const { open, request } = setup();
    await open.show("sFactory0/app");
    await open.show("sFactory0/app");
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("drops a slow page for a repository the operator has left", async () => {
    const slow = deferred<OpenIssuePage>();
    const request = vi.fn<OpenIssuesRequest>(async (repo) => (repo === "sFactory0/old" ? slow.promise : page([1], null)));
    const { open } = setup({ request });
    const first = open.show("sFactory0/old");
    await open.show("sFactory0/app");
    slow.resolve(page([99], null, "sFactory0/old"));
    await first;
    expect(open.snapshot()).toMatchObject({ repo: "sFactory0/app", loading: false });
    expect(open.snapshot().issues.map((i) => i.number)).toEqual([1]);
  });

  it("shows a failure and keeps what was loaded", async () => {
    const request = vi.fn<OpenIssuesRequest>(async (_repo, cursor) => {
      if (cursor) throw new Error("GitHub could not list this repository's open issues.");
      return page([9], "c1");
    });
    const { open } = setup({ request });
    await open.show("sFactory0/app");
    await open.loadMore();
    expect(open.snapshot()).toMatchObject({ loading: false, error: "GitHub could not list this repository's open issues." });
    expect(open.snapshot().issues).toHaveLength(1);
  });
});

describe("selecting open issues", () => {
  it("keeps the selection in list order across Load more and Refresh", async () => {
    const request = vi.fn<OpenIssuesRequest>(async (_repo, cursor) =>
      cursor ? page([4, 3], null) : page([9, 8, 7, 6, 5], "c1"),
    );
    const { open } = setup({ request });
    await open.show("sFactory0/app");
    await open.loadMore();
    open.toggle(issue(3));
    open.toggle(issue(8));
    expect(open.snapshot().selected.map((i) => i.number)).toEqual([8, 3]);
    await open.refresh();
    // Issue 3 is no longer loaded after Refresh but stays selected, after the listed ones.
    expect(open.snapshot().issues.map((i) => i.number)).toEqual([9, 8, 7, 6, 5]);
    expect(open.snapshot().selected.map((i) => i.number)).toEqual([8, 3]);
    open.toggle(issue(8));
    expect(open.snapshot().selected.map((i) => i.number)).toEqual([3]);
    open.clearSelection();
    expect(open.snapshot().selected).toEqual([]);
  });

  it("clears the selection when the repository changes", async () => {
    const { open } = setup();
    await open.show("sFactory0/app");
    open.toggle(issue(9));
    await open.show("sFactory0/other");
    expect(open.snapshot().selected).toEqual([]);
    await open.show("");
    expect(open.snapshot()).toMatchObject({ repo: "", issues: [], loaded: false });
  });
});

describe("Open in Builder", () => {
  it("fills the Builder from the template, names the workspace and clears the selection", async () => {
    const { open, builder, notify } = setup();
    await open.show("sFactory0/app");
    open.toggle(issue(7));
    open.toggle(issue(9));
    expect(await open.openInBuilder()).toBe(true);
    expect(builder.loadIssueWork).toHaveBeenCalledWith({
      repo: "sFactory0/app",
      branch: "develop",
      prompt:
        "Work on:\n- #9 Issue 9 — https://github.com/sFactory0/app/issues/9\n" +
        "- #7 Issue 7 — https://github.com/sFactory0/app/issues/7",
      name: "Issues #9 #7",
    });
    expect(open.snapshot().selected).toEqual([]);
    expect(notify).toHaveBeenCalledWith(expect.stringContaining("Loaded 2 issue(s) into the Builder"));
  });

  it("keeps the selection when the operator declines to replace the Builder prompt", async () => {
    const { open } = setup({ accept: false });
    await open.show("sFactory0/app");
    open.toggle(issue(7));
    expect(await open.openInBuilder()).toBe(false);
    expect(open.snapshot().selected).toHaveLength(1);
  });

  it("does nothing without a selection or before Factory Settings load", async () => {
    const empty = setup();
    await empty.open.show("sFactory0/app");
    expect(await empty.open.openInBuilder()).toBe(false);
    expect(empty.builder.loadIssueWork).not.toHaveBeenCalled();

    const loading = setup({ template: null });
    await loading.open.show("sFactory0/app");
    loading.open.toggle(issue(7));
    expect(await loading.open.openInBuilder()).toBe(false);
    expect(loading.builder.loadIssueWork).not.toHaveBeenCalled();
    expect(loading.notify).toHaveBeenCalledWith(expect.stringContaining("still loading"), "error");
  });
});
