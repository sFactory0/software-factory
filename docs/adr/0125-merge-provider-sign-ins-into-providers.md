# Merge Provider Sign-ins into One Providers Section

**Status**: Accepted (Amends the dashboard naming and routes recorded in [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md); its rules about login behavior stand). **Amended** by the [Providers location amendment](#amendment-providers-lives-in-factory-settings-2026-12-08) below.

The Factory Dashboard's three provider pages (Codex Profiles, Claude Profiles, Antigravity Profiles) become one **Providers** section: a single page with one tab per Provider, selected by the URL query `/providers?provider=codex|claude|antigravity` (default `codex`). Each saved provider login is now a **Sign-in**, and the word "profile" means only a **Modal Profile**. This is a change of structure and vocabulary; no login, reservation, or credential behavior changes.

## Context

The three retired Sign-in records, now consolidated in [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md), each added a separate dashboard page and each called its unit a "profile". The word was overloaded three ways: a **Modal Profile** (a named Modal credential configuration), the A, B, or C slot of a Codex or Claude pool, and an Antigravity identity. The header's Modal Profile selector sat above pages where "profile" meant something else, and the Antigravity page did not use it at all.

The obvious replacement, "account", is already taken. The glossary uses it for the Anthropic or ChatGPT identity, the launch preview card has a **Saved account** field, and the **T3 Connect Account** is a different thing again.

The three pages also shared one shape (a list of saved logins, each with a status and a login action) and one model (several logins can belong to one external identity and then share its quota), but nothing on screen said so. Each page polled its own backend route.

## Decisions

1. **One Providers section.** One page, one tab per Provider (Codex, Claude, Antigravity), selected by `?provider=` and defaulting to `codex`. Only the active tab polls its backend route. Further Providers can join as tabs.
2. **Sign-in is the unit.** Codex Sign-in, Claude Sign-in, and Antigravity Sign-in replace "Codex Profile", "Claude Profile", and "Antigravity Profile". A Login Attempt is a bounded attempt to establish or replace one Sign-in's saved login.
3. **Provider Account names the external identity.** A ChatGPT account, an Anthropic subscription, or a Google account that a Sign-in authenticates. Several Sign-ins can belong to one Provider Account and then share its quota. That is the reason A and C can be two Sign-ins that deliberately sit on one subscription.
4. **Sign-in Pool replaces Profile Pool.** The Sign-ins A, B, and C of one Provider within one Modal Profile's environment, with the holds on them: Sandbox Claims and the time-limited Login Attempt and Quota Refresher reservations. Antigravity Sign-ins stay outside it, as recorded in [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md).
5. **"Profile" means Modal Profile only.** The glossary's `_Avoid_` lines map each old term ("Codex Profile", "Claude Profile", "Antigravity Profile", "Profile Pool", "unqualified profile") to its new one.
6. **Modal Profile selectors only where they apply.** The Codex and Claude tabs keep the header Modal Profile selection and their inline selector, because their Sign-ins live in volumes of one Modal Profile's environment. The Antigravity tab is host-wide, so the header selector is hidden there, which makes the rule that a host-wide Provider needs no Modal Profile selector visible instead of implied.

## Considered Options

- **Rename Profile to Account.** Rejected. For Codex and Claude, A and C may sit on one subscription on purpose, so "Account A" and "Account C" would name the same thing twice, and "account" is already used for the T3 Connect Account and for the external identity. The unit and the identity need different words.
- **Keep three pages.** Rejected. It triples the polling and the navigation entries, and nothing on screen would show that Sign-ins share a model and a quota with their Provider Account.
- **Stack all three Providers on one page.** Rejected. It still triples the polling, and it puts a Modal Profile selector next to a section it does not apply to.
- **Redirect the old routes to the new tabs.** Rejected. The old routes are dropped outright instead of keeping three legacy paths alive for a rename, accepting that old bookmarks may break.

## Consequences

- `/codex-profiles`, `/claude-profiles`, and `/antigravity-profiles` are removed with no redirects. Navigation, in-dashboard links, and the docs point to `/providers?provider=...`.
- `?profile=` keeps meaning the Modal Profile everywhere it is used; `?provider=` selects the tab. The two never overlap.
- Backend HTTP paths (`/api/codex-admin`, `/api/claude-admin`, `/api/antigravity-admin`, `/api/codex/profiles`, `/api/claude/profiles`), Python modules (`profile_pool`, `claude_login`, and so on), environment variables (`CODEX_PROFILE_VOLUME_PREFIX`, `CLAUDE_PROFILE_VOLUME_PREFIX`), Modal Volume names, the in-sandbox `codexprofile` and `claudeprofile` commands, and JSON wire field names (`profiles`, `profile`, `accounts`) intentionally keep the old words. Renaming them would break running sandboxes and older clients for no operator-visible gain.
- Existing ADR text stays as history and keeps the old terms. [ADR 0117](0117-profile-pool-behind-provider-adapters.md)'s "Profile Pool" is now the Sign-in Pool, and its module stays `sandbox/profile_pool/`. [ADR 0124](0124-remove-test-credential-volumes.md) uses the new vocabulary.

## Amendment: Providers lives in Factory Settings (2026-12-08)

**Status**: Accepted and implemented. Amends decision 1's location and the first Consequences bullet; the tab structure, the **Sign-in** vocabulary, and every credential and reservation behavior above stand.

Operators manage external accounts in settings, and the Factory Dashboard already has a Settings area with an **Integrations** group. Moving the Provider tabs there puts Sign-ins beside Connections, where an operator expects to find them, and removes a top-level navigation entry that only held credentials.

1. **One Settings section.** **Factory Settings → Integrations → Providers** renders the existing Provider tabs, the same Sign-in pages, and the Codex Device Sign-ins section. The tab registry, tab order, default (`codex`), and the Modal Profile rules do not change.
2. **Canonical URLs move.** The tab URL becomes `/settings?section=providers&provider=codex|claude|antigravity|opencode|host`, with `codex` as the default. Navigation, in-dashboard links, Setup Checklist actions, and the docs use this URL.
3. **Old bookmarks keep working.** `/providers` (with an optional `?provider=`) redirects to the matching Settings tab. This does not reopen the old `/codex-profiles`, `/claude-profiles`, or `/antigravity-profiles` routes, which remain removed without redirects.
4. **Credential scope is unchanged.** Codex B and Claude B remain reserved for the Quota Refresher; A/C serve sandboxes; Antigravity, OpenCode, and Factory Host Sign-ins remain host-wide. The header Modal Profile selector is hidden on the host-wide tabs exactly as before.

### Consequences

- The top-level **Providers** navigation entry is gone; the **Settings** entry owns the section.
- Search settings indexes each Provider tab and its Sign-ins, so "Codex", "Antigravity", "device sign-in", and "OpenCode" still reach the section.
- Backend routes, Host Configuration keys, Python modules, credential stores, and wire fields are unchanged.
