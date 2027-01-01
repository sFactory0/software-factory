---
name: create-issue
description: Publish an authorized design, work, or bug record as a GitHub issue in the verified target repository, reusing a matching existing record and applying the repository's GitHub Issue type, labels, and dependencies.
---

# Create Issue

Publish caller-supplied work content under [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs).

**Inputs:**

- target repository;
- issue kind;
- agreed content/evidence;
- origin and dependency links;
- relevant deduplication scope;
- explicit publication authorization.

**Authorization:**

- An explicit user request to create the issue supplies publication authorization; design agreement alone does not.
- If authorization or required content is missing, return a draft and the gap without publishing.

**Read first:** [`issue-tracker.md`](../../../docs/agents/issue-tracker.md), [`triage-labels.md`](../../../docs/agents/triage-labels.md), the applicable glossary and ADRs, and the relevant sections of the shared [pending-work contract](../../../docs/agents/pending-work.md).

**Limits:**

- This skill publishes records; it does not implement, merge, deploy, decide new scope, invent operator answers, close issues, or overwrite an existing record.
- Caller-specific selection and maintenance limits still apply.

## Verify the destination and reuse existing records

1. Inspect `git remote -v` and `gh repo view --json nameWithOwner` from the intended checkout.
   - Verify that the destination is the user's own intended repository; a fork may default to its upstream.
   - Use explicit `--repo <owner>/<repo>` for subsequent `gh` operations.
   - If the verified destination differs from the authorized one or ownership remains uncertain, stop publication and return the discrepancy; follow the issue-tracker policy for resolving it.
2. Read supplied origin, blocker, and existing canonical records.
   - Deduplicate within the target repository and the caller's relevant scope: direct links and searches for the same behavior or reproduction.
   - Do not triage, relabel or maintain unrelated issues, widen a pending-work selection, or sweep the backlog.
   - Check a relevant closed match when it could already satisfy the work.
3. Reuse a match.
   - For a matching ordinary issue, return its URL and **reused** outcome with remaining work or differences.
   - If every item already exists, return **reused** without publication.
   - Preserve existing bodies, markers, author text and history; the caller performs any separately authorized update under its maintenance rules.
   - Do not open another issue merely because a fix merged, a question was answered, or the caller changed skills; a post-merge check stays on its origin issue's `## Live checks` section.

## Prepare the record

### Ordinary design/work issues

- Include the problem and desired outcome, agreed scope and decisions, observable acceptance criteria, relevant diagram and code/ADR evidence, deferred details, dependencies, and remaining live checks and gates.
- Keep routine engineering choices compact with agent attribution, rationale/evidence and remaining outcomes under [decision authority](../../../docs/agents/pending-work.md#decision-authority); do not turn a new routine choice into a decision issue.

### Bug issues

- Include expected and observed behavior, reproduction steps or evidence, origin links, and fix status: fix PR plus merged SHA, remaining repair scope or blocker.
- A live finding retains its exact observed deployed revision/component identity and explicit pending retest, including environment, steps, expected result and required revision/component. A merged fix does not satisfy that retest.
- For `complete-pending-work` findings in either phase and `list-operator-decisions` findings (evidenced, actionable defects outside code scope; filed bugs wait for a later `complete-pending-work` run), follow [Bugs found during the run](../../../docs/agents/pending-work.md#bugs-found-during-the-run) for whether to publish; publish one ordinary individual bug issue per accepted defect, never batch bugs into one issue, include no secrets or private details, and do not also submit it through Agent Feedback. Do not create decision issues for single-item operator questions, approvals, or steps (the only exception is `list-operator-decisions` creating a standalone or cross-item decision issue with no single owning open item).

### Live checks

A post-merge check stays in its origin issue's `## Live checks` section ([ADR 0249](../../../docs/adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md)), written with the task records of [post-merge checks](../../../docs/agents/pending-work.md#post-merge-checks).

### Existing decision records

- New operator questions, approvals, and operator steps are recorded in the body of the item they gate under [Operator requests and list-operator-decisions](../../../docs/agents/pending-work.md#operator-requests-and-list-operator-decisions). `complete-pending-work` and `reconcile-work-items` never create decision issues, and separate *answer* issues are always prohibited. As a narrow exception ([ADR 0254](../../../docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md)), `list-operator-decisions` may create a separate decision issue via `create-issue` (carrying `<!-- complete-pending-work:follow-up -->`, `needs-operator`, and any `Originating PR:`/`Originating issue:` links) **only** for standalone or cross-item decisions with no single owning open item; single-item requests stay in the originating item body.
- Existing open decision issues remain valid until their outcomes close. Preserve the canonical schema and routing in [recorded answers, operator requests, and routing](../../../docs/agents/pending-work.md#recorded-answers-operator-requests-and-routing): `<!-- complete-pending-work:follow-up -->`, `<!-- complete-pending-work:recorded-answer -->`, explicit `Originating PR: #<n>` or `Originating issue: #<n>` links, and `Status: pending`, `Status: answered` or `Status: resolved-by-agent`.
- Each existing block retains its numbered question, origin, Mermaid diagram, recommended answer, consequences, links and required outcomes; separate blocks with `---`. Only an actual unambiguous operator answer yields `answered`; agent resolutions retain attribution, date, choice and rationale/evidence; pending blocks contain no invented answer.
- If `complete-pending-work`, `reconcile-work-items`, or another caller requests a decision-shaped record for a single owning open item (or any caller requests a separate answer issue), return that a new decision issue is not created under the current workflow and point to the item body or existing canonical record instead. For `list-operator-decisions` alone, publish a separate decision issue only for a standalone or cross-item decision with no single owning open item.

## Publish, label and return

**Labels:**

- Derive labels from the body and [triage policy](../../../docs/agents/triage-labels.md).
- Create with `ready-for-agent` when at least one part is startable; omit `ready-for-agent` when nothing can start and apply the applicable cause label(s).
- Choose applicable cause labels among `needs-operator`, `waiting-on-issue` and `waiting-for-deployment` per [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates). `approved-action-pending` is never applied at creation: `complete-pending-work` or `list-operator-decisions` applies it via `reconcile-work-items` when a recorded approval is yes. Name any blocking issue(s) in the body.
- Record each [operator action](../../../docs/agents/pending-work.md#operator-actions) in the body.
- For each live check, record the check, environment/revision, expected result, clearing evidence, blocker and required action in the body.
- Never infer completion from labels or a merge.
- Create a missing canonical label (`gh label create`) before publishing.

**Issue type:**

- Choose the GitHub Issue type yourself from the issue kind and content using the mapping in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md#conventions). Never ask the caller or operator to choose between `Feature` and `Task`; pick the best fit and report it with the created issue.

**Publish:**

- Create the issue with a REST request via `gh api --method POST repos/<owner>/<repo>/issues --input -`, using a JSON payload with `title`, the exact multiline body file content, explicit `labels`, and the mapped `type` per [`issue-tracker.md`](../../../docs/agents/issue-tracker.md#conventions). Do not pre-query repository Issue types and do not use `gh issue create --type`, which sets the type after creation.
- If GitHub returns HTTP 422, it created no issue; retry the same request once without `type`. If that untyped retry fails, or GitHub returns any other error (not 422), make no further attempt and return **blocked** with GitHub's error.
- Inspect the created issue's returned `type`. If it is absent or differs from the requested type, keep and report that existing issue and the type gap; never retry creation or create a duplicate.
- Add supplied parent/dependency relations after creation using native GitHub relationships or the documented `Part of` / `Blocked by:` fallback. Do not invent dependencies. When an open dependency gates a required part, apply `waiting-on-issue` (beside `ready-for-agent` when another part is startable, or alone when nothing can start) and name the blocking issue(s) in the body.
- For a new or answered operator request recorded in an item body, the caller reconciles that item and any paired PR/issue labels under its authorized scope; creation alone does not finish that maintenance.
- If a command's outcome is uncertain, inspect the relevant records before retrying; never blindly publish twice.

**Return:**

- **created**, **reused**, **blocked**, or **no issue needed**;
- the issue URL or none, verified target repository, GitHub Issue type assigned or missing, labels and dependencies;
- evidence or missing content;
- any remaining caller maintenance.

Do not start implementation or another workflow after publication.
