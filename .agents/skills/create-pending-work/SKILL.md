---
name: create-pending-work
description: Triage the newest work items, resolve conflicts among them, record operator decisions, and mark each unblocked item ready-for-agent.
disable-model-invocation: true
---

# Create Pending Work

Triage the newest `count` work items (PRs and issues), whether `blocked`, unlabeled or `ready-for-agent`, in one repository ([Live Verification Issues](../../../docs/agents/pending-work.md#live-verification-issues) are not work items; the claim helper skips them) and unblock them so [`complete-pending-work`](../complete-pending-work/SKILL.md) can implement them. This skill records decisions and labels (triage); it never implements code, changes repository files or branches, or merges. Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): classify with read-only subagents, name ADRs and an exit criterion in every brief, start no nested subagents, and keep orchestrator context to metadata, triage reports, questions and answers. Every rule below is detailed in the shared [pending-work contract](../../../docs/agents/pending-work.md).

Agents settle routine engineering choices themselves under [decision authority](../../../docs/agents/pending-work.md#decision-authority) and record rationale in the issue. Never ask the operator a routine question; only reserved decisions become questions.

## Invocation

`$create-pending-work [count]` takes one optional positive integer, default `1`. On any other argument print `Usage: create-pending-work [count]` and change nothing. Runs may overlap in one sandbox: each claims its work items before doing anything else, so no two runs take the same item ([work claims](../../../docs/agents/pending-work.md#work-claims)). Writes: issue bodies, comments, labels, closes and new decision issues; on PRs only labels and one evidence comment per change.

## 1. Select and claim

Claim with the helper, never by listing items yourself. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`, then run `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select open --count <count>`. The helper lists open non-draft PRs targeting `main` and open issues, newest `createdAt` first, skips items labeled `claimed` without reading anything else, and claims the first `count` free items whatever their state label, plus any open issue a claimed PR names as a whole `#<n>`. It prints JSON with `claimed`, `held` and `failed`. Claimed items take no slot. That selection is fixed once claimed: every claimed work item counts toward `count`, whatever its content, and no older item replaces it. Do not inspect held items; report their numbers. A decision issue and its open origin are one work item. An older work item directly linked from a claimed one may be read for context only. See [Selection](../../../docs/agents/pending-work.md#selection) and [work claims](../../../docs/agents/pending-work.md#work-claims).

## 2. Classify

For each selected work item, a read-only child applies the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief) and returns a triage report: pending blocks, routine choices, reserved operator decisions, external blockers, live gates, and whether it is already fixed or outdated. Reconcile existing pending blocks first; settle routine ones in place as `Status: resolved-by-agent` with rationale and evidence. Close a selected issue verified fully fixed or outdated per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance).

Persist new routine choices under [decision reconciliation](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing). For PR-origin choices, reuse a linked normal issue, or use [`create-issue`](../create-issue/SKILL.md) for the ordinary work record when none exists. This records agent rationale and remaining outcomes, not an operator answer or decision issue; update existing records yourself.

Then run the [conflict check](../../../docs/agents/pending-work.md#conflict-check) across the selected items. Settle routine conflicts; add each one that needs the operator to the question round.

## 3. Ask

Ask every answerable reserved decision in one [`detailed-questions`](../detailed-questions/SKILL.md) round, separating questions with `---`. The helper owns question formatting and answer interpretation, including `Yes`; this caller owns decision authority, scope, and any action authorization. Look up every fact you can find yourself. Never turn an external blocker or a credential that cannot be supplied in chat into a question. Partial or ambiguous replies leave their questions open.

Channel and question format follow [`detailed-questions`](../detailed-questions/SKILL.md).

## 4. Record

Record each clear answer per the [answer-recording contract](../../../docs/agents/pending-work.md#answer-recording). Update existing pending blocks and new issue-origin answers in place yourself. Only when that contract requires a new decision issue for PR-origin answers, call [`create-issue`](../create-issue/SKILL.md) once with all clear new PR-origin answers, their complete question records, origins, required outcomes, relevant deduplication context, and state/cause labels. Follow the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs); retain ownership of decisions, content, authorization, and existing issue maintenance. Do not create a second record for an existing canonical answer or create an issue when no new PR-origin answer requires one.

## 5. Label

Every open PR and issue carries exactly one of `blocked` or `ready-for-agent`, never both. Relabel each selected work item, the issue or PR it is paired with, and the direct origin of each decision answered or resolved in this run even if older than the selection ([Labels](../../../docs/agents/pending-work.md#labels-and-live-gates)):

- **`ready-for-agent`** when no unanswered operator decision, unresolved conflict or external prerequisite remains, so an agent can safely proceed. Remove `blocked` and `needs-decision`. A pending post-merge live check does not block, and a Core Factory Stack deployment through the Factory Host is not an operator action, so reclassify an issue body that says it is ([Labels](../../../docs/agents/pending-work.md#labels-and-live-gates)).
- **`blocked`** otherwise, with `needs-decision` while an operator decision is open. Record the missing prerequisite, including a live gate that cannot run and stays on the item.

Comment each change with its evidence.

## 6. Release claims

After the label changes, release every claim this run made: `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item and its `linked_issues` from the walk output. Only a claim whose comment names this thread is removed. Report any item the helper keeps or fails to release.

Report the claimed work items, held items, label changes, agent resolutions, questions asked or left open, issues updated or closed, decision issue URL or none, blockers, and released claims. Then stop; a later `$complete-pending-work` run implements.
