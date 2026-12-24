---
name: merge-prs
description: Merge open pull requests into main, resolving mechanical conflicts and escalating semantic ones.
disable-model-invocation: true
---

# Merge PRs

Integrate every open pull request targeting `main`, oldest first, one at a time. Skip drafts and start from a clean worktree.

For each PR, check it out and merge the current `main` into its branch:

```bash
gh pr checkout <number>
git fetch origin main
git merge origin/main
```

Classify every conflict:

- **Mechanical (obvious)**: the diff alone determines the correct result — formatting, import order, non-overlapping additions, and generated files such as lockfiles. Resolve it, regenerate generated files instead of hand-editing, and run the affected checks and tests.
- **Semantic (not obvious)**: the result depends on intent — both sides change the same behaviour, schema, API contract, or test expectation. Capture the conflicting hunks, run `git merge --abort`, and stop.

With no conflicts or only mechanical ones, push the merge commit and run `gh pr merge --merge` once required checks pass. Report the PR URL and merge commit.

With any semantic conflict, merge nothing further. Ask the operator one numbered question per conflict (principle 9), naming the files, both sides' intent, the candidate resolutions, and your recommended answer.

Use plain chat text, never the AskUserQuestion tool (the operator cannot read its dialog in the mobile app).

**Done when** every open PR targeting `main` is either merged or blocked on an operator answer.
