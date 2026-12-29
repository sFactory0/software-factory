# Dashboard Domain Modules

**Status**: Accepted and implemented (Amends [ADR 0096](0096-nextjs-sandbox-dashboard-and-bff.md), which placed all shared Factory Dashboard state in one `DashboardProvider`; the page structure, routes, and BFF proxy it decided are unchanged). **Amended by**: [ADR 0121](0121-explicit-sandbox-selection-replaces-prime-sandbox.md) — explicit sandbox selection replaced Prime Sandbox in the Builder and Inventory modules. **Amended by**: [ADR 0239](0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md) — the Builder domain module and its Builder Workspace inventory are removed; the other modules keep their boundaries. **Amended by** [ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md): the Scratchpad notes domain module and issue editor are removed with Scratchpad; the remaining dashboard modules keep their boundaries.

The Factory Dashboard's single 1,383-line React context is split into framework-free domain modules, each with a small interface, one place for its fetching, polling, stale-response guards and mutations, and tests that run through that interface without mocking React.

## Context

`components/dashboard-provider.tsx` exposed 73 members through one `useDashboard()` and held 43 `useState` calls. It mixed five unrelated data domains with the plumbing they needed:

- **Poor locality.** Four raw React dispatchers (`setBuilderDraft`, `setSelectedNotes`, `setRawDraft`, `setFactorySettings`) were part of the interface, so the rules for changing that state lived in callers: about 30 `setBuilderDraft` sites in the Builder page rewrote the draft (repository versus new-app mode, VM versus XFCE, model versus thinking level), and the Settings and Scratchpad pages built their own requests and then poked the setters.
- **Duplicated rules.** Four near-identical in-flight guards (20 `InFlightRef` references), a refresh sequence number plus a separate pair of generation counters for T3 Connect, and a 60-second cost throttle checked in two places. Three polling loops had three cadences in two different providers, so the shared provider could not see Quotas' loop.
- **Fragile tests.** `dashboard-refresh.test.ts` replaced React's `useState`, `useRef`, `useCallback`, `useMemo` and `useEffect` and called the provider function directly to reach its callbacks, and four other tests hand-built a `useDashboard` stub. Every new context member forced updates to each stub. Vitest runs in plain `node` with no DOM and no testing library, so there was no other way to reach the logic.
- **Change pressure.** The provider appeared in 10 of the last 40 commits that touched the dashboard; the most recent, Factory Settings, changed about 60 lines of it.

The repository already had the better shape twice: `createLaunchObserver(deps)` behind a thin `useLaunchObserver`, and `IssueEditor` with `subscribe` and `snapshot` read through `useSyncExternalStore`.

## Decisions

1. **Framework-free modules with one thin React layer.** A domain module is `createX(deps)` returning `{ snapshot(), subscribe(), ...intent methods }`. Snapshots are immutable and keep their identity until something changes. Dependencies are injected, so the seam is where a test or a different adapter plugs in. One generic hook, `useModule`, turns any module into `useSyncExternalStore` and returns snapshot fields beside its methods. A component re-renders only for the modules it reads, where before any change re-rendered every consumer of the single context.
2. **Five domain modules.**

   | Module | Owns | Interface |
   | --- | --- | --- |
   | **Inventory** | Builder Workspaces, Prime Sandboxes, Development Sandboxes, Filesystem Snapshots, sandbox costs | `refresh(slice)`, `refreshCosts()`, `reload()`, `reloadSilently()`, `setAutoRefresh()`, `openFactoryApp`, `deleteFactoryApp`, `terminateSandbox`, `deleteSnapshotRecord`, `recordPairUrl` |
   | **Builder** | the launch draft, models, Launch Requests and their tracking | `update`, `toggleRepository`, `clearRepository`, `selectCustomRepository`, `selectModel`, `selectTemplate`, `setVm`, `setXfce`, `loadPrompt`, `submit`, `relaunch`, `track`, `dismissLaunch` |
   | **Scratchpad notes** | the Scratchpad Catalog, selected note, Raw Note draft | `load`, `refresh`, `select`, `remove`, `editRawDraft`, `saveRaw` |
   | **Factory Settings** | Factory Settings with the Repository Catalog | `load`, `refreshRepositories`, `save`, `applyToRunning`, `defaultSelection` |
   | **T3 Connect** | the T3 Connect Account and each sandbox's T3 Connect Link | `refresh`, `startLogin`, `cancelLogin`, `disconnect`, `setSandboxLink` |

   Factory Settings and the Repository Catalog are one module because the Default Repository preselection (ADR 0115) is derived from both. Costs stay in Inventory: one stale-profile guard spans all four lists, refreshing Builder Workspaces or Prime Sandboxes also fetches costs, and every mutation ends in a reload, so splitting them would only turn that coupling into cross-module calls. A new dashboard area adds a module, not members to a shared interface.
3. **Three shared dependencies, nothing else.** **Feedback** (`notify`, `confirm`, rendered once by `FeedbackViewport`), **Modal Profile** selection (`current`, `select`, `onSelect`, remembered in the browser), and **Route** (a lazily read path). The search filter is a two-member context owned by the shell and the build identities a hook with its own fetch; `autoRefresh` belongs to Inventory.
4. **Mutation rules live behind the interface.** No raw dispatcher is exposed. Where a method returns an outcome (`save`, `applyToRunning`, `saveRaw`) the module still performs the request, validation and toast, while transient form state (the unsaved Settings draft, a spinner, the last error) stays in the page so it resets when the operator leaves, as before.
5. **Inventory is split by rule inside, not by file size.** A stale-profile guard, a cost policy, per-list in-flight guards, route-aware reload completion, the route-scoped poll and the mutations are separate internal files behind one small `index.ts`. The interface is a state snapshot plus intent methods. Inventory subscribes to Modal Profile's `onSelect`, so switching profile reloads for that profile and drops anything still in flight for the previous one; no caller passes a profile override around.
6. **One bootstrap, one set of adapters.** `createDashboard()` wires the modules to each other and its `start()` performs first load in the order that existed before: restore the Modal Profile, load profiles, models, Factory Settings with the Repository Catalog and the Scratchpad catalog together, start the Builder on the Default Repository, load Inventory, then follow a `?launch=` Launch Request. It runs once however often React starts it. `DashboardHost` is the only React adapter that creates, starts and stops the modules; `DialogHost` owns which dialog is open and reads each dialog's data from the modules. Browser access (storage, navigation, the `?launch=` URL parameter, the unload guard) sits behind a `BrowserPort` with a window adapter and a test fake.
7. **Tests at the interface, replacing the old ones.** Each module is tested with a fake backend (stubbed global `fetch`), deferred promises and fake timers. The four-list by response-or-body stale-profile cases from the hook-mocking test now run against Inventory and Modal Profile together; the React-mocking test and the hand-built stubs are deleted. Pages are server-rendered once each with real modules seeded from a snapshot, which mounts the hook layer, the one part the node-only environment cannot otherwise exercise.

## Considered Options

- **One React context per domain, tested with jsdom and Testing Library.** Rejected: it adds dependencies and a lockfile change, and keeps polling and stale-response logic inside hook lifecycles that are hard to drive in tests.
- **A slice registry for Inventory** (a new list is a declared descriptor, with generic refresh and poll). Rejected after a design comparison: it loses type safety and call-site clarity, and the owner's constraint that a new area must not grow a shared interface is met by giving the area its own module.
- **A two-method Inventory** (`refresh(request)` and `act(command)`). Rejected: `act` becomes a grab bag, and `refresh({ slices })` hides which refreshes also fetch costs.
- **A shared polling helper.** Rejected: the two loops differ in what restarts them, so the helper would be an interval wrapper that fails the deletion test.
- **Merging Factory Settings with Scratchpad notes**, or splitting costs from the other lists. Rejected for the reasons in decision 2.

## Consequences

- No visual or behavioural change is intended. Existing quirks are preserved on purpose so this stays a refactor: refreshing Builder Workspaces or Prime Sandboxes fetches costs without the 60-second throttle (so the Builder's poll fetches costs every tick), a list's in-flight guard survives a profile switch, a failed list request leaves the previous rows in place, and routes match by prefix (`/sandboxes*`).
- Quotas keeps its own provider (a separate module with its own cadence and no cross-domain coupling), and `IssueEditor` stays as it was, now read through `useIssueEditor()` with its unload guard behind the `BrowserPort`.
- The largest new file is about 200 lines; the 1,383-line provider and `hooks/use-launch-observer.ts` are deleted.
- The dashboard's test suite grows from 80 tests in 14 files to well over twice that, with no test that replaces React's hooks.
- The hook layer is deliberately one helper plus one-line accessors because it is not unit-testable here; correctness of the wiring rests on the per-page server-rendering tests and a local run against a stub backend.
- `pnpm lint` was failing before this change (a `react-hooks/set-state-in-effect` error in the fresh sandbox modal); it was fixed first, in its own commit, so every commit in the series passes typecheck, lint and tests.

## Amendment: Scratchpad retirement (2026-12-29)

[ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md) retires Scratchpad from the Core Factory Stack. The **Scratchpad notes** domain module (the Scratchpad Catalog, selected note, and Raw Note draft) and `IssueEditor` are removed; no Scratchpad module remains. The remaining domain modules and their boundaries stand as amended by [ADR 0121](0121-explicit-sandbox-selection-replaces-prime-sandbox.md) and [ADR 0239](0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md).
