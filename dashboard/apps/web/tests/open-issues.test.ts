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
} = {}) {
  const open = createOpenIssues({ request });
  return { open, request };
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
