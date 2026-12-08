# Modal Starter monthly free compute credits

## Finding

For the assumed Starter plan, Modal currently advertises **$30/month in free compute credits**. The included usage applies to compute for Functions and Sandboxes (CPU, memory, and GPU time). Model APIs are excluded, and free Volumes/storage and network egress are separately listed allowances. These other allowances must not be added to “free compute credits used” or subtracted from a compute-credit balance. See the [official pricing page](https://modal.com/pricing), especially its Starter plan and “What does my included usage cover?” sections.

The pricing page says “per month,” and billing cycles are monthly, but the public sources reviewed do not explicitly specify whether unused Starter credits roll over, nor a precise reset timestamp/rule for the allowance beyond the billing-cycle month boundaries.

Modal says Workspaces are billed monthly; the SDK summary's “this month” is aligned to the first of a month in UTC. The SDK returns `metered_cost`, `billed_cost`, `adjustments`, and `metered_cost_breakdown`. Its docs define adjustments as what bridges metered cost to billed cost and say they can include free storage discounts and plan credits; exact keys may change. The summary does not document an original allowance, plan identity, credit balance, or remaining credits. See [Workspace.billing.summary](https://modal.com/docs/sdk/py/latest/Workspace#billingsummary) and the [billing guide](https://modal.com/docs/guide/billing).

## What the installed SDK 1.6.4 shows

- `modal.types.WorkspaceBillingSummary` contains only `start`, `end`, `metered_cost`, `metered_cost_breakdown`, `adjustments`, and `billed_cost` (`/root/software-factory/.venv/lib/python3.12/site-packages/modal/types.py`, lines 624–655). This installed source is outside the repository.
- `_WorkspaceBillingManager.summary()` constructs a `WorkspaceBillingSummaryRequest` using only the cycle start, calls `WorkspaceBillingSummary`, and returns the fields above. Its docstring describes adjustment keys as unstable (`/root/software-factory/.venv/lib/python3.12/site-packages/modal/_workspace.py`, lines 444–506).
- `Workspace.settings.list()` returns only `default_environment` and `image_builder_version`; the manager's valid settings are only those fields (`/root/software-factory/.venv/lib/python3.12/site-packages/modal/_workspace.py`, lines 509–532; installed `types.py`, lines 522–528). No plan or credit information is exposed there.
- The installed billing-summary protobuf response has only timestamps, metered/billed cost, metered-cost breakdown, and adjustments; settings response has only default environment and image-builder version. This is a clue about this SDK version's interface, not a guarantee that Modal has no such private backend data. Do not build against undocumented/private RPCs as a stable integration.

## Usage vs. credits consumed

`metered_cost` is pre-adjustment workspace cost. It is **not** equivalent to the Starter free-credit usage: it can include categories excluded from the included compute, while compute credits can cover only compute. `billed_cost` is net cost after all adjustments and so can be $0 even when compute credits have been consumed. A generic `adjustments` map may show a “Credits” amount as a negative offset, but the public contract does not promise that this item means only monthly included Starter credits rather than other credit sources, nor that it provides the original monthly grant or balance.

The existing live feasibility note records an observed cycle where the summary returned metered cost $15.16472681 and adjustments `Credits -14.80`, `Network Egress Allowance -0.34059218`, and `Free Storage -0.02413463` ([monthly billing research](modal-monthly-billing.md)). This is an example, not a contract. It demonstrates why adding every negative adjustment would overstate free compute credit usage. Even using only the “Credits” row as used is a provisional interpretation until Modal documents the semantics/source of that row for this workspace and plan.

## Product decision for the billing card

There is no documented public API in installed SDK 1.6.4 to fetch the current Starter monthly credit grant, actual plan, or remaining included-compute balance. If the UI must show both “used” and “remaining,” a value requires an explicit product assumption:

1. **Fixed Starter assumption:** use the advertised $30 monthly compute allotment; label it as a Starter estimate. “Used” could be sourced from the Credits adjustment only if validated for this workspace and semantics; clamp remaining to `max(0, $30 - used)`. If the Credits adjustment cannot be confidently isolated to monthly included compute, do not present it as measured usage.
2. **Configurable allowance:** store a per-workspace monthly compute-credit allowance, defaulting to $30 for assumed Starter. This handles plan changes/overrides but still does not solve how to measure included-credit consumption from the summary when its Credits row is ambiguous.
3. **Unknown allowance/usage:** show measured metered spend and/or billed cost, but render free-credit used/remaining as unavailable until a supported source for both allowance and consumed included compute exists.

Before implementing “remaining” as an authoritative balance, the parent should resolve whether the UI may assume $30 and whether Modal's Credits adjustment has been verified to mean only the monthly included compute consumed (excluding grants/promotional credits). The documented plan amount is current public pricing and may change; avoid embedding it as an unlabelled invariant.

## Superseding outcome (2026-12-08)

The fixed $30 assumption was rejected after an account without a verified payment method, whose free-usage limit is $1, was reported as having $30 remaining. The dashboard now takes option 3: it shows recorded metered usage and the `Credits` adjustment from Modal's billing summary, and states that remaining credits are unavailable because Modal's API does not expose them. No allowance is assumed or cached as a balance.

## Official primary sources

- [Modal Pricing](https://modal.com/pricing) — Starter $30/month free credits, included compute categories, separate storage and egress allowances, and Model APIs exclusion.
- [Workspace Python SDK reference](https://modal.com/docs/sdk/py/latest/Workspace#billingsummary) — summary period, fields, and caveat that adjustments include multiple kinds and keys can change.
- [Modal Billing guide](https://modal.com/docs/guide/billing) — monthly billing and distinction between billing reports and final costs.
- [Modal Budgets guide](https://modal.com/docs/guide/budgets) — budgets measure usage before credits and distinguish them from net spend; not a credit-balance API.
