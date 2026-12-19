---
name: save-changes
description: Commit and land the current work: sync main, open a PR, and merge it.
disable-model-invocation: true
---

# Save Changes

Land the work already in this worktree; no planning, implementation, or review.

**Stop before committing or pushing if the branch changes `.github/workflows/`.**
Inspect the branch's changes against `main` — committed, staged, unstaged, and
untracked paths — for any file under `.github/workflows/`. If any changed path
is a workflow file, stop and report that the one-repository installation token
exchanged from the Launch Capability has no GitHub `workflows` permission, so
GitHub rejects pushes that create or update workflow files, and the operator
must direct how those workflow files land.
Never retry with another credential, bypass this restriction, or silently drop
the workflow changes.

1. **Commit.** Branch off `main` or a detached HEAD if needed. Stage only this
   run's files — never secrets, `.env`, state databases, or build output — and
   commit with a conventional message. Nothing to commit and nothing ahead of
   `main`: report "nothing to save" and stop.

2. **Sync.** Run `git fetch origin && git merge origin/main`. Resolve only
   **mechanical** conflicts — the diff decides (formatting, imports,
   non-overlapping additions, lockfiles) — regenerate generated files, and
   conclude the merge. On a **semantic** conflict — intent decides (behaviour,
   schema, API contract, test expectation) — capture the hunks, run
   `git merge --abort`, and ask one numbered question per conflict with your
   recommendation. Stop.

3. **Verify.** Run `pnpm check --regular --on-demand`, or the complete
   `pnpm check` when the change is broad (shared config, the check runner, or an
   uncertain impact). Fix a failure this change caused, commit the fix, and
   re-run. A failed or incomplete run (missing prerequisite or skipped test)
   still opens the PR but never merges. Report the on-demand time line the run
   prints, or `On-demand tests: none (0s).`

4. **PR.** Push the branch, write the body with the `pr` skill, and run
   `gh pr create --base main --body-file <path>`. Record the verdict in
   Evidence and Missing evidence. If an open PR already exists, update it;
   create no replacement.

5. **Merge.** When step 3 passed and the required checks pass, run
   `gh pr merge --merge`; if `main` moved, repeat steps 2–3 once and retry.
   Otherwise report the gap and leave the PR unmerged.

6. **Feedback.** After a confirmed merge into `main`, submit the Agent Feedback
   batch collected during this run, as the `agent-feedback` skill
   (`sandboxes/shared/skills/agent-feedback/SKILL.md`) describes. The API files
   one GitHub issue per report. Report each created issue URL, or the failure
   and the batch file path. Do not submit an empty batch. A failed submission
   never undoes the merge.

**Done when** the PR is merged and feedback is filed or its failure is
reported, or the PR is open and left unmerged with its check state reported.
