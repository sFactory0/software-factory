# Factory Database Browser

**Status**: Accepted (operator decision, 2026-12-21); implemented in the repository on 2026-12-21. Applies principle 12 of `VISION.md`. Builds on [ADR 0111](0111-factory-host-backend-and-sqlite-state.md) and [ADR 0175](0175-factory-db-has-one-owner.md) (the Factory Backend is the one owner of `factory.db`), [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) (a response carries no credential value), and [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) and [ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) (explicit reads, with bounded responses through the same-origin BFF).

## Context

The Resources Dashboard shows each project's databases and a SQL Scratchpad ([resource-plane ADR 0006](https://github.com/YoungMahesh/software-factory/blob/main/resource-plane/docs/adr/0006-in-dashboard-scratchpad-and-browser.md)). The Factory Host keeps its own state in `factory.db` ([ADR 0111](0111-factory-host-backend-and-sqlite-state.md)): Factory Apps and Launch Requests, Sign-ins, Host Configuration, the GitHub and Vercel connections, and Factory Project Records. The Factory Dashboard had no view of that state, so checking a stored record meant a command on the Factory Host. The database also holds credentials. [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) keeps them there in plaintext and allows responses to carry only a masked hint, so a SQL console would expose them.

## Decision

1. **A read-only Database page.** The Factory Dashboard's `/database` route lists the tables of `factory.db` with their row counts, pages through one table's rows newest first, and opens one value at a time. It executes no SQL and writes nothing. SQL execution, and the Deployment Backend's own database, remain deferred to a later decision.
2. **The Factory Backend performs the reads.** `sandboxes/sandbox/factory_database/` reads through `FactoryDatabase.read()` ([ADR 0175](0175-factory-db-has-one-owner.md)) with `PRAGMA query_only` set on its connection. Table and column names come from SQLite's catalogue and are checked against it before they reach a statement. A table created `WITHOUT ROWID` has no rowid to address and is not listed.
3. **The Factory Backend masks credentials before any response.** A value is masked when its name is a credential (secret, password, token, API key, private key, credential, digest, encrypted, and similar; a hint is shown, as ADR 0130 allows), when its text has the shape of a token or key, or when it is a leaf of a credential record. Those records are `host_credentials`, the legacy OpenCode and Antigravity singletons, and the Context7, device sign-in, T3 Connect, Tailscale and trusted-device state. A masked record keeps its structure, so an operator sees which credentials exist but never their values. A blob is never rendered, only its size. The policy lives in one module, `_policy.py`.
4. **Every response is bounded.** A page holds at most 50 rows and 256 KiB. A row carries previews of 200 characters. A value opens within a 64 KiB window, and a larger value continues at a byte `offset`. A page that reaches the byte budget stops early and returns `next_offset`. A page or value response is `Cache-Control: no-store`.
5. **Dashboard login only.** The routes sit under the Factory Backend's authenticated router. A Development Sandbox credential is refused on these paths ([ADR 0194](0194-sandbox-access-is-repository-scoped.md)), and a host grant cannot reach them, because they are not direct-transfer routes.
6. **Transport: Factory Host, then Vercel, then browser.** Bounded responses stay on the same-origin BFF, as [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) allows, and they are not on the bulk list. Each table page and each opened value costs one BFF request, and at most 256 KiB of Fast Data Transfer.
7. **Explicit loading.** The table list loads when the page opens. Tables, pages and values load when the operator chooses them, and Refresh reloads the current scope once. Nothing polls, nothing loads in the background, and nothing refetches on a cache miss. A failed reload keeps the last successful snapshot on screen ([ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md)).

## Alternatives

- **A SQL Scratchpad, as in the Resources Dashboard.** Deferred. A query can read every credential column and, unless restricted, write Host Configuration. Masking query results would need a SQL parser, while the browser addresses data by catalogue name.
- **The browser reads the Factory Host directly.** Rejected for now. The reads are small, and a direct route needs a grant per request ([ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md)). The BFF keeps the page inside the dashboard login. Larger values can move to a direct route later without changing the masking.
- **Hide the credential tables.** Rejected. An operator needs to see that a Sign-in or a connection exists, with its state and its hint, and masking shows exactly that.

## Consequences

- No credential value leaves the Factory Backend through this route. `test_factory_database_real_schema.py` plants a distinct secret in each credential column and credential record that the real stores write, and fails if a page or value carries one.
- A credential stored under a name without a credential word needs an entry in `_policy.py`, either in `_MASKED_COLUMNS` or in `SECRET_RECORDS`. `test_factory_database_policy.py` checks that every Host Configuration secret is stored in the masked credential record.
- The Vercel cost is bounded per response. A long browsing session adds requests in proportion to the pages the operator opens.
- The page shows `factory.db` as of its last explicit load, not live state.

## Verification

Backend: `sandboxes/tests/test_factory_database_policy.py`, `test_factory_database_browse.py`, `test_factory_database_routes.py` and `test_factory_database_real_schema.py`. Dashboard: `dashboard/apps/web/tests/factory-database-api.test.ts`, `factory-database-store.test.ts` and `factory-database-ui.test.tsx`, with the sidebar and BFF assertions in `shell-navigation.test.ts`, `mobile-ui.test.ts` and `auth-and-proxy.test.ts`.
