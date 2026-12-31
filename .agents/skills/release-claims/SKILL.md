---
name: release-claims
description: Release pending-work claims on the PRs and issues the operator names, or every claim with no arguments. Runs only on the operator's explicit request.
disable-model-invocation: true
---

# Release Claims

Remove pending-work claims on the PRs and issues the operator names, or on every claimed item when called with no arguments.

- This skill runs only when the operator invokes it; agents never run it on their own initiative.
- Claims are otherwise removed only by the thread that made them ([work claims](../../../docs/agents/pending-work.md#work-claims)).

## Invocation

- `$release-claims issues:<n,...> prs:<n,...>` releases the named items whatever their owner. Give at least one list. Each ID is a positive integer and appears once, for example `$release-claims issues:12,37 prs:40`.
- `$release-claims` (no arguments) releases every claimed PR and issue whatever its owner, the same as naming each one. It does not check whether an owner thread is still running.
- Any other argument prints `Usage: $release-claims [issues:<n[,n...]> prs:<n[,n...]>]   (example: issues:12,37 prs:40)` and changes nothing. Literal `all`, a bare number, a mixed form such as `all issues:12`, or a repeated key is refused the same way.

## Run

1. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
2. Run `python3 sandboxes/scripts/pending_work_claims release-named --repo <owner/name> <arguments>`, passing the operator's arguments exactly as typed (omit `<arguments>` when the operator passed none).

What the helper does:

- It checks every named ID before changing anything. A missing ID, or a wrong type (an `issues:` ID that is a PR, or a `prs:` ID that is an issue), refuses the whole request with nothing changed.
- It then releases each named claim: its claim comments are deleted first and the `claimed` label is removed last, so an interruption leaves the item held.
- A named item without the label is reported as not claimed and left alone.
- With no arguments, it releases each claimed item the same way, under the claim lock, in number order.

## Report

- Report one line per item the helper printed: released, not claimed, or failed.
- Release nothing else. The helper releases linked items only when they are named, so name both a PR and its issue when you mean both.
