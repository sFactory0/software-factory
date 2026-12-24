---
name: report-bug
description: Report a failure in a factory workflow without leaking a project or a secret; names the failing command, the error, and the owner of the fix, and proposes a codebase change only when the problem is likely to recur.
---

# Report a Bug

**Instruction contract: 1.** If the failure came from a project workflow, run `modal-sandbox projects status <repo> --dir .` and include the source and `unknown` facts in the report. If it reports incompatible instructions, use the refresh action it prints.

Use this at the end of `create-project`, `run-project`, or `deploy-project`, or whenever a factory command fails where it should have worked. It produces a short, safe report for the operator. It never files an issue on its own.

## What counts

Report a problem that should not have failed:

- a command exits non-zero with an unexpected error;
- a documented step does not work as written;
- the same workaround was needed more than once;
- a factory-owned file, package, or message is wrong or stale.

Do not report a normal gate. "Project sandboxes are refused", "awaiting operator approval", a closed sign-up, a declined adoption, or a user choice to stop are expected outcomes, not bugs.

## What to include

1. **The failing step.** The exact command, the exit code, and the error text. Remove every secret value and any project-specific name that is not needed to understand the failure. Never paste `.env`, `staging.env`, a token, a password, a private URL, or raw command output that might contain one.
2. **The cause.** What actually happened, separated from what was expected. If the cause is unknown, say so; do not guess.
3. **The owner.** Exactly one of:
   - **Project** — application code, project tables, migrations, or project-owned glue.
   - **Factory** — a package, payload file, CLI command, image, or documentation.
   - **Environment** — Modal, Docker, the network, a missing operator credential, or a stopped service.
   - **Skill** — the instructions in `run-project`, `create-project`, `deploy-project`, or another shared skill.
4. **The proposed change**, when the owner is the factory or a skill. State the file or table that would change and the behavior that would improve.

## Recurring problems

If the problem is likely to happen again in the factory, ask in plain chat text in the `detailed-questions` format (never the AskUserQuestion tool), with its origin, Mermaid diagram, recommended answer, and both consequence sections. For example:

> **Origin:** <the failing step and why the same problem will recur, with its file or rule citation>
>
> ```mermaid
> flowchart TD
>   A[Workflow] --> B[Failure]
>   B -.-> C[Modify codebase]
>   B -.-> D[Leave unchanged]
> ```
>
> ❓ **Q1 — Should we modify the codebase?** I recommend yes: <one-sentence change>, because <why it prevents the recurrence>. Shall we?
>
> ➡️ **Recommended answer:** Yes.
>
> **If the recommended answer is accepted:** <the factory or skill change and what it prevents>.
>
> **If the alternative is accepted:** <the recurrence remains and its cost>.

Use no project name, no private detail, and no secret value in the question or the proposed change. If the operator says yes, the change follows the repository's normal issue, branch, and pull-request process. This skill does not open the issue or the pull request.

## Report format

Keep it short:

```text
Failure: <command> exited <code>: <error with secrets removed>
Cause: <what happened, or "unknown">
Owner: <project | factory | environment | skill>
Next: <the smallest action that fixes it, or the numbered question>
```

Do not file a GitHub issue, open a pull request, or send a message to a project's maintainers from this skill. The operator decides what to do with the report.
