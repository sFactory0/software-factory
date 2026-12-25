---
name: modify-project
description: Make a requested change to an existing Factory Project using its project-owned engineering skills, preserve the checkout, check the result, and open a reviewed pull request.
---

# Modify a Factory Project

**Instruction contract: 1.** Run `modal-sandbox projects status <repo> --dir .` before starting. If it reports incompatible instructions, use the refresh action it prints; if it reports a fact as unknown, do not guess it.

Use this skill when the operator asks to change an existing Factory Project. Use instead:

- `create-project` for new applications;
- `adopt-project` for adopting an existing repository;
- `deploy-project` for a deploy.

See the [Factory Project workflow guide](https://github.com/YoungMahesh/software-factory/blob/main/docs/guides/project-workflows.md).

## Prepare the project

1. Identify the target repository and requested outcome. If either is unclear, ask only for the missing decision.
2. Inspect the current directory and Git status before changing files.
   - If it is the requested repository, preserve its branch and every existing change.
   - Never clean, reset, overwrite or switch a dirty checkout.
3. If the checkout is absent and the repository is registered, read and follow [`run-project`](../run-project/SKILL.md) for `<repo>` in a running standalone Development Sandbox to prepare it. Continue in the checkout that skill opened.
   - If it is not registered, use `adopt-project` first; never silently register or integrate it as part of a code change.
4. Read the project's `README.md`, `AGENTS.md`, relevant package documentation, and available project skills. Follow its design and implementation workflow.
   - When requirements need clarification or the change warrants an agreed plan, ask with [`detailed-questions`](../detailed-questions/SKILL.md) before editing.
   - Record settled terms and decisions with the project's `domain-modeling` skill when it has one.
   - Keep the project's product logic here and Factory-Owned code in the factory.
5. If a preview helps assess the change, use `run-app` from the current checkout. It preserves the checkout and respects the allocated port.
   - Keep local environment values in untracked `.env`.
   - Never fetch Staging Credentials into the project sandbox.

## Check and hand off

1. Run the checks relevant to the requested behavior, following the project's own instructions. Explain any unavailable service or check and what would resolve it.
2. Review the diff for scope, generated files, secrets, and Factory-Owned files. Do not claim the change is complete while a relevant check fails.
3. Summarize what changed and the check results. Use `create-pr` to open a pull request and report its URL.
   - If the operator asked for local changes only or no GitHub remote is available, leave the branch ready for review and give the exact remaining command.
4. When the operator asks to put the change online, continue with `deploy-project <repo>` after the change is pushed and merged. Do not deploy from this skill.

## Report the result

Report:

- the change;
- the checks that ran and their results, and skipped checks with reasons;
- the pull request URL;
- the exact next command if a merge or deploy remains.

Read recorded or deployed state back with `modal-sandbox projects status <repo> --dir .`; do not infer it from a successful local run.

## Boundaries

- Do not change or provision resources on the operator's behalf without explicit approval.
- Deployment verification runs on the Factory Host or from a factory-repository Development Sandbox through the Factory Host. In a project sandbox, give the operator the exact deployment handoff from `deploy-project`.
- Never place Factory Host credentials, `staging.env`, or project markers in the project repository.
- Preserve unrelated work and ask before replacing files, resetting branches, terminating unrelated processes, or discarding changes.
