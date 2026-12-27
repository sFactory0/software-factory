# Retire Decisions From the Core Factory Stack

**Status**: Accepted and implemented on 2026-12-20. Supersedes [ADR 0158](0158-operator-decisions-live-in-the-factory-dashboard.md), and amends [ADR 0180](0180-factory-project-records-live-in-the-host-project-store.md), [ADR 0194](0194-sandbox-access-is-repository-scoped.md), and [ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md). **Amended by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — App Template source is project-owned, removed adoption/feature/Vercel-hosting behavior is superseded, and repository environment records remain.

## Context

The Core Factory Stack carried the Decisions area end to end: the Factory Dashboard `/decisions` inbox and its sidebar pending badge, the Factory Backend `sandbox.decisions` package and `/api/decisions*` routes, the `decisions` table in `factory.db`, the `modal-sandbox projects approve` command and `--decision` flags, `modal-sandbox state import-decisions`, and the Decision records used by Project Adoption and Project Absorption proposal filing. `ComparisonStore` also keeps a separate `decisions` mapping for proposal statuses (`declined`, `deferred`, `filed`); that belongs to the Comparison Report and is not an Operator Decision.

The operator decided to remove Decisions from the Core Factory Stack rather than only hiding the `/decisions` page.

## Decision

1. **Remove Decisions from the Core Factory Stack.** Delete the Factory Dashboard `/decisions` UI, its nav entry and pending badge, the dashboard decisions state module and Decision card, and their tests; delete `sandbox.decisions` and `/api/decisions*`; remove Decision fields from the Project API, app records, `ProjectDetailView`, and comparison filing; remove `projects approve`, `--decision`, `state import-decisions`, the legacy Decision import in `/api/project-records/import`, and the retired Decision kinds (`host-key-pin`, `credential-refresh`, `verification-risk`, `deploy-approval`). The unused `provision-direct` route is removed and provisioning uses the confirmed action route.
2. **Confirm exact text with its SHA-256 at the action point.** Project adoption preview returns the exact adoption text, its SHA-256, and the effective sign-up mode. Provisioning and integration launch accept the feature/sign-up payload plus `expected_sha256`; the Factory Backend recomputes the exact adoption text and refuses a mismatch with HTTP 409 before provisioning or launching. Project Absorption proposal preview returns the exact public text, its SHA-256 and leak-check result; `file` requires `confirm` matching the current text's SHA-256 and still runs the leak guard. The confirmation is not stored as a Decision: Step 6 uses the confirmed selection held only in the current Projects page session, and a reload requires the operator to review and confirm again. CLI `projects preview` → `projects provision --confirm <sha256>` and `projects compare file --confirm <sha256>` use the same exact-text check.
3. **Delete existing Decision data on upgrade.** On startup against an existing `factory.db`, the Factory Backend drops the `decisions` table through the retirement path, idempotently. No automatic backup is taken; operators can run `modal-sandbox state backup` before upgrading. Legacy `decisions/*.yml` files already in the Central Config Store remain unmodified history and are no longer imported or read.
4. **Keep the rest of the factory.** Builder, Sandboxes, Snapshots, Projects, the Project Store's manifests, Comparison Reports and environments, `ComparisonStore`'s proposal statuses, Quotas, Usage, Settings, Scratchpad, Provider Sign-ins, environment images, Host Ingress Proxy, T3 Code, and `t3-host` remain. Exact-text confirmation still satisfies principle 11 of `VISION.md`: the operator confirms in the Factory Dashboard or the guided `adopt-project` skill.

## Rejected alternatives

- Removing only the `/decisions` page leaves the Decision API, table and CLI with no operator surface, the arrangement ADR 0225 rejected for Automations and Testing.
- Keeping Decision records behind the Projects page preserves the retired model under another name and keeps a durable pending/answered approval store.
- Keeping `projects approve` or `--decision` would require keeping Decision records and their read path.
- Removing confirmation altogether would let provisioning, integration launch or public filing proceed without the operator reviewing the exact text, contrary to principle 11 and the safety rule of ADR 0158.

## Consequences

- The Factory Dashboard sidebar has eight sections and no Decisions inbox or pending badge; `/decisions` no longer serves a page.
- The Factory Backend serves no `/api/decisions*` routes; `factory.db` has no `decisions` table after startup retirement.
- Project detail lists no Decisions; Project adoption and comparison filing require the reviewed SHA-256 at the action point; integration apps record `adoption_sha256` instead of a Decision ID.
- `modal-sandbox projects approve`, `--decision`, and `modal-sandbox state import-decisions` no longer exist. A reload of the Projects page clears a confirmed selection, so Step 6 requires reviewing and confirming the exact text again.
- ADR 0158 is superseded. ADR 0180, ADR 0194 and ADR 0225 are amended where they describe Decisions or the kept Decisions area. The Glossary retires **Decision** and **Decisions inbox**.
