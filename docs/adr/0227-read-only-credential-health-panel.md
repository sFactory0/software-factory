# Read-Only Credential Health Panel

**Status**: Accepted (2026-12-21). Settles slice Q3 of [issue #269](https://github.com/sFactory0/software-factory/issues/269) as recorded in decision issue [#708](https://github.com/sFactory0/software-factory/issues/708). Builds on [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) (decisions 5 and 16) and [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) (decision 1). Adds no Decision record, inbox or approval queue, so [ADR 0226](0226-retire-decisions-from-the-core-factory-stack.md) stands.

## Context

Factory Settings > Connections has one write-only card per Connection. None of them says whether a credential the Factory Backend needs is present or usable. The operator learns that from `modal-sandbox doctor credentials`, which runs on a host shell and checks the Resource Plane admin token with one read-only call. The dashboard has no equivalent.

The doctor reads only the process environment and the factory-root `.env`. A token saved only in Host Configuration therefore reads as unset, although [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) (decision 16) requires presence to read the saved value. Giving or refreshing a credential is an operator decision, and [VISION](https://github.com/YoungMahesh/software-factory/blob/main/VISION.md) principle 11 places it in the Factory Dashboard. Reading whether a credential works is a status read, which the dashboard may show without asking the operator to act.

## Decisions

1. **One read-only panel, status only.** Factory Settings > Connections shows a **Credential health** card. It lists each credential name in the credentials map (`sandbox.credentials_map`) with its group, its name, its state and where a set value came from. The card has no field, no copy action, no reveal action and no import action. It shows no value, no masked hint, no line of the host `.env` and no exception text. The write-only Connection cards keep their manual save, replace and remove behavior.
2. **Two routes over one report.**
   - `GET /api/host-config/credential-health` returns the saved status. It reads the process environment and the Host Configuration store. It contacts no provider and opens no `.env` file.
   - `POST /api/host-config/credential-health/refresh` is the explicit Refresh. It runs the admin-token hook once. Nothing else calls it: no timer, no page load, no save and no automatic retry, as [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) (decision 1) requires.

   Both return the same bounded shape: one item for each credential name in the map, with `group`, `label`, `state` (`set`, `unset`, `pinned`, `unpinned` or `unknown`), `ok`, `origin` (`saved`, `environment`, `dashboard`, `default`, `derived` or `null`) and `probe`. The `probe` value is `not-run`, `accepted`, `rejected`, `unreachable`, `not-checked` or `null`, and it is set for the admin token only. The response carries no free text. The dashboard writes all wording.
3. **Verification hook for the Resource Plane admin token.** The hook makes one read-only `list_projects` call with the saved admin token, the call the doctor has always made. It classifies the answer:
   - `accepted`: the server authenticated the call. A tool-level refusal after authentication still counts as accepted.
   - `rejected`: HTTP 401 or 403.
   - `unreachable`: a transport error, any other HTTP status, or an answer that is not a Resource Plane response.
   - `not-checked`: no Resource Plane domain or no admin token is available, so no call is made.

   The hook lives in its own probe module beside the map. It is not `Key.verify`. Saving a token keeps its existing shape check, and a save never runs the hook ([ADR 0130](0130-host-configuration-in-the-factory-dashboard.md), decision 5). A Resource Plane outage therefore cannot refuse a valid token.
4. **A saved value is the presence source on a Factory Host.** Inside a Factory Backend process, presence checks the stored Host Configuration value of each registered key that feeds a credential name (its launch or seed variable). A stored value makes the row `set` with origin `saved`, and it takes precedence over the environment, as the Connection readers already do on a host. Outside a Factory Backend process, presence reads only the environment and the factory-root `.env`, as before.
5. **The CLI text does not change.** `modal-sandbox doctor credentials` renders from the same report. Its output is pinned for nine scenarios: usable, nothing set, rejected, unreachable, HTTP 503, store unreachable, a fallback token name, a dashboard-delivered copy and a `.env`-only setup. A refactor therefore cannot change a byte. The CLI consults the Host Configuration store only when it runs inside a Factory Backend process. On a host shell it still reads the environment and the `.env`, so a value saved only in Factory Settings reads as unset there. Letting a host-shell command read the backend's store is a separate decision and is not taken here.
6. **Failures map to fixed text.** The route never forwards an exception message, an HTTP error body, a probe detail or a store error. The hook classifies every failure into the states above, and the route returns the state only. Tests send a sentinel secret through each failure path and assert that it appears in no response.
7. **No browser action reads a secret from the host `.env`.** The panel offers nothing that reads, imports, copies or reveals a value from the host `.env` or from the environment. The only write path for a credential stays the manual, write-only Connection card. Refresh runs the admin-token hook and nothing else.
8. **Probe results are held by the page, not stored.** A page load shows the admin token as not checked yet, and the operator's Refresh checks it again. A stored probe result would need a retention rule and an amendment to this record.

## Rejected alternatives

- **Run the admin-token check on page load or on a timer.** Rejected. [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) (decision 1) forbids automatic contact with a provider, and the Resource Plane is one the factory operates.
- **Put the hook in `Key.verify`.** Rejected. A read-only probe would become a save gate, so a transient outage would refuse a valid token.
- **Forward the doctor's detail text.** Rejected. The detail names the Resource Plane address and carries raw store and transport messages. Fixed states are the contract.
- **Read the host `.env` from the route to fill the panel.** Rejected. The Factory Backend reads its environment and its store, not the `.env`, and the panel should show what the backend uses.
- **A credential approval or refresh queue.** Rejected by [ADR 0226](0226-retire-decisions-from-the-core-factory-stack.md).

## Consequences

- The panel's own state is local and cheap to read. Only Refresh contacts the Resource Plane.
- The credentials map and the Host Configuration registry stay the only declarations. Presence derives the saved key from the registry's launch and seed variables, so no name is declared twice.
- The host-shell CLI keeps its earlier behavior, which the pinned CLI scenarios enforce.
- The Connection cards and their save paths are unchanged.
- The operator can see on the panel which credentials are saved and whether the Resource Plane accepts the admin token, without a host shell.

## Verification contract

- The CLI text and exit code are pinned against `sandboxes/tests/test_host_key/doctor_credentials_golden.json` for nine scenarios.
- The probe is tested with a mocked `list_projects` for accepted, rejected and unreachable, and for not-checked when no token is available.
- The routes are tested through the authenticated application: basic auth is required, GET makes no Resource Plane call, POST makes exactly one, no response contains a credential value, and the response keys contain no `hint` or `value`.
- The dashboard card is tested for its Refresh-only behavior, and its client is tested for the GET and POST paths and for fixed error handling.
