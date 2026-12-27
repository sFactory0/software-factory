# Staging Sign-up Is Open by Default

**Status**: Accepted. Amends [ADR 0139](0139-service-contracts-health-database-and-object-storage.md) and [ADR 0153](0153-provisioning-has-one-path-and-staging-credentials-have-one-home.md) for the authentication default. Builds on [ADR 0136](0136-staging-credentials-are-delivered-only-to-the-staging-environment.md) and [ADR 0154](0154-staging-credentials-are-encrypted-to-a-key-project-sandboxes-do-not-hold.md). **Amended by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — App Template source is project-owned, removed adoption/feature/Vercel-hosting behavior is superseded, and repository environment records remain.

The App Scaffolder and Provisioning now make sign-up open by default in both local and staging environments. An empty `SIGNUP_ALLOWLIST` no longer means "no sign-ups" when `SIGNUP_OPEN=true`; it means the allowlist is unused. A project that wants closed staging sign-up sets `SIGNUP_OPEN=false` and populates `SIGNUP_ALLOWLIST`.

## Context

[ADR 0139](0139-service-contracts-health-database-and-object-storage.md) made sign-up restricted to `SIGNUP_ALLOWLIST`, with an empty list refusing every sign-up. That kept staging closed, but it also made a scaffolded app refuse registrations until an operator supplied an address, and it made every staged demo feel incomplete. The auth package already supports an explicit open switch: `SIGNUP_OPEN=true` lets any email sign up and ignores the allowlist; anything else keeps the allowlist behaviour.

## Decisions

1. **Local scaffolds are open.** `create-app --auth` writes `SIGNUP_OPEN=true` and an empty `SIGNUP_ALLOWLIST` to the generated `.env` and `.env.example`. Local development starts with working sign-ups.
2. **Staging is open.** `projects provision <repo> auth` writes `SIGNUP_OPEN=true` to `staging.env`. `SIGNUP_ALLOWLIST` is still written, empty unless `--signup-email` supplied it, but it is ignored while `SIGNUP_OPEN=true`.
3. **Email is optional.** `--signup-email` no longer makes provisioning auth succeed or fail; it records the addresses a later closed configuration may use. `--no-signup-open` writes `SIGNUP_OPEN=false` and requires the allowlist to be honoured again.
4. **Adoption no longer requires an email.** The project adoption flow may adopt auth without a `--signup-email`; its confirmation text says staging sign-up is open by default and names the opt-out.
5. **Existing projects are unchanged.** A `staging.env` written before this decision keeps its values until Provisioning runs again. No migration rewrites it.
6. **The auth package contract does not change.** `SIGNUP_OPEN=true` remains the only open switch, and anything other than `true` falls back to `SIGNUP_ALLOWLIST`. Provisioning and the scaffolder simply set it explicitly.

## Consequences

- Every new staged app is publicly reachable and open to account creation by default. That is intentional, and the deployment and project guides say so.
- An operator who wants a closed staging app runs Provisioning with `--no-signup-open` and one or more `--signup-email` values.
- Existing `staging.env` files remain closed until they are provisioned again; this is a rollout note, not an automatic change.
- The central auth contract keeps one interpretation of `SIGNUP_OPEN`; no new environment variable is introduced.
