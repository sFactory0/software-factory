# Factory Settings menu design

Status: implemented from the agreed design interview.

## Problem and scope

Factory Settings has become a long scrolling page. Its existing four anchor
links move through that page without reducing the amount of visible content.
The replacement shows one selected category at a time. This change is confined
to Factory Settings; Providers and Quotas remain separate dashboard areas.

## Confirmed decisions

The desktop layout has a menu beside the selected panel. On mobile, a dropdown
above the panel provides the same destinations.

| Category | Contents |
| --- | --- |
| General | Writing Model and Default Repository |
| Issue prompts | Work on Issues Template and Issue Improvement Prompt |
| Host defaults | Git identity, timezone, sandbox SSH public key |
| Connections | Submenu with a separate panel for each Connection: Modal Profiles, GitHub access, Cloudflare tunnel, Configuration store, Resource Plane |
| Quota Refresher | Ping Settings, Ping Interval, No-ping Period |
| Backup and Transfer | Settings Export, settings import, Credentials Transfer |

The tunnel domain stays under Connections → Cloudflare tunnel, where it is
currently edited. It is excluded from Host defaults.

Switching categories or Connections retains unsaved drafts for the duration of
the Settings visit. Navigation does not save edits automatically. Leaving
Settings discards drafts, matching the existing behavior.

General and Issue prompts each have their own Save control, which saves only
that category's fields. Host defaults and Connections keep their existing
individual save controls. The atomic PATCH save contract prevents saving Issue prompts from overwriting
General values.

Menu selection is reflected in the URL. Refresh and browser Back/Forward
restore the selected panel, and existing `/settings#…` links remain valid.
Opening Settings without a destination, or with an unrecognized destination,
selects General.

Selecting Connections itself opens Modal Profiles. Desktop navigation exposes
the five Connections in a submenu; the mobile dropdown lists them as grouped
options. A link to a specific Connection opens that Connection directly. Links
to individual settings, such as the Issue Improvement Prompt, reveal the
containing panel and reach the requested field.

### Applying the Writing Model

General contains **Apply saved Writing Model to running sandboxes**. It applies
only the saved Writing Model, and is disabled while that model has unsaved
changes. Unsaved Default Repository, prompt, or other Settings edits do not
disable it. The existing per-sandbox outcomes remain available.

### Import and unsaved edits

Before applying an import that would replace settings with unsaved edits, ask
the operator to confirm discarding the affected drafts. Cancelling preserves
the drafts and applies nothing.

After a successful import, refresh affected panels from saved values and clear
only drafts for successfully imported fields. Drafts for skipped or failed
fields, and unrelated drafts, remain intact. Drafts in a panel that is currently
hidden count as unsaved edits for this check.

UI category boundaries do not change Settings Export or Credentials Transfer
formats or existing import-section boundaries. In particular, an imported
`factory_settings` section still includes General and Issue prompts together.

### Operations in progress

The operator can switch categories while a save or verification is running.
Its progress and result survive the switch and are visible on returning to the
originating panel. Disable duplicate or conflicting actions until it finishes;
this includes operations in different panels that would replace the same
values. Navigation itself does not cancel an operation or submit a draft.

## Acceptance scenarios

- Open Settings without a destination: General is visible and selected.
- Select Issue prompts: only that panel is visible. Reload or use browser
  Back/Forward: the URL determines the selected panel.
- Follow an existing Setup Checklist Connection link, the Quotas settings
  link, or the Scratchpad Issue Improvement Prompt link: the relevant panel
  opens and the requested setting is reachable.
- Edit a prompt, switch to General, save a Default Repository change, and
  return: the prompt draft remains unsaved and unchanged. Saving prompts does
  not write General values, even if another operator changed them meanwhile.
- Edit a Connection, visit another Connection, and return: the draft remains.
  Leave Settings and return: unsaved drafts have been discarded.
- Change the Writing Model without saving: Apply is disabled. Save it: Apply
  uses that saved model. Editing only a prompt does not disable Apply.
- Import values overlapping a hidden panel's draft: confirmation is required.
  Cancel preserves it; successful import shows the imported saved values.
  A skipped or failed field retains its draft.
- Start a save or verification and switch categories: it continues, a
  conflicting action is disabled, and returning shows its progress or result.
- On mobile, the dropdown exposes every category and individual Connection.

## Implementation scope

The work includes the menu and panel layout, URL selection and legacy-anchor
mapping, retention of transient form state during a Settings visit, and a save
contract that writes only the submitting category's fields. It also includes
import refresh and draft handling, and progress/conflict handling across panels.

The dashboard documentation and affected verification cover this behavior. Providers and Quotas remain separate, and the
existing glossary meanings and transfer-file formats remain applicable.

## Compatibility with the previous implementation

The legacy PUT save API requires a Writing Model; it remains available. The new
PATCH API atomically changes only submitted fields. Omitting the
Default Repository clears it; omitting a prompt preserves that prompt. A
prompt-only form therefore cannot safely save its own fields without an API
change: supplying a stale Writing Model or Default Repository can overwrite
another save. Current writes are last-write-wins.

Apply to running sandboxes reads only the saved Writing Model. It does not
apply the Default Repository or either prompt, and reports results per sandbox.

Settings import groups Writing Model, Default Repository, and both prompts in
one `factory_settings` section, independently of UI categories. The previous import implementation did not refresh the other Settings forms. Retained drafts must be considered
when defining import behavior so a later save does not silently overwrite an
imported value.

Existing links target both sections and individual fields. A destination such
as the Issue Improvement Prompt must reveal its containing panel as well as
reach the field. Component-local drafts survive panel navigation because inactive panels remain
mounted and hidden for the duration of the Settings visit.

## Relationship to existing decisions

This proposed layout replaces the four-section arrangement in
[ADR 0130, decision 14](../adr/0130-host-configuration-in-the-factory-dashboard.md).
The layout amendment is recorded on that ADR.
The settings visit remains the lifetime of transient form state, consistent
with [ADR 0119](../adr/0119-dashboard-domain-modules.md).
[ADR 0132](../adr/0132-settings-export-and-credentials-transfer.md) defines
import sections and the distinction between Settings Export and Credentials
Transfer; changing the menu does not itself change those file formats.
