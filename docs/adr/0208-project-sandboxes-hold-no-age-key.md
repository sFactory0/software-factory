# Project Sandboxes Hold No Age Key

> **Amended by [ADR 0241](0241-core-secrets-stack-and-secrets-store.md)** (2026-12-25): decision 1 changes. No sandbox, factory-repository sandboxes included, receives the age key. Only the Secrets Store API holds it.

> **Dated note, 2026-12-30 (#1119):** the launch scope described below as factory-repository is now the Admin Sandbox Launch Option (`admin`); repository identity is not consulted. See the 2026-12-30 amendment to [ADR 0194](0194-sandbox-access-is-repository-scoped.md).

**Status**: Accepted; implemented (Amends [ADR 0154](0154-staging-credentials-are-encrypted-to-a-key-project-sandboxes-do-not-hold.md), decision 1, and [ADR 0194](0194-sandbox-access-is-repository-scoped.md), decision 1). **Amended by**: [ADR 0219](0219-github-organization-connection-replaces-runtime-pats.md) for decision 4 (no `GH_TOKEN` reaches any sandbox; every backend uses a Launch Capability). **Amended by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — App Template source is project-owned, removed adoption/feature/Vercel-hosting behavior is superseded, and repository environment records remain.

ADR 0057 already moved the decryption of a repository's `default.env` to the host. The launcher decrypts it, and the sandbox writes `.env` from the plaintext it receives. ADR 0154 still gives every sandbox that is not the factory's own the one age key, and says a sandbox needs that key to decrypt `default.env` at startup. That is no longer true. The key still reaches every sandbox, where the in-sandbox `pull-repo-env` command and the SOPS capability use it. The app template and the factory's own tooling use the key only through those two paths.

## Decisions

1. **Project sandboxes hold no age private key.** `AGE_PRIVATE_KEY` and `SOPS_AGE_KEY` reach only factory-repository sandboxes, the launch scope of ADR 0194 decision 3. Project, scratch and standalone sandboxes receive neither.
2. **Every sandbox receives the public recipient.** A launch gives each sandbox `AGE_RECIPIENT`, the public key of the configuration-store age key. `push-repo-env` encrypts with it and needs no private key.
3. **A project sandbox reads decrypted files through the Factory API.** `pull-repo-env` reads its own repository's bundle from `/api/project-records` with its repository-scoped credential (ADR 0194 decision 2). The Factory Host decrypts the bundle and returns the repository's `default.env`, its mapped files and its git identity. It never returns `staging.env` (ADR 0136). This is the content a launch delivers today, so the sandbox learns nothing new.
4. **Launch secrets follow their use.** `MODAL_TOKENS` reaches a launch that requests `--modal`. `CLOUDFLARE_TUNNEL_TOKEN` reaches a launch that enables its tunnel. `GH_TOKEN` stays with Modal launches until ADR 0202 decision 7 changes. `EXA_API_KEY` reaches every sandbox.

## Consequences

- A project's own SOPS use inside a sandbox stops working, because the key is absent. The app template and the factory's tooling do not use it. External repositories were not checked.
- `pull-repo-env` in a project sandbox needs the Factory API and the sandbox's launch-time `FACTORY_API_TOKEN`. A sandbox without one cannot pull.
- Stored environment files stay ciphertext in the Project Store (ADR 0182). Only the bundle route decrypts, on the Factory Host, for the caller's own repository.
- ADR 0154's statement that a sandbox decrypts `default.env` at startup is superseded by ADR 0057 decision 2 and this ADR.

## Verification

Pinned by `sandboxes/tests/test_host_config/test_hc_launch.py` (the launch allowlist for each kind of sandbox), `sandboxes/tests/test_projects/test_project_bundle.py` (the bundle route's repository scope, its refusal of `staging.env`, and the local decryption path), and `sandboxes/tests/test_push_repo_env/test_recipient_only_push.py` (push with `AGE_RECIPIENT` alone).


## Amendment: No broad GitHub token reaches a sandbox

**Status**: Accepted (2026-12-16). Amends decision 4 through [ADR 0219](0219-github-organization-connection-replaces-runtime-pats.md). `GH_TOKEN` no longer stays with Modal launches or any other sandbox. Every Development Sandbox Backend receives only the launch-scoped repository capability described by [ADR 0202](0202-development-sandboxes-read-one-repository-through-a-factory-github-app.md) and [ADR 0219](0219-github-organization-connection-replaces-runtime-pats.md); all other launch-secret scoping rules in this ADR stand.
