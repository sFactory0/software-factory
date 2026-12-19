# GitHub Workflows Run Only by Manual Dispatch

**Status**: Accepted; implemented 2026-12-09. Amends the release trigger in decision 1 of [ADR 0141](0141-factory-packages-are-distributed-as-release-tarballs.md). Applies only to this repository's `.github/workflows/`, not to the factory-owned `factory-image.yml` payload that `projects sync` installs in a Factory Project.

## Context

The repository's workflows used to start automatically: package tests on pull requests and on every push to `main`, the package release on a tag push, and documentation and container images by manual dispatch. Automatic runs spend Actions minutes on every change, even when no one is ready to test or release. The operators and agents already decide when a change is ready, and they can start the affected workflow with the branch or tag it needs.

## Decisions

1. **Manual dispatch is the only trigger.** Every workflow under `.github/workflows/` declares `workflow_dispatch` and no `push`, `pull_request`, `schedule`, `workflow_call`, `repository_dispatch` or other automatic trigger.
2. **Package tests are started by the agent or operator.** `app-template-packages.yml` runs when a change touches the package inputs; a pull request no longer starts it. The agent records the manual run in the pull request evidence.
3. **Release stays tag-identified and is started manually.** `app-template-release.yml` takes a required `tag` input, checks out that tag, and keeps its existing checks, attestation and no-replace rule. The operator pushes the tag, then dispatches the workflow with it. Pushing the tag alone releases nothing.
4. **Documentation and container images stay manual.** `docs.yml` and `images.yml` already used only `workflow_dispatch`; they are unchanged.
5. **The trigger set is pinned.** `sandboxes/tests/test_github_workflows.py` fails if any workflow gains an automatic trigger or if the release workflow loses its `tag` input.
6. **No `workflow_call`.** A future composed workflow needs a new decision, not a hidden call edge.

## Rejected

- **Keep push-to-main CI.** Rejected: it spends minutes on every merge and duplicates a run the agent can start when the change is ready.
- **Keep pull-request CI.** Rejected for the same reason; the package workflow is started explicitly for the branches that need it.
- **Keep the tag-push release trigger.** Rejected: every workflow uses one trigger shape, and the tag remains an explicit input instead of an implicit event.
- **A scheduled run.** Rejected: no workflow needs a timer; a schedule is another automatic trigger to reason about.

## Consequences

- Pull requests have no automatic checks. Branch protection must not require a workflow status check that no longer runs; the agent records the manual run in the pull request.
- The agent or operator needs Actions write permission to dispatch a workflow. The GitHub Organization Connection's runtime and sandbox installation tokens carry Actions write for manual dispatch, while every workflow remains `workflow_dispatch`-only and the trigger test remains the guardrail against automatic runs (ADR 0219).
- A forgotten package run can let a package regression reach `main`. The trigger test cannot prove a run happened, so the pull request evidence must name the manual run.
- The release tag must exist before dispatch; `actions/checkout` fails early if it does not. The release job still refuses to replace an existing release or asset.
- Manual dispatch is available only after the workflow exists on the default branch. A new workflow therefore needs one merge before it can be started from another branch.

## Verification

- `sandboxes/tests/test_github_workflows.py` checks every workflow's trigger set and the release input.
- `sandboxes/tests/test_app_template_auth_styling.py` checks that the package workflow is manual-only.
- `sandboxes/tests/test_app_template_packages.py` checks the release workflow's manual trigger and `tag` input.
