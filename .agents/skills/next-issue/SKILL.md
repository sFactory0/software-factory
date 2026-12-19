---
name: next-issue
description: "Select one unblocked open GitHub issue, evaluate it, and propose a brief with implementation steps."
disable-model-invocation: true
---

# Next Issue

Select one open GitHub issue, evaluate it against the codebase, and present a **brief**. Change no code before approval.

## 1. Select and verify

List open issues per [`docs/agents/issue-tracker.md`](../../../docs/agents/issue-tracker.md) and apply [`docs/agents/triage-labels.md`](../../../docs/agents/triage-labels.md):

- **Unblocked only:** exclude issues with open GitHub native blocker dependencies (per `issue-tracker.md`).
- **Ready first:** exclude `needs-info`, `ready-for-human`, and `wontfix`; prefer `ready-for-agent`, and consider `needs-triage` only when scope is clear.
- **Smallest complete fix:** prefer the smallest bounded scope that resolves the issue cleanly; tie-break by label priority, then age.

Read the top candidate(s) in full, comments included, and verify every claim against current code, tests, and [`docs/agents/domain.md`](../../../docs/agents/domain.md).

## 2. Evaluate

Cite `#number`, title, and URL, then rate:

- **Should we implement it?** `n/5` (`5` = strong yes)
- **Stronger alternative?** `no`, or name it and why it wins
- **Value to the codebase:** `n/10`
- **Effort:** `n/5`
- **Regression risk:** `n/5`
- **Confidence in diagnosis:** `n/5`

## 3. Present by branch

- **If recommending `Close`** (already exists, rests on a false premise, superseded, or unjustified by value, risk, or scope): state the verified evidence and go straight to **4. Decision** with `Close` recommended. Omit diagrams and implementation steps.
- **If the concept is unclear**: summarize current vs. intended behavior and ask the smallest set of numbered questions, each with a recommended answer. Stop and withhold diagrams and **4. Decision** until answered.
- **If ready**: present:
  - **The change** — current vs. intended behavior, affected subsystem, acceptance criteria, and out of scope (per `domain.md` vocabulary and ADRs).
  - **Before/After Mermaid diagrams** — affected logic, keeping unchanged nodes identical.
  - **Risks** — what can break, blast radius, mitigation, and rollback.
  - **Implementation steps** — ordered, verifiable steps per [`testing.md`](../../../testing.md) (verification seam, change, checks, PR), naming touched files, tests, and commands.

## 4. Decision

Reply with an option number (one marked recommended):

1. **Implement** — implement, verify, and open a PR for review; leave it open.
2. **Implement and merge** — implement, verify, open a PR with required evidence, and merge to `main` once required checks pass (recommend only for low-risk, reversible changes).
3. **Close** — change no code; close per [`docs/agents/issue-tracker.md`](../../../docs/agents/issue-tracker.md) with the stated reason.

## After approval

On **1** or **2**, implement only that issue on a branch from updated `main`, follow the steps as written, write the PR body with the `pr` skill, and merge only if **2** was chosen.
