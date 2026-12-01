import { describe, expect, it } from "vitest";
import { issueLines, issueWorkspaceName, renderWorkOnIssuesPrompt } from "@/lib/work-on-issues";

const issue = (number: number, title = `Issue ${number}`) => ({
  number,
  title,
  url: `https://github.com/sFactory0/app/issues/${number}`,
});

describe("Work on Issues Template rendering", () => {
  it("lists each issue with number, title and link", () => {
    expect(issueLines([issue(12, " Fix login redirect "), issue(15)])).toBe(
      "- #12 Fix login redirect — https://github.com/sFactory0/app/issues/12\n" +
        "- #15 Issue 15 — https://github.com/sFactory0/app/issues/15",
    );
  });

  it("replaces every {{issues}} placeholder", () => {
    const prompt = renderWorkOnIssuesPrompt("Work on:\n{{issues}}\n\nAgain: {{issues}}\n", [issue(3)]);
    expect(prompt).toBe(
      "Work on:\n- #3 Issue 3 — https://github.com/sFactory0/app/issues/3\n\n" +
        "Again: - #3 Issue 3 — https://github.com/sFactory0/app/issues/3",
    );
  });

  it("appends the list when the template has no placeholder", () => {
    expect(renderWorkOnIssuesPrompt("Fix these.\n", [issue(3)])).toBe(
      "Fix these.\n\n- #3 Issue 3 — https://github.com/sFactory0/app/issues/3",
    );
    expect(renderWorkOnIssuesPrompt("  ", [issue(3)])).toBe("- #3 Issue 3 — https://github.com/sFactory0/app/issues/3");
  });
});

describe("issue workspace names", () => {
  it("names the workspace after the issue numbers", () => {
    expect(issueWorkspaceName([12, 15, 18])).toBe("Issues #12 #15 #18");
  });

  it("stays within 60 characters with a +N more tail", () => {
    const numbers = Array.from({ length: 20 }, (_, i) => 1000 + i);
    const name = issueWorkspaceName(numbers);
    expect(name.length).toBeLessThanOrEqual(60);
    expect(name).toMatch(/^Issues #1000 #1001 .* \+\d+ more$/);
    const shown = name.match(/#\d+/g)?.length ?? 0;
    expect(Number(name.match(/\+(\d+) more$/)?.[1])).toBe(numbers.length - shown);
  });
});
