# ADR 0202: Development Sandboxes Read One Repository Through a Factory-owned GitHub App

**Status**: Accepted; implemented 2026-12-13 (builds on [ADR 0186](0186-trusted-devices-reach-the-factory-host-and-github.md), [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md), [ADR 0194](0194-sandbox-access-is-repository-scoped.md), and [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md); amends ADR 0189 decision 5 and its consequence that private-repository OpenShell launches stay unsupported; addresses issue #540 and advances the credential model of #424).

An OpenShell launch could start a sandbox only when its repository was readable anonymously. The startup script supported `GH_TOKEN`, but ADR 0189 deliberately keeps the Trusted Device's GitHub credential out of the sandbox. The factory's project repositories are private, so the checkout failed before T3 Code started. Handing the sandbox the Factory's own `GH_TOKEN` would give it the organization authority the Factory uses for every runtime operation, which conflicts with the repository-scoped access of ADR 0194 and with least privilege.

## Decisions

1. **Each Factory owns a GitHub App.** The App is installed on the organization with access to selected repositories and `Contents: read-only`. Its App ID, installation ID, and private key are Host Configuration values in **Factory Settings → Connections**. The private key is verified with GitHub before it is stored and never leaves the Factory Host. It is never a launch variable, a Workstation Context field, or an image input.
2. **A token names exactly one repository and only reads contents.** The Factory signs a short-lived RS256 JWT as the App and calls `POST /app/installations/{installation_id}/access_tokens` with `repositories: [name]` and `permissions: {contents: read, metadata: read}`. GitHub returns an installation token that expires after one hour. The token cannot reach another repository, push, change issues, or act as the App.
3. **The sandbox receives a capability, not the token.** At launch the Factory issues a random `id.secret` capability bound to one repository, one sandbox id, and an expiry. Only its digest is stored. The sandbox receives a clean endpoint in `FACTORY_GITHUB_TOKEN_URL` and the capability in `FACTORY_GITHUB_CAPABILITY`, never a GitHub token. `git-credential-factory` posts the capability for a fresh installation token whenever Git asks, and never writes the token to disk. The capability is redacted from the launch transcript, and the GitHub token never appears in the Workstation Context, launch logs, or the Device's saved files.
4. **The token endpoint is device-authenticated, not operator-authenticated.** `POST /api/device-access/github-token` accepts the capability in its JSON body as its only credential and returns `Cache-Control: no-store`. Keeping the capability out of the URL keeps it out of the Factory Host's request logs. A bad, expired, or revoked capability is a 401; GitHub being unreachable is a 503. The response is the short-lived token and its expiry, nothing else. The policy allows only the Factory Host origin and the helper binary; the endpoint is POST because the capability travels in the body, so that one destination is read-write and every other Factory route still requires the operator's login.
5. **A launch fails closed when access is configured but cannot be issued.** With no App configured, a launch proceeds without the capability: a public repository still works and a private one fails at checkout with GitHub's error. Once an App is configured, an unreachable Factory, an invalid capability, or a refused installation token stops the launch before a sandbox is created.
6. **Access dies with the launch.** The capability remains valid for at most seven days so a long session can keep fetching. Failure, cancellation, and termination revoke it and every installation token recorded for it. Each token also expires within one hour on GitHub's side. If GitHub cannot be reached during cleanup, the credential is marked `cleanup_pending` and the Dashboard/API shows that access may remain valid until revocation succeeds or the token expires; cleanup is never reported as complete when it was not.
7. **Modal keeps its existing access for now.** Modal launches still receive the broader `GH_TOKEN`; migrating them to the capability is a separate change. The shared Git credential helper falls through silently when no capability is present, so the `gh` helper continues to serve Modal.
8. **The capability is recorded and reviewable.** The Dashboard lists launch capabilities and pending cleanup without exposing secrets, and the operator can revoke a launch's access explicitly. The capability, token, and private-key values are never returned by a read route.

## Alternatives

- **A narrowly scoped personal access token per launch.** Rejected. GitHub has no API to mint a short-lived, one-repository PAT; a saved PAT is long-lived and is another operator credential to rotate.
- **Use the Factory's existing GitHub token.** Rejected, as in ADR 0189 and issue #540. It gives the sandbox the organization authority the Factory uses for deployment and issue work.
- **Check out on the Trusted Device and share the checkout.** Rejected. It inherits the device's access, contradicts ADR 0189 decision 5, and the device may not have the repository.
- **Keep OpenShell public-only.** Rejected. Private project repositories are the normal case, and a clear refusal was only a stopgap.
- **Put the GitHub token in the launch environment and let it expire.** Rejected. It appears in the device's process arguments and container environment, and it cannot be renewed for a long fetch session without restarting the sandbox.
- **A static credential helper that reads a saved token file.** Rejected. A file survives the launch and can be read by any later process in the image.

## Consequences

- The operator creates and installs the GitHub App once per Factory. Without it, OpenShell private-repository launches fail with a clear checkout error; with it, only the selected repository is readable.
- The Factory Host must be reachable from the sandbox over HTTPS. The policy adds that one origin only when the launch carries a capability.
- A long-running sandbox can fetch after the first hour because the helper requests a new token each time. A fetch after the seven-day capability expiry fails safely and needs a new launch.
- GitHub outages make token issuance and revocation fail. A failed revocation is visible as pending cleanup rather than hidden; the affected token still expires within one hour.
- Installation tokens are stored in `factory.db` until revoked or expired so cleanup survives a backend restart. The database is already the host's secret store; the token is never exported or shown.
- The helper is a small stdlib-only Python script in the shared image, so it adds no package to the runtime.
- The App's private key is a new host secret to back up and rotate. Rotating it invalidates outstanding App JWTs but not already-issued installation tokens; those are revoked or expire.
- Modal still uses the broader token until a separate change migrates it. The Launch Option surface is unchanged.

## Verification

- `sandboxes/tests/test_github_app.py` covers the JWT claims, one-repository read-only token request, revocation, App verification, capability hashing/expiry/revocation, failed-cleanup visibility, the token route, and the host-config verification mapping.
- `sandboxes/tests/test_openshell/test_launch.py` covers the capability in the launch environment, the Factory origin in the policy, and cleanup on a failed launch.
- `sandboxes/tests/test_openshell/test_image.py` covers the policy injection and the credential helper's package in the image.
- The shared Git helper is exercised by `sandboxes/tests/test_git_credential_factory.py` for the no-capability fall-through, a successful exchange, and a safe failure without printing the capability or token.
- Live verification is operator-run: create and install the App, save the three values, launch an OpenShell sandbox on a private repository, confirm the checkout and T3 start, then terminate it and confirm the installation token is rejected.
