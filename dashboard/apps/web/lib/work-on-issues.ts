import type { OpenIssue } from "@dashboard/types";

/** Where the selected issues go in the Work on Issues Template (ADR 0123). */
export const ISSUES_PLACEHOLDER = "{{issues}}";

/** The Factory Backend shortens workspace titles beyond this, so the name stays within it. */
const MAX_WORKSPACE_NAME = 60;

type IssueRef = Pick<OpenIssue, "number" | "title" | "url">;

/** One line per issue: `- #12 Fix login redirect — https://github.com/owner/repo/issues/12`. */
export function issueLines(issues: IssueRef[]): string {
  return issues.map((issue) => `- #${issue.number} ${issue.title.trim()} — ${issue.url}`).join("\n");
}

/**
 * The Builder prompt for the selected issues: every `{{issues}}` in the template becomes the
 * issue list, or the list is appended when the template has no placeholder.
 */
export function renderWorkOnIssuesPrompt(template: string, issues: IssueRef[]): string {
  const lines = issueLines(issues);
  const body = template.trim();
  if (body.includes(ISSUES_PLACEHOLDER)) return body.split(ISSUES_PLACEHOLDER).join(lines);
  return body ? `${body}\n\n${lines}` : lines;
}

/**
 * The Builder Workspace name for the selected issues, e.g. `Issues #12 #15 #18`. It also names
 * the workspace branch, so numbers that do not fit become a `+N more` tail.
 */
export function issueWorkspaceName(numbers: number[]): string {
  let name = "Issues";
  for (let i = 0; i < numbers.length; i++) {
    const next = `${name} #${numbers[i]}`;
    const left = numbers.length - i - 1;
    if ((left > 0 ? `${next} +${left} more` : next).length > MAX_WORKSPACE_NAME) {
      return `${name} +${numbers.length - i} more`;
    }
    name = next;
  }
  return name;
}
