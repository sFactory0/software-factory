# Factory Dashboard Codex Profile Login

**Status**: Accepted.

The Factory Dashboard will provide a dedicated **Codex Profiles** page, linked from its navigation and from Quotas, with explicit selection of A, B, or C. It will use OpenAI device-code login so the operator completes authentication on OpenAI's page without a terminal or credential-file upload; the existing per-profile credential volumes remain the destination. This extends [ADR 0077](0077-codex-provider-and-persistent-credential-profiles.md) while retaining the A/C sandbox and B Quota Refresher roles from [ADR 0104](0104-quota-refresher-and-vps-cron.md).

Login is blocked while a Development Sandbox or the Quota Refresher uses the selected profile, and the page explains what is using it. A free profile is reserved throughout login; sandbox allocation, quota work, and login must honor the same exclusion so a profile cannot become busy between a status check and credential replacement. This requires extending coordination beyond the current independent credential-volume owner writes; a browser-only busy check is insufficient.

## Agreed behavior

- **Destination and access.** The page follows the dashboard's selected **Modal Profile** (persisted in `localStorage` and defaulting to `"all"` elsewhere; when `"all"` is active on this page, it targets the active default **Modal Profile** and provides an inline **Modal Profile** selector synchronized with the header switcher), clearly identifies the target Modal environment, and keeps testing volumes separate. Existing authenticated **Factory Dashboard** operators can manage all three shared **Codex Profiles**; there is no individual profile ownership model. Steady-state status reads (`GET /api/codex-admin`) inspect volumes outside `factory_state_operation` and use `codex_profile_status_records`, invoking the serialized state lock only when reconciliation is required.
- **Re-login.** An existing sign-in can be replaced. New authentication is staged separately and replaces the saved credentials only after successful sign-in; failed or cancelled attempts preserve the previous credentials. The page reports success only after the replacement is saved to the selected profile's persistent volume.
- **Attempt lifetime.** There is at most one pending Codex Login Attempt per profile within its target workspace, environment, and testing scope. Refreshing or reopening the page resumes that attempt instead of starting another. The attempt has an explicit Cancel action and expires within the device-code flow's 15-minute limit; cancellation and expiry stop the attempt and clean up its reservation.
- **Profile information.** Each profile shows its sandbox or refresher role, saved account identity when available, whether credentials are saved, availability and current owner, and the latest login result. A saved file is not proof of a currently valid provider session. Existing profiles without recorded account identity or dashboard login history show that information as unknown.

## Implementation implications

Use a backend worker with the pinned Codex CLI and an isolated temporary Codex home for the device-code exchange. Credentials remain in backend storage; the browser receives the verification URL, user code, supported account metadata, and attempt status. The existing workspace-scoped Bearer credential for read-only profile status must not authorize administrative login operations; those operations use the dashboard's existing authenticated backend access.

Extend shared coordination so login reservations, sandbox attachment, and quota credential reads/writebacks exclude one another across both CLI and dashboard entrypoints. Reservation checks and acquisition must be coordinated, rather than separate status checks followed by independent writes. Cancellation, timeout, or worker failure must not allow a stale worker to publish credentials after the reservation has been released or reassigned. Uncertain ownership remains unavailable until reconciled, following the existing conservative ownership rule.

Browser navigation does not cancel a backend attempt. Worker limits must allow the sign-in window and cleanup; the existing 10-minute quota worker limit is too short for this workflow. Terminal outcomes distinguish successful persistence, cancellation, expiry, and failure, and release reservations only when credential publication can no longer occur.

## Provider support

The pinned Codex version supports structured device-code login through its app-server protocol, including a verification URL, user code, completion notification, and cancellation. Device login must be enabled in the operator's ChatGPT account or workspace settings. See the [OpenAI app-server authentication guide](https://learn.chatgpt.com/docs/app-server#3b-log-in-with-chatgpt-device-code-flow) and [authentication prerequisites](https://learn.chatgpt.com/docs/auth#preferred-device-code-authentication-beta).
