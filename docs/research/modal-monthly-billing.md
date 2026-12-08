# Factory Dashboard: current-month Modal billing feasibility

**Finding: feasible with the installed Modal Python SDK (1.6.4).** The dashboard can show a selected Modal profile's workspace-level current-cycle costs, separate from its existing per-sandbox estimates. The SDK exposes `modal.Workspace.from_context(client=profile_client).billing.summary("this month")`; the documented summary has `metered_cost`, `billed_cost`, `adjustments`, and `metered_cost_breakdown`, with monetary values as `Decimal`s. “This month” denotes the current billing cycle, aligned to the first of the month in UTC. See the [Workspace SDK reference](https://modal.com/docs/sdk/py/latest/Workspace#billingsummary).

## Live feasibility check

A read-only call on 2026-11-30 using the active profile's client succeeded and returned cycle `2026-11`: metered cost **$15.16472681**, billed cost **$0**, and adjustments **Credits -$14.80**, **Network Egress Allowance -$0.34059218**, and **Free Storage -$0.02413463**. These are a time-sensitive live result, not a fixed example; amounts change as usage and adjustments change. This experiment demonstrates access for the credentials available in the development environment; the deployed Factory Host's credentials were not independently tested. No sandboxes were created or modified.

## Permissions and plan caveat

The SDK reference documents the summary operation and its return fields but does not state a plan or role prerequisite. Modal's [billing guide](https://modal.com/docs/guide/billing#generating-billing-reports) says programmatic **billing reports** are offered to Team and Enterprise plans; that statement is in the report-export section and does not establish the same restriction for `billing.summary`. Therefore, current evidence does **not** justify claiming that summaries require Team/Enterprise. The successful live call establishes access for the tested profile only; behavior for other plans or roles remains unverified. The SDK reference also says `from_context` uses the active credentials unless a client is passed, and explicitly passing the selected profile's `modal.Client` is the appropriate way to scope the request.

Modal's [RBAC guide](https://modal.com/docs/guide/rbac#workspace-roles) assigns billing access to Workspace Owners and Managers and excludes Members. An implementation should handle denied access without breaking sandbox listing. Summary-specific behavior for service tokens remains unverified.

## Repository fit and implementation shape

- [`sandboxes/sandbox/costs.py`](../../sandboxes/sandbox/costs.py) currently queries per-sandbox accrued usage and caches it; its docstring explains why that is separate from `GET /api/sandboxes`. This is distinct from the workspace-level monthly summary.
- [`sandboxes/sandbox/profiles.py`](../../sandboxes/sandbox/profiles.py) provides profile-specific Modal clients through `get_client_for_profile`.
- The dashboard tracks the selected Modal Profile in [`modal-profile.ts`](../../dashboard/apps/web/lib/dashboard/modal-profile.ts) and fetches per-sandbox estimates through the [`Inventory module`](../../dashboard/apps/web/lib/dashboard/inventory/index.ts). The Sandboxes page labels its running-sandbox total as estimated compute/memory spend in [`page.tsx`](../../dashboard/apps/web/app/sandboxes/page.tsx).
- The read-only endpoint `GET /api/billing/summary?profile=...` passes the selected profile's client to `Workspace.from_context(...).billing.summary(...)` for the explicit current UTC month, serializes the credit estimates, and retains last-good results only for failure fallback. It queries Modal again on every request. The existing same-origin catch-all API proxy in [`route.ts`](../../dashboard/apps/web/app/api/[...path]/route.ts) already forwards API paths; the endpoint is allowlisted as read-only in [`_admission.py`](../../sandboxes/sandbox/deployments/_admission.py).
- Scope the card to the entire workspace associated with the profile, including its other apps and environments. The SDK provides a separate `Environment.billing.summary()` when environment-scoped billing is desired. Cache by resolved profile/workspace and UTC billing month; show the cycle and fetch time so current-month values are understood as provisional.
- For the UI's `all` profile option, the user selected one card per distinct Modal Workspace, labelled with its associated Modal Profiles. Deduplicate by workspace identity and do not combine workspace balances into a total.

## Conclusion

Workspace cost summaries are implementable without changing Modal infrastructure. The principal evidence gap is plan/role coverage beyond the one successful profile. The design interview below narrows the requested dashboard feature to monthly free-credit consumption and balance; a cost summary alone does not establish the original credit allowance or remaining balance.

## Confirmed design requirements

Confirmed by the user during the design interview on 2026-11-30:

- Assume the user is on Modal's free plan. The primary figures are **Free Credits Used** and **Free Credits Remaining**, rather than billed cost after credits. A $0 bill does not communicate credit consumption.
- Show the calendar-month dates explicitly in UTC and indicate that the displayed usage is recorded so far.
- Provide a manual refresh button and a last-updated timestamp. Load once when opening the Sandboxes page or changing the selected Modal Profile; subsequent updates occur only through manual refresh, with no periodic billing refresh.
- If a refresh fails, retain the last successful values for that same Modal Workspace and billing month, clearly marked stale. Show unavailable when no matching successful values exist. Never turn a failed lookup into a zero balance.
- Place a compact **Monthly free credits** card at the top of the Sandboxes page, alongside the existing per-sandbox cost information.
- Under **All Profiles**, show one card per distinct Modal Workspace, labelled with its associated Modal Profiles, and do not combine their balances.

## Accepted estimation policy

[Follow-up research](modal-free-credits.md) finds a publicly advertised $30 Starter allowance, but no public SDK allowance or balance field. The generic Credits adjustment does not identify monthly included credits separately from other credit sources. The billing summary's UTC calendar-month boundaries are verified; the exact free-credit reset rule is not independently documented.

The user accepted an explicitly labelled **Starter Credit Estimate**, assuming a $30 monthly allowance and no additional promotional credits:

- Estimate consumed allowance from the API's reported credit deduction. Do not count storage or network allowances as credit consumption, and do not equate gross metered cost with credits used.
- Estimate remaining allowance as $30 minus estimated used.
- If credit data is missing or inconsistent with those assumptions, show unavailable rather than a guessed zero. Valid estimates require a credit deduction between $0 and $30 inclusive.
- Label both figures as estimates, state the Starter assumption, and link to Modal billing for verification.
- The $30 allowance is an explicit product assumption, not a plan or credit-balance field returned by Modal. The summary cannot prove the absence of promotional credits.

The user confirmed the consolidated shared understanding and authorized implementation. These UI choices do not currently warrant an ADR.

## Implementation and verification

Implemented in `sandboxes/sandbox/billing.py`, shared dashboard billing schemas, and the isolated monthly-credit cards/controller on the Sandboxes page. Each lookup reads Modal again; in-memory caches retain last-good results only as failure fallbacks. There is no billing polling or persistent credit state.

A read-only call through the new backend module on 2026-11-30 resolved the active Modal Workspace and returned an estimated $14.83 used and $15.17 remaining for November, with no errors. These changing amounts validate the integration under the accepted assumptions; they are not an independently verified remaining-credit balance. No sandbox was created or terminated.

## Superseding decision (2026-12-08)

The $30 Starter assumption was removed after an account without a verified payment method was added to the dashboard. That workspace has a $1 free-usage limit, but the card reported $0 used and $30 remaining because the backend hardcoded the allowance. The card now shows only the billing summary's metered cost and `Credits` adjustment, reports remaining credits as unavailable because Modal's API does not expose the balance or payment-verification status, and keeps no assumed allowance.
