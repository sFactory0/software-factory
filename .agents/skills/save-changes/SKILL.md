---
name: save-changes
description: "Commit and land the current work: sync main, open a PR, and merge it."
disable-model-invocation: true
---

# Save Changes

Land the work already in this worktree; no planning, implementation, or review. Standalone invocation remains supported.

When called by [`implement-work`](../implement-work/SKILL.md):

- Steps 1–4 may run separately as delivery preparation in an isolated writing-subagent worktree.
- Return the branch, PR URL, checks and missing evidence, choices, and blockers to the caller. Subagents never merge, edit issues, or submit feedback; keep one PR owner per branch. Nested delegation is opt-in only when a brief explicitly authorizes it for a major task, under [`AGENTS.md`](../../../AGENTS.md).
- The coordinator owns independent review, the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate), sequential merges, and feedback once after its final merge, including repairs.
- Follow the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs); preparation does not authorize a subagent to run steps 5–6.

**Workflow files.**

- The one-repository installation token exchanged from the Launch Capability may write `.github/workflows/`, so workflow-file changes can be committed and pushed.
- Repository workflows may run only by manual dispatch (`workflow_dispatch`): every workflow under `.github/workflows/` keeps only `workflow_dispatch`, with no automatic or scheduled trigger (ADR 0179).
- Stop and report a change that adds an automatic or scheduled trigger instead of landing it.

## Flow

```mermaid
flowchart TD
    A["1. Commit"] -->|"Nothing to commit and nothing ahead of main"| Z["Report nothing to save, stop"]
    A -->|"Identity preflight or commit fails"| Y["Report the blocker, stop"]
    A --> B["2. Sync"]
    B -->|"Needs an operator decision"| C["git merge --abort"]
    B -->|"Identity preflight or merge commit fails"| Y
    C -->|"Coordinated run"| D["Return to the caller"]
    C -->|"Standalone"| E["Ask and wait for the answer"]
    E --> B
    B --> F["3. Verify"]
    F --> G["4. PR"]
    G -->|"Preparation only"| D
    G -->|"Step 3 and required checks pass"| H["5. Merge"]
    G -->|"Otherwise"| I["PR stays open and unmerged"]
    H -->|"Lock held: retry"| H
    H -->|"main moved: once, child PREPARE sync/verify, changed-hunks-only focused re-review"| B
    H -->|"Other gap"| I
    H -->|"Merged into main"| J["6. Feedback"]
```

## Steps

1. **Commit.**
   - Branch off `main` or a detached HEAD if needed.
   - Stage only this run's files — never secrets, `.env`, state databases, or build output.
   - Nothing to commit and nothing ahead of `main`: report "nothing to save" and stop.
   - Identity preflight before every commit this skill makes (this step, step 2's merge commit and step 3's fix commit). Run this explicit check; it passes only with an identity from Git configuration (`user.name` and `user.email` both print a value) or from `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` (all four non-empty). An identity that git auto-detects from the host never passes:

     ```bash
     { [ -n "$(git config --get user.name)" ] && [ -n "$(git config --get user.email)" ]; } || { [ -n "$GIT_AUTHOR_NAME" ] && [ -n "$GIT_AUTHOR_EMAIL" ] && [ -n "$GIT_COMMITTER_NAME" ] && [ -n "$GIT_COMMITTER_EMAIL" ]; }
     ```

     If it fails, report exactly this message and stop: `Git identity not set: save Git name and email in Factory Settings > Workspace > Host Defaults, then relaunch.` Do not continue to any later step.
   - Commit with a conventional message, using plain `git commit`. Never add `-c` or `GIT_*` overrides, and never invent an identity (ADR 0066 decision 3).
   - A failed commit stops the procedure. Step 4 runs only after a commit succeeded and the branch is ahead of `main`. Chain any later command to the commit with `&&`, never a newline or `;`.

2. **Sync.**
   - Run the identity preflight from step 1 first: a merge that is not a fast-forward creates a commit.
   - Run `git fetch origin && git merge origin/main`.
   - Resolve only mechanical conflicts and compatible routine semantic choices under shared [decision authority](../../../docs/agents/pending-work.md#decision-authority), honoring accepted ADRs and recorded decisions.
   - Regenerate generated files, record rationale and evidence for routine choices, and conclude the merge. A semantic conflict alone does not require operator judgment.
   - A failed merge commit stops the procedure, as a failed commit does in step 1.
   - When resolution needs an operator decision, capture the hunks and run `git merge --abort`.
   - In a coordinated run, return the conflict and recommendation to the caller without asking a chat question.
   - Standalone, ask each operator-decision conflict with [`detailed-questions`](../detailed-questions/SKILL.md), and stop dependent work until answered.

3. **Verify.**
   - During implementation and repairs, run focused tests or affected `pnpm check` per [ADR 0187](../../../docs/adr/0187-developer-checks-and-prepared-test-run-builds.md). Final required verification on each PR's final reviewed and synced head before merge is affected `pnpm check`; `--all` criteria and docs-only reuse follow [`testing.md#verify-and-report`](../../../testing.md#verify-and-report).
   - Fix a failure this change caused, commit the fix (identity preflight from step 1 first), and re-run.
   - A failed or incomplete run (missing prerequisite or skipped test) still opens the PR but never merges.
   - Report the on-demand time line the run prints, or `On-demand tests: none (0s).`

4. **PR.**
   - Run this step only after a commit succeeded and the branch is ahead of `main`: a failed commit or identity stop pushes nothing.
   - Push the branch, and write the body with the `pr` skill to a unique per-invocation scratch file created with `mktemp --suffix=.md` (for example `BODY_FILE=$(mktemp --suffix=.md)`), recording its path; never a fixed shared name such as `pr-body.md`. Shell variables do not persist across separate shell commands, so either write the file and run `gh` in one command or reuse the recorded unique path.
   - Run `gh pr create --base main --label ready-for-agent --body-file <path>` using that unique file (or the applicable cause label(s) from `triage-labels.md` instead of `ready-for-agent` when an external prerequisite prevents progress).
   - Record the verdict in Evidence and Missing evidence.
   - If an open PR already exists, update it with `gh pr edit <number> --body-file <path>` using that invocation's unique file; create no replacement.

5. **Merge.** When step 3 passed and the required checks pass, merge under the merge lock, with the verified PR head as `<head-sha>`:

   ```bash
   python3 sandboxes/scripts/pending_work_claims with-merge-lock -- sh -c \
     'git fetch origin && git merge-base --is-ancestor origin/main <head-sha> && gh pr merge <number> --merge --match-head-commit <head-sha>'
   ```

   - This step alone takes the lock, for standalone and coordinated runs: never wrap it in another `with-merge-lock`, because the lock is not re-entrant and the inner call fails as busy.
   - Retry when another run holds the lock.
   - If `main` moved, repeat steps 2–3 once outside the lock and retry. In a coordinated run, a writing child performs that sync and verification as its PREPARE. A clean sync needs no review; a conflicting resolution that changes code gets the shared changed-hunks-only focused re-review from the coordinator, not a new full review round, and final required verification runs on the new head before this step retries.
   - Otherwise report the gap and leave the PR unmerged.

6. **Feedback.**
   - After a confirmed merge into `main`, submit the Agent Feedback batch collected during this run once, as the `agent-feedback` skill describes (`config/skills/agent-feedback/SKILL.md`, injected at `.agents/skills/agent-feedback/SKILL.md` on fresh launches; `sandboxes/shared/skills/agent-feedback/SKILL.md` is only the Built-in Default seed, per [ADR 0253](../../../docs/adr/0253-shared-agent-skills-live-in-the-config-repository.md)).
   - In a coordinated run, only the caller submits it after the final merge, including repairs.
   - The API files one GitHub issue per report. Report each created issue URL, or the failure and the batch file path.
   - Do not submit an empty batch or blindly resend a possibly partial submission.
   - Ordinary bugs already published by the caller are not submitted again as feedback.
   - A failed submission never undoes the merge.

**Done when** the PR is merged and feedback is filed or its failure is reported, or the PR is open and left unmerged with its check state reported.
