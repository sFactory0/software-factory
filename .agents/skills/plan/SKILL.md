---
name: plan
description: "Plan a change before coding, with Before/After Mermaid diagrams."
---

# Plan

Plan before editing; change no code until approved.

1. Explore the relevant code, tests, ADRs, and glossary. Look up facts yourself; ask only open decisions, numbered with a recommended answer.
2. Correct false premises. When the request rests on a mistaken belief about how the codebase currently works, say so plainly before planning: state the actual behaviour, cite the files and tests that show it, and explain what that means for the requested change. Plan against the real code, not the imagined one.
3. Write the plan — goal, scope, steps, verification, risks — with a **Before** Mermaid diagram of the current flow and an **After** diagram of the proposed flow. Keep unchanged nodes identical so the difference stands out.
4. Present the plan and both diagrams; stop until approved. Re-plan if a later fact invalidates it.

## After approval

Approval authorizes the full delivery, but only on a clean run. A partial or failing change stays local: any error, failed verification, change outside the approved plan, or open question stops the run before a PR exists, and you report the blocker.

5. Pull the latest remote `main` into the thread branch (`git fetch origin && git merge origin/main`). Resolve only conflicts you are certain about; stop and report if the sync fails or a conflict needs a judgement call.
6. Implement the approved plan and run every verification step it names.
7. Before committing or pushing, check the branch for changed paths under `.github/workflows/` and apply the `save-changes` workflow-file guard. Commit and push the branch. Create the PR against `main` only after the run is clean, and write its body with the `pr` skill and its evidence policy. Merge it with `gh pr merge --merge` after its checks pass. If the push, PR, checks, or merge fails, report the state and leave the PR unmerged; create no replacement PR.
8. Report the PR URL, merge commit, and verification results.
