# Single-Section Settings Sidebar Layout

**Status**: Accepted and implemented. Amends [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) (decision 14: Factory Settings layout), [ADR 0123](0123-scratchpad-issue-selection-and-work-on-issues-template.md), [ADR 0127](0127-configurable-quota-refresher-settings.md), [ADR 0128](0128-editable-issue-improvement-prompt.md), and [ADR 0132](0132-settings-export-and-credentials-transfer.md) for section layout and navigation. The [Providers amendment](#amendment-providers-section-2026-12-08) below adds the Providers section. The [search amendment](#amendment-search-results-keyboard-and-arrival-2026-12-17) below adds search results in the panel, keyboard shortcuts, sub-tab parameters, and runtime indexing. The [shell sidebar amendment](#amendment-shell-section-sidebar-2026-12-17) below moves the top-level tabs out of the horizontal bar and amends decision 1. The [settings sections split amendment](#amendment-settings-sections-split-and-opencode-2026-12-27) below adds the Workspace **OpenCode** section and moves Writing Model catalog, Prompts, and OpenCode ownership. The [Modal section amendment](#amendment-modal-section-2026-12-29) below adds the Integrations **Modal** section after **Connections**, moves Modal Profiles and Modal Apps ownership, and removes the page-load Modal Apps read. **Amended by** [ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md): the [Prompts retirement amendment](#amendment-prompts-section-retired-2026-12-29) below removes the Workspace **Prompts** section, leaving eleven sections including **Modal**, and resolves `?section=prompts` to **General**.

**Amended by** [ADR 0259](0259-remove-the-factory-test-user.md): the Workspace **Factory Test User** section is removed, leaving ten sections, and `?section=factory-test-user` resolves to **General**.

Factory Settings previously stacked all four sections (`General`, `Connections`, `Quota Refresher`, and `Backup and Transfer`) on one long vertical page with anchor jump links, and bundled `Writing Model`, `Default Repository`, both prompts, and `Host defaults` (with two separate save flows) under `General`. Operators only want to see and work within one section at a time, using a grouped sidebar navigation pattern modeled on T3 Code's settings layout.

## Decisions

1. **Shell framing.** `/settings` stays inside the Factory Dashboard shell (retaining the header and seven-tab navigation bar) while hiding the global `Filter apps, IDs, profiles...` input that does not apply to settings.
2. **Two-pane layout with six grouped sections.** On desktop, `/settings` uses a left settings sidebar and a right content pane that mounts only the selected section. Six sections sit under three sidebar groups:
   - **Workspace**: **General** (`Writing Model`, `Default Repository`, `Apply to running sandboxes`), **Prompts** (`Work on Issues Template`, `Issue Improvement Prompt`), and **Host Defaults** (`Git name`, `Git email`, `Timezone`, `Sandbox SSH public key`).
   - **Integrations**: **Connections** (`Modal Profiles`, `GitHub access`, `Cloudflare tunnel`, `Configuration store`, `Resource Plane`, plus the link to `Providers`) and **Quota Refresher** (`Ping Settings`, `Ping Interval`, `No-ping Period`).
   - **Data**: **Backup & Transfer** (`Settings Export`, `Import settings`, `Credentials Transfer`).
   Provider Sign-ins remain on `/providers`.
3. **Sidebar search and mobile navigation.** The sidebar includes a client-side **Search settings** filter that narrows sections by matching section titles and contained setting labels or descriptions (showing matching setting names) and navigates directly to the chosen section. On mobile viewports, a compact section selector above the active panel replaces the persistent sidebar so deep links open immediately and switching sections takes one tap.
4. **URL deep-linking and draft preservation.** The active section is tracked via `?section=<id>` (`general`, `prompts`, `host-defaults`, `connections`, `quota-refresher`, `backup-transfer`), matching `/providers?provider=...`. Legacy `#settings-*` anchors map to their owning section (and target card) so existing links from Builder, Quotas, and Scratchpad continue to work. Unsaved drafts are preserved across section switches with an unsaved indicator dot next to modified sections in the sidebar.
5. **Independent Save between General and Prompts.** `General` and `Prompts` each own an independent Save button over `PUT /api/settings` rather than sharing one Save action. Saving `General` updates `writing_model` and `default_repository` while omitting prompt fields so the backend preserves saved prompts; saving `Prompts` updates `work_on_issues_template` and `issue_improvement_prompt` alongside the saved `General` values without committing unsaved `General` drafts.
6. **Visual consistency.** `/settings` adopts T3 Code's two-pane sidebar and single-section framing while keeping the Factory Dashboard's warm light color tokens.

## Considered Options

- **Keep four stacked sections with tabs only.** Rejected: `General` would continue mixing unrelated prompt editors, model selection, and independently saved host defaults under two competing save flows.
- **Full-page Settings takeover hiding the main dashboard tabs.** Rejected: forces an extra click to jump between `Settings` and `Providers` or `Builder`.
- **Split Connections into five individual sidebar items.** Deferred: grouping the five write-only external service cards under `Connections` keeps the sidebar concise while still supporting keyword search via **Search settings**.

## Amendment: Providers section (2026-12-08)

**Status**: Accepted and implemented. Extends decision 2's Integrations group and decision 4's section list. It does not change the two-pane layout, sidebar search, draft preservation, or the independent Save actions.

Provider Sign-ins were the one credential area outside Factory Settings. Operators look for external accounts in Settings, so **Providers** joins **Connections** under **Integrations**, with the existing Provider tabs, Sign-in pages, and Codex Device Sign-ins section unchanged.

1. **Nine sections.** The section registry adds `providers` after `connections`. The Settings sidebar shows it in the **Integrations** group with the other credential areas.
2. **One deep-link shape.** `/settings?section=providers&provider=codex|claude|antigravity|opencode|host` selects a Provider tab, defaulting to `codex`. `?provider=` keeps its meaning; `?profile=` still means a Modal Profile.
3. **Legacy route.** `/providers` (with an optional `?provider=`) redirects to the matching Settings tab. The old `/codex-profiles`, `/claude-profiles`, and `/antigravity-profiles` routes remain removed without redirects.
4. **Navigation.** The top-level **Providers** entry is removed. **Settings** is the active top-level tab on every Provider tab, and the header Modal Profile selector still hides on the host-wide Antigravity and OpenCode tabs.
5. **Search.** The sidebar indexes each Provider tab and its Sign-ins, so Provider names and "device sign-in" reach **Providers** directly.

The separate [ADR 0125](0125-merge-provider-sign-ins-into-providers.md) amendment records the changed route; the Sign-in model, reservations, and credential scopes there stand.

## Amendment: Search results, keyboard, and arrival (2026-12-17)

**Status**: Accepted and implemented. Extends decision 3 (sidebar search and mobile navigation) and decision 4 (URL deep-linking). The two-pane layout, draft preservation, and independent Save actions stand. A modal command palette was considered and rejected: results stay in the page the operator is already reading.

1. **Results in the panel.** While the query is non-empty, `#settings-panel` lists matches across all sections, grouped as `Group → Section` with each entry's label and description. A section whose heading alone matches is one result. Opening a result clears the query. The active section stays mounted but hidden (React `Activity`), so card-level inputs keep what was typed during a search.
2. **Mobile and keyboard.** Below `xl` (1280px) the search box sits above the section picker. `/` or Cmd/Ctrl+K focuses the box unless focus is already in a text field. In the box, ArrowUp and ArrowDown move the highlighted result and wrap, Enter opens it, and Escape clears the query.
3. **Sub-tab parameters.** An entry names the sub-tab that holds it: `provider` (Provider account tabs), `schema` (Orchestration Spec schema tabs, now selected through the URL as Providers already was), and `sandbox` (the Host Defaults sandbox type). Opening an entry writes those parameters and its anchor, such as `/settings?section=providers&provider=claude#provider-tab-claude`. Legacy `#settings-*` anchors take their parameters from the registry.
4. **Arrival.** The target scrolls to the middle of the viewport and rings briefly (`.settings-arrival`). Arrival retries for about three seconds, which covers a sub-tab that renders after the jump.
5. **Complete index.** The static registry adds **Factory Host** and **Staging key**, and a rendered-container test fails when a settings card is neither indexed nor a section root. At runtime the index adds loaded Host Defaults rows (sandbox resources carry their type) and Orchestration Spec sections and object fields. Each field has a stable element id, `settings-orchestration-field-<section>-<path>`. Array items and dynamic maps are not indexed. The schema loads on the first search. The backend declares six Orchestration Spec sections (`t3`, `models`, `writing_model`, `fallback`, `prompts`, `opencode`), so there is no Subagents section to index.

## Amendment: Shell section sidebar (2026-12-17)

**Status**: Accepted and implemented. Amends decision 1 (shell framing). Decisions 2 to 6 stand as amended by the search amendment above: the grouped Settings sidebar, search, deep-linking, draft preservation, and independent Save actions are unchanged.

The twelve top-level tabs sat in a horizontal bar inside the page, so an operator scrolled back to the top of a tall section such as Connections or Orchestration to reach `Quotas`, `Usage`, or any other tab. Decision 1's "seven-tab navigation bar" is replaced by the following.

1. **One sticky sidebar on every Factory Dashboard page.** The twelve tabs move into a single `<nav>` beside the page content, pinned below the header and scrollable on its own on short screens. The page toolbar (the app filter and Launch Sandbox) stays at the top of the page content.
2. **Icon rail, then labels.** From `md` the sidebar is an icon rail. Each tab keeps its name as a tooltip and for screen readers. From `lg` the labels show, and a control collapses the sidebar back to the rail. The choice is a per-viewer preference kept in browser storage, and it is not shared between viewers.
3. **Drawer below `md`.** A menu button in the header opens the same `<nav>` as a slide-over drawer. It closes when a link is followed, on Escape, or from the backdrop. The sections exist once in the DOM, so each tab keeps a single `nav-tab-*` identifier.
4. **Factory Settings beside the shell sidebar from `xl`.** Below `xl` the compact header (with its search box) sits above the section picker (`#settings-mobile-section`), which is a sticky bar beneath the header, so a long section can switch sections without scrolling up. From `xl` the Settings sidebar sits beside the shell sidebar, pinned and scrollable. Below `xl` it is not shown, so the shell rail and the settings forms keep enough width at `md` and `lg`.
5. **Header height is published once.** The header writes its height to `--shell-header-h` on the document, and every sticky sidebar offsets from that value. This keeps the offsets right at each width and in the installed PWA's safe area ([ADR 0213](0213-factory-dashboard-installs-as-a-pwa.md)).

**Considered options.** Repeating the tabs inside `/settings` only was rejected, because it fixes one page and leaves the others. Merging the eleven Settings sections into the shell sidebar was rejected, because it makes a 23-item column with two levels.

## Amendment: Settings sections split and OpenCode (2026-12-27)

**Status**: Accepted and implemented. Amends decisions 2, 4, and 5 and extends the search amendment's sub-tab parameters and runtime index. The layout, sidebar search, keyboard arrival, and draft preservation decisions above stand. Decision 5's independent Save over `PUT /api/settings` is superseded for General (combined `PUT /api/agent-config` for Writing Model and catalog, with `PUT /api/settings` only for a changed Default Repository) and Prompts (`PUT /api/agent-config`); independent section Saves remain.

The Orchestration section mixed configuration that already has dedicated Settings sections. The sections are now:

1. **Eleven sections.** The Deployment section was removed by [ADR 0247](0247-remove-the-core-deployment-stack.md). **Workspace** holds **General**, **Prompts**, **Orchestration**, **OpenCode**, **Host Defaults**, and **Factory Test User**; **Integrations** holds **Connections**, **Devices**, **Providers**, and **Quota Refresher**; **Data** holds **Backup & Transfer**. The new **OpenCode** section edits the non-secret `opencode.settings` section of the Orchestration Spec; **Connections** keeps its **Modal Apps** card.
2. **Section ownership.** **General** is the sole **Writing Model** selector, Thinking Effort, readiness/fallback/reappearance notices, **Writing Model catalog** editor (overrides, custom entries, hides, reset), and **Default Repository**, with the single **Apply to running sandboxes** control and results. **Prompts** remains the sole **Issue Improvement Prompt** editor, saving through `PUT /api/agent-config`. **Orchestration** holds only structured **T3 defaults** controls and the advanced whole-spec **Raw YAML editor**. **OpenCode** holds structured `opencode.settings` controls with Save, Reset to default, status, and drift handling.
3. **Legacy links and search.** `?schema=models` and `?schema=writing_model` resolve to **General**, `prompts` to **Prompts**, `opencode` to **OpenCode**, and `t3` to **Orchestration**, rewriting the URL and removing the obsolete `schema` parameter. Legacy anchors `#settings-orchestration-schema-models`, `#settings-orchestration-schema-writing_model`, and `#settings-orchestration-apply` resolve to **General**, `#settings-orchestration-schema-prompts` to **Prompts**, and `#settings-orchestration-schema-opencode` to **OpenCode**; the existing Connections anchors `#settings-opencode` and `#settings-opencode-go` remain unchanged. Runtime search groups loaded schema fields under their owning sections and points moved fields at real anchors while T3 and OpenCode fields keep their rendered SchemaField IDs.
4. **Drafts and dirty state.** Draft state includes `opencode`, the General catalog draft contributes to `general`, and `orchestration` dirty reflects only T3 and Raw YAML edits. Unsaved drafts keep switching with the same section-preservation rules.

## Amendment: Modal section (2026-12-29)

**Status**: Accepted and implemented. Amends decision 2 (grouped sections) and decision 4 (URL deep-linking), and extends the search and legacy-anchor rules above. The two-pane layout, sidebar search, keyboard arrival, draft preservation, and independent Save actions stand.

Modal Profiles and Modal Apps previously sat under **Connections** (decision 2, as amended on 2026-12-27), mixing modal.com resources with external-service credentials. They now have their own section:

1. **Twelfth section.** **Integrations** holds **Connections**, **Modal**, **Devices**, **Providers**, and **Quota Refresher**; **Modal** sits immediately after **Connections**. **Modal** contains **Modal Profiles** first, then **Modal Apps**. **Connections** keeps its other credential cards and renders neither Modal card. The Setup page continues to reuse **Modal Profiles**.
2. **Modal Profiles and Modal Apps.** **Modal Profiles** continues to load stored profiles on startup and manage them as before. **Modal Apps** makes no request when any Factory Dashboard page opens or when the **Modal** section opens, and it does not call the backend `GET /api/modal-apps` saved-snapshot route. Before the first **Refresh Modal Apps** it shows a not-yet-refreshed prompt with no App rows. Only that button issues `POST /api/modal-apps/refresh`. A full page reload starts unrefreshed again; navigation within the same page load keeps the last refreshed list. The backend `GET /api/modal-apps` route remains unchanged.
3. **Collapsed Profile disclosures.** After a refresh, each configured Modal Profile renders as a native `<details>` disclosure that starts collapsed. Its summary shows the profile name, environment, and live-App count once known (omitted until the Profile has been refreshed); expanding it shows refresh status, timestamps, errors, Select all, App rows with checkboxes and metadata, Stop App, and Stop selected. Refresh error retention, Stop confirmation, and per-App failure behavior are unchanged.
4. **Search and legacy anchors.** Search entries for **Modal Profiles** and **Modal Apps** live under **Modal** and link to `/settings?section=modal#settings-modal-profiles` and `/settings?section=modal#settings-modal-apps`. Legacy anchors `#settings-modal-profiles` and `#settings-modal-apps`, including old links shaped `/settings?section=connections#settings-modal-...`, resolve to **Modal** and rewrite to the `section=modal` URL.

## Amendment: Prompts section retired (2026-12-29)

**Status**: Accepted and implemented by PR #1115 under [ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md). Amends decision 2 (grouped sections), decision 4 (URL deep-linking), the 2026-12-27 settings-sections-split amendment, and the 2026-12-29 Modal amendment's section count; the two-pane layout, sidebar search, keyboard arrival, draft preservation, and independent Save actions stand.

The **Workspace → Prompts** section and the **Issue Improvement Prompt** editor are removed with Scratchpad. Keeping the 2026-12-29 Modal amendment, the sidebar has eleven sections:

1. **Eleven sections including Modal.** **Workspace** holds **General**, **Orchestration**, **OpenCode**, **Host Defaults**, and **Factory Test User**; **Integrations** holds **Connections**, **Modal**, **Devices**, **Providers**, and **Quota Refresher**; **Data** holds **Backup & Transfer**. **Modal** remains immediately after **Connections**.
2. **Legacy links.** `?section=prompts` falls back to **General**, and `?schema=prompts`, `#settings-prompts`, `#settings-issue-improvement`, and `#settings-orchestration-schema-prompts` resolve to **General** and reveal the General panel with the obsolete parameter rewritten or removed. The `prompts` section is absent from the settings registry, search, and drafts.

## Amendment (2027-01-01): Factory Test User section retired (ADR 0259)

**Status**: Accepted and implemented. Amends the section count of decision 2 and the 2026-12-29 Prompts amendment; `?section=factory-test-user` resolves to **General**.

[ADR 0259](0259-remove-the-factory-test-user.md) removes the Workspace **Factory Test User** section. The sidebar has ten sections: **Workspace** holds **General**, **Orchestration**, **OpenCode**, and **Host Defaults**; **Integrations** holds **Connections**, **Modal**, **Devices**, **Providers**, and **Quota Refresher**; **Data** holds **Backup & Transfer**. `?section=factory-test-user`, its legacy `#settings-factory-test-user*` anchors, and its search entry resolve to **General** and reveal the General panel with the removed section absent from the registry, search, and drafts.
