---
name: save-changes
description: "Commit and land the current work: sync main, open a PR, and merge it."
disable-model-invocation: true
---

# Save Changes

Land the work already in this worktree; no planning, implementation, or review. Standalone invocation remains supported.

When called by [`implement-work`](../implement-work/SKILL.md), steps 1–4 may run separately as delivery preparation in an isolated writing-child worktree. Return the branch, PR URL, checks and missing evidence, choices, and blockers to the caller; children never merge, edit issues, or start children. The caller coordinator owns independent review, the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate), sequential merges, and feedback once after its final merge, including repairs. Follow the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs); preparation does not authorize a child to run steps 5–6.

**Workflow files.** The one-repository installation token exchanged from the
Launch Capability may write `.github/workflows/`, so workflow-file changes can
be committed and pushed. Repository workflows may run only by manual dispatch
(`workflow_dispatch`): every workflow under `.github/workflows/` keeps only
`workflow_dispatch`, with no automatic or scheduled trigger (ADR 0179). Stop
and report a change that adds an automatic or scheduled trigger instead of
landing it.

1. **Commit.** Branch off `main` or a detached HEAD if needed. Stage only this
   run's files — never secrets, `.env`, state databases, or build output — and
   commit with a conventional message. Nothing to commit and nothing ahead of
   `main`: report "nothing to save" and stop.

2. **Sync.** Run `git fetch origin && git merge origin/main`. Resolve only
   mechanical conflicts and compatible routine semantic choices under shared
   [decision authority](../../../docs/agents/pending-work.md#decision-authority),
   honoring accepted ADRs and recorded decisions. Regenerate generated files,
   record rationale and evidence for routine choices, and conclude the merge.
   A semantic conflict alone does not require operator judgment. When resolution
   needs a reserved decision, capture the hunks and run `git merge --abort`.
   In a coordinated run, return the conflict and recommendation to the caller
   without asking a chat question. Standalone, ask each reserved conflict with
   [`detailed-questions`](../detailed-questions/SKILL.md), and stop dependent
   work until answered.

3. **Verify.** Run `pnpm check --regular --on-demand`, or the complete
   `pnpm check` when the change is broad (shared config, the check runner, or an
   uncertain impact). Fix a failure this change caused, commit the fix, and
   re-run. A failed or incomplete run (missing prerequisite or skipped test)
   still opens the PR but never merges. Report the on-demand time line the run
   prints, or `On-demand tests: none (0s).`

4. **PR.** Push the branch, write the body with the `pr` skill, and run
   `gh pr create --base main --label ready-for-agent --body-file <path>`
   (`blocked` instead when an external prerequisite prevents progress). Record the verdict in
   Evidence and Missing evidence. If an open PR already exists, update it;
   create no replacement.

5. **Merge.** When step 3 passed and the required checks pass, merge under the
   merge lock, with the reviewed PR head as `<head-sha>`:

   ```bash
   python3 sandboxes/scripts/pending_work_claims with-merge-lock -- sh -c \
     'git fetch origin main && git merge-base --is-ancestor origin/main <head-sha> && gh pr merge <number> --merge --match-head-commit <head-sha>'
   ```

   This step alone takes the lock, for standalone and coordinated runs: never
   wrap it in another `with-merge-lock`, because the lock is not re-entrant and
   the inner call fails as busy. Retry when another run holds the lock. If `main`
   moved, repeat steps 2–3 once outside the lock and retry. Otherwise report the
   gap and leave the PR unmerged.

6. **Feedback.** After a confirmed merge into `main`, submit the Agent Feedback
   batch collected during this run once, as the `agent-feedback` skill
   (`sandboxes/shared/skills/agent-feedback/SKILL.md`) describes. In a coordinated
   run, only the caller submits it after the final merge, including repairs. The API files
   one GitHub issue per report. Report each created issue URL, or the failure
   and the batch file path. Do not submit an empty batch or blindly resend a
   possibly partial submission. Ordinary bugs already published by the caller
   are not submitted again as feedback. A failed submission
   never undoes the merge.

**Done when** the PR is merged and feedback is filed or its failure is
reported, or the PR is open and left unmerged with its check state reported.
