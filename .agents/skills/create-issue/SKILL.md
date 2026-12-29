---
name: create-issue
description: Publish an authorized design, bug, or decision record as a GitHub issue in the verified target repository, reusing a matching existing record and applying the repository's GitHub Issue type, labels, and dependencies.
---

# Create Issue

Publish caller-supplied work or decision content under [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs).

**Inputs:**

- target repository;
- issue kind and, for an ordinary issue, its GitHub Issue type (`Feature` or `Task`);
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
2. Read supplied origin, blocker and canonical decision records.
   - Deduplicate within the target repository and the caller's relevant scope: direct links and searches for the same behavior, reproduction or decision.
   - Do not triage, relabel or maintain unrelated issues, widen a pending-work selection, or sweep the backlog.
   - Check a relevant closed match when it could already satisfy the work.
3. Reuse a match.
   - For a matching ordinary issue, return its URL and **reused** outcome with remaining work or differences.
   - For batched decisions, deduplicate each question block: return existing canonical references, and publish only the remaining new blocks within the caller's original batch limit.
   - If every block already exists, return **reused** without publication. One matching question never suppresses other new questions.
   - Preserve existing bodies, markers, author text and history; the caller performs any separately authorized update under its maintenance rules.
   - Do not open another issue merely because a fix merged, a question was answered, or the caller changed skills; a post-merge check stays on its origin issue's `## Live checks` section, and no Live Verification Issue is created.

## Prepare the record

### Ordinary design/work issues

- Include the problem and desired outcome, agreed scope and decisions, observable acceptance criteria, relevant diagram and code/ADR evidence, deferred details, dependencies, and remaining live checks and gates.
- Keep routine engineering choices compact with agent attribution, rationale/evidence and remaining outcomes under [decision authority](../../../docs/agents/pending-work.md#decision-authority); do not turn a new routine choice into a decision issue.

### Bug issues

- Include expected and observed behavior, reproduction steps or evidence, origin links, and fix status: fix PR plus merged SHA, remaining repair scope or blocker.
- A live finding retains its exact observed deployed revision/component identity and explicit pending retest, including environment, steps, expected result and required revision/component. A merged fix does not satisfy that retest.
- For Complete Pending Work and Complete Live Verification findings, follow [Bugs found during the run](../../../docs/agents/pending-work.md#bugs-found-during-the-run) for whether to publish; publish one ordinary individual bug issue per accepted defect, never batch bugs into one issue, and do not also submit it through Agent Feedback.

### Live checks

No Live Verification Issue is created ([ADR 0249](../../../docs/adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md)). A post-merge check stays in its origin issue's `## Live checks` section, written with the task records of [post-merge checks](../../../docs/agents/pending-work.md#post-merge-checks).

### Decision issues

- Preserve the canonical schema and routing in [recorded answers and pending questions](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing), [pending decision issues](../../../docs/agents/pending-work.md#pending-question-issues), and [answer recording](../../../docs/agents/pending-work.md#answer-recording).
- Use the caller's complete questions and actual answers/resolutions; if incomplete, return the missing material to that caller rather than inventing it.
- Preserve `<!-- complete-pending-work:follow-up -->`, explicit `Originating PR: #<n>` or `Originating issue: #<n>` links, and `Status: pending`, `Status: answered` or `Status: resolved-by-agent` as applicable.
- Each block retains its numbered question, origin, Mermaid diagram, recommended answer, consequences, links and required outcomes; separate blocks with `---`.
- Only an actual unambiguous operator answer yields `answered`. Agent resolutions retain their attribution, date, choice and rationale/evidence; they are never operator answers. Pending blocks contain no invented answer.
- Honor caller batching:
  - one issue per [conflict](../../../docs/agents/pending-work.md#conflict-check);
  - one issue for a Complete Pending Work run's other new pending questions;
  - or one for new PR-origin answers in a Create Pending Work run.
- Return existing canonical blocks instead of duplicating them.
- New issue-origin answers belong in the originating issue's `<!-- complete-pending-work:recorded-answer -->` section; return that destination for the caller to update.
- Create no answered issue without clear new PR-origin answers, and no pending issue without new unanswered questions.

## Publish, label and return

**Labels:**

- Derive labels from the body and [triage policy](../../../docs/agents/triage-labels.md).
- Create with exactly one of `ready-for-agent` or `blocked`.
- Choose the state and apply applicable cause labels among `needs-operator-decision`, `needs-operator-action`, `waiting-on-issue` and `waiting-for-deployment` per [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates), and never `only-live-verification`, which marks only legacy issues. `approved-action-pending` is never applied at creation: `create-pending-work` applies it when an approval is answered yes. Name any blocking issue(s) in the body.
- Record each [operator action](../../../docs/agents/pending-work.md#operator-actions) in the body.
- For each live check, record the check, environment/revision, expected result, clearing evidence, blocker and required action in the body.
- Never infer completion from labels or a merge.
- Create a missing canonical label (`gh label create`) before publishing.

**Issue type:**

- Derive the GitHub Issue type from the issue kind using the mapping in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md#conventions). For an ordinary design/work issue, require the caller to supply `Feature` or `Task`; if it is missing, return the gap rather than guessing.

**Publish:**

- Create the issue with a REST request via `gh api --method POST repos/<owner>/<repo>/issues --input -`, using a JSON payload with `title`, the exact multiline body file content, explicit `labels`, and the mapped `type` per [`issue-tracker.md`](../../../docs/agents/issue-tracker.md#conventions). Do not pre-query repository Issue types and do not use `gh issue create --type`, which sets the type after creation.
- If GitHub returns HTTP 422, it created no issue; retry the same request once without `type`. If that untyped retry fails, or GitHub returns any other error (not 422), make no further attempt and return **blocked** with GitHub's error.
- Inspect the created issue's returned `type`. If it is absent or differs from the requested type, keep and report that existing issue and the type gap; never retry creation or create a duplicate.
- Add supplied parent/dependency relations after creation using native GitHub relationships or the documented `Part of` / `Blocked by:` fallback. Do not invent dependencies. When an open dependency gates a required part, apply `waiting-on-issue` beside the state label and name the blocking issue(s) in the body.
- For a pending decision, the caller reconciles the open origins and paired PR/issue labels under its authorized scope; creation alone does not finish that maintenance.
- If a command's outcome is uncertain, inspect the relevant records before retrying; never blindly publish twice.

**Return:**

- **created**, **reused**, **blocked**, or **no issue needed**;
- the issue URL or none, verified target repository, GitHub Issue type assigned or missing, labels and dependencies;
- evidence or missing content;
- any remaining caller maintenance.

Do not start implementation or another workflow after publication.
