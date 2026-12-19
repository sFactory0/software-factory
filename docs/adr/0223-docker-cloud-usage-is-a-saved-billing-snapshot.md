# Docker Cloud Usage Is a Saved Billing Snapshot From Docker's Billing API

**Status**: Accepted and implemented in the repository on 2026-12-18; live verification with a connected Docker account pending (builds on [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md), [ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), and [ADR 0210](0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md); applies principles 8 and 12 of `VISION.md`).

The Factory Dashboard's Sandboxes page shows Modal Workspace usage through Modal's billing summary API, but it had no equivalent for Docker Cloud Sandboxes. Docker Cloud has no workspace grouping: one **Docker Connection** on the Factory Host holds one Docker account, and one account-wide billing record covers all of that account's activity. Docker's public Sandboxes REST API has no billing operation, while the Sandboxes web console's **Usage & billing** page reads an experimental Connect RPC service, `platform.v1.BillingService`, at `https://sandboxes.docker.com/api` with the same Docker login audience as the saved connection.

## Decisions

1. **Docker Cloud usage is account-wide.** The Sandboxes page shows a **Docker Cloud usage** section, separate from **Modal Workspace usage**, titled with the Docker account behind the saved Docker Connection. It is read-only and changes no launch, per-sandbox cost display, or Modal launch gate.
2. **Docker's billing API is the source.** A small adapter in `sandboxes/sandbox/docker/_billing.py` reads `platform.v1.BillingService.GetBillingSummary` through the Connect JSON protocol with the host-held Docker Connection token. It returns only a fixed-shape summary, keeping every reported credit balance; the token never reaches the browser, response, or error message. A refused or unavailable billing read becomes a fixed, safe error. Whether the existing device-flow token is accepted by this internal billing service must be live-verified with a connected Docker account; if it is refused, the auth path is revisited before relying on the card.
3. **Saved snapshot, explicit Refresh.** `sandboxes/sandbox/docker/_usage.py` stores the fixed-shape summary, keeping every reported credit balance, in the existing `provider_snapshots` table under dataset `docker-usage`, scoped to the current Docker account. `GET /api/docker-usage` reads only that saved snapshot and never contacts Docker. Only `POST /api/docker-usage/refresh` contacts Docker; a failed refresh keeps the previous successful snapshot and timestamp with the error visible. A reconnect to another Docker account never shows the previous account's figures. The card is omitted while Docker is disconnected and otherwise shows the not-yet-refreshed state titled with the saved Docker Connection account.
4. **Figures and unavailable values.** The card shows **Recorded usage** (`nextBill.usageTotal`), **Credits applied** (`nextBill.creditsApplied`), and **Available compute balance** from each reported `credits[].remaining` balance, shown separately and never summed across currencies. It shows Docker's billing-cycle dates, the last successful refresh time, a stale marker and error when applicable, and a **Verify in Docker billing** link. Missing or invalid figures are `Unavailable`, never zero; compute credits are separate from Docker AI Models inference credits.

## Alternatives

- **Estimate usage from the Factory's Docker launch records.** Rejected. It misses activity outside Software Factory and Docker Offload, cannot show Docker credits or the billing cycle, and embeds a price table that can drift.
- **Read Docker on page entry like the Modal card.** Rejected. ADR 0199 and ADR 0200 make external data a saved snapshot refreshed only by an explicit operator action; the Modal card's older behavior stays unchanged.
- **Keep the fallback only in memory.** Rejected. The saved snapshot survives backend and browser restarts and follows the existing provider-snapshot contract.
- **Gate Docker launches on usage.** Out of scope. The operator asked only to display Docker Cloud usage; thresholds and automatic account selection remain Modal-only.

## Consequences

- Docker Cloud usage now appears for the whole Docker account, including activity outside Software Factory, with durable last-good values and account isolation.
- The billing endpoint is experimental and undocumented; a change there can make the card show a safe error until the adapter is updated. Live verification with a real Docker Connection is still required.
- Disconnecting Docker hides the card; reconnecting to the same account can read its saved snapshot again, while another account starts with no snapshot.
- The Modal Workspace usage card and Docker launch behavior are unchanged.

## Verification

- `sandboxes/tests/test_docker/test_usage.py` covers the Connect request and headers, fixed-shape parsing with missing, invalid figures, overflowing amounts, and invalid billing-cycle dates kept `Unavailable`, every reported credit balance, the saved connection account title, safe error mapping, saved reads without Docker or token calls, one Docker call per refresh, failure retention, account scope isolation, disconnected refresh, route methods, maintenance read-only admission, and route registration.
- `dashboard/apps/web/tests/docker-usage.test.ts` covers the card's saved connection account title in refreshed and not-yet-refreshed states, figures, cycle, malformed-date fallback, missing balance currency, every reported balance, link, unavailable values, stale state, disconnected omission, the card controller's mount read, explicit refresh button path, abort/disposal, retained stale snapshot on a failed refresh, and the client's saved read and explicit refresh.
- `dashboard/apps/web/tests/docker-usage-card.test.ts` exercises the production `DockerUsageCard` mount read, Refresh callback POST, and cleanup abort wiring.
- `dashboard/packages/types/tests/docker-usage.test.ts` covers the schema contract, including invalid billing dates marked unavailable.
- Live verification with a connected Docker account remains pending: refresh once, confirm the Docker billing figures appear in the saved snapshot, reload and confirm no Docker call is made, then reject an invalid token or simulate failure and confirm the previous snapshot is retained as stale.
