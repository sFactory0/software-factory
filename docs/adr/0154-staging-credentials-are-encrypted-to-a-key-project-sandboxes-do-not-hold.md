# Staging Credentials Are Encrypted to a Key Project Sandboxes Do Not Hold

> **Amended by [ADR 0241](0241-core-secrets-stack-and-secrets-store.md)** (2026-12-25): `staging.env` is encrypted under the Secrets Store key, and the separate Staging Key retires. Project sandboxes still hold no key.

> **Dated note, 2026-12-30 (#1119):** the Staging Key launch scope described below as factory-repository is now the Admin Sandbox Launch Option (`admin`); non-admin sandboxes receive none. See the 2026-12-30 amendment to [ADR 0194](0194-sandbox-access-is-repository-scoped.md).

**Status**: Accepted and implemented; rolled out 2026-12-05 (tracking issue #296, design question #302). Extends [ADR 0136](0136-staging-credentials-are-delivered-only-to-the-staging-environment.md) and [ADR 0153](0153-provisioning-has-one-path-and-staging-credentials-have-one-home.md), whose decision 7 supplies the delivery rule reused here. Builds on [ADR 0093](0093-central-config-store-and-dashboard-scratchpad.md). Applies [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md) (principle 12 of `VISION.md`) and realizes principle 6 and principle 11. **Amended by**: [ADR 0182](0182-project-environments-live-in-the-project-store.md) — `staging.env` now lives in the Project Store; the Staging Key rule is unchanged. **Amended by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — App Template source is project-owned, removed adoption/feature/Vercel-hosting behavior is superseded, and repository environment records remain.

**Amended by**: [ADR 0208](0208-project-sandboxes-hold-no-age-key.md), decision 1 (project sandboxes hold no age private key).

`staging.env` is encrypted to a second age key, the **Staging Key**, that only the Factory Host and sandboxes launched for the factory's own repository hold. Every other sandbox keeps the one age key it has today, which decrypts `default.env` and nothing else. The rule that [ADR 0136](0136-staging-credentials-are-delivered-only-to-the-staging-environment.md) states, that Staging Credentials never reach a Development Sandbox, then holds by cryptography and no longer only by what the delivery code leaves out.

## Context

[ADR 0136](0136-staging-credentials-are-delivered-only-to-the-staging-environment.md) keeps Staging Credentials out of sandboxes by excluding `staging.env` from every delivery path, and [ADR 0153](0153-provisioning-has-one-path-and-staging-credentials-have-one-home.md) stops the Resource Plane admin token from reaching sandboxes that do not belong to the factory. Two operator credentials still reach every sandbox: the GitHub token, which can read the private config repository, and the age private key, which decrypts every file in it. An agent in any project sandbox can fetch `env/<repo>/staging.env` and decrypt it by hand. The exclusions in the code do not stop that, because `staging.env` and `default.env` are encrypted to the same key.

Neither credential can be withdrawn. A sandbox needs the GitHub token for `git`, `gh` and pull requests, and the age key to decrypt its repository's `default.env` at startup. The two files can instead be encrypted to different keys. Every writer already passes the recipient to SOPS explicitly (`--age`), so the writer chooses the recipient and no creation rule in this repository ties both files to one key.

## Decisions

1. **`staging.env` is encrypted to the Staging Key; `default.env` and every other file keep the existing key.** The Staging Key is an age identity separate from the existing one. Project sandboxes, scratch sandboxes and standalone sandboxes hold only the existing key.
2. **The Staging Key is delivered only to the Factory Host and to sandboxes launched for the factory repository.** It is one Host Configuration entry, a secret the operator enters in the Factory Dashboard (principle 11), and it carries the same declared launch scope as the Resource Plane admin token ([ADR 0153](0153-provisioning-has-one-path-and-staging-credentials-have-one-home.md) decision 7). No second list of repositories is written: one scope declaration serves both entries (principle 12). Running sandboxes and snapshots keep their environment until relaunched.
3. **Staging reads and writes resolve their key apart from the global one.** A staging read or write uses the Staging Key and its recipient only, never `AGE_RECIPIENT`, `AGE_PRIVATE_KEY` or the Host's default key. A missing Staging Key fails closed with a message that names the setting and no value; it never falls back to the default key, so a mistake cannot write a Staging Credential that every sandbox can read.
4. **Existing `staging.env` files are migrated once, from the Factory Host.** A host-only command decrypts each file with the old key and rewrites it to the Staging Key alone, with a dry-run report that lists repository and file names and counts, never values, and with conditional writes. It runs where both keys exist. Until a file is migrated, a project sandbox can still decrypt it, so the operator runs the migration as part of the rollout. After it, a project sandbox holds only ciphertext it cannot read. Earlier `staging.env` revisions in the Central Config Store Git history remain encrypted to the default key; on 2026-12-04 (#296 Q18 / #302) the operator accepted that historical gap for existing projects rather than rewriting Git history, and tracked post-rollout live credential rotation separately in #371.
5. **Sandboxes launched for the factory repository may pull `staging.env` explicitly.** The operator develops the factory from those sandboxes and already holds every operator credential there. `push-repo-env` still refuses to write `staging.env`, and project sandboxes still exclude it from delivery.
6. **The GitHub token is not scoped, and no `.sops.yaml` is added.** A project sandbox can still fetch `staging.env`, and gets ciphertext it cannot decrypt. A creation rule would only matter if the recipient policy needed to be enforced in the repository.
7. **The Staging Key's rotation is the operator's.** Rotating repeats the migration with the old and new Staging Key, and every factory-repository launch is relaunched afterwards. The operator decides when to retire the old key; the migration rewrites the files, so retiring it later does not affect them.

## Considered Options

- **A scoped GitHub token for project sandboxes.** Not chosen: it needs a second token and a per-repository scope on every launch path, and it leaves the age key able to decrypt anything an agent can fetch some other way.
- **Host-side decryption of `default.env`, so no sandbox holds an age key.** Not chosen now: it changes how every sandbox reads its environment at startup. It remains possible later and would make decisions 1 to 4 apply to `default.env` too.
- **Withdraw the age key or the GitHub token from sandboxes.** Rejected: both break core agent work (`git`, `gh`, and starting with a repository's environment).
- **Add a `.sops.yaml` creation rule.** Rejected: explicit recipients are how every writer works today and a rule adds nothing the Staging Key does not.

## Consequences

- The tracking issue's last open gap closes: project sandboxes can no longer read Staging Credentials, by the Resource Plane admin token, by delivery or by decrypting `staging.env` by hand.
- The operator does two things by hand: generates the Staging Key and enters it in Host Configuration, and runs the migration on the Factory Host.
- `projects provision`, `deploy-app` and `projects verify` keep working where they run today (the Factory Host and factory-repository sandboxes) and fail in other sandboxes for want of the Staging Key, the same way they fail for want of the admin token.
- `pull-repo-env --name staging.env` works in a factory-repository sandbox and on the Factory Host, and fails elsewhere.
- Existing `default.env` files are untouched. The existing key stays in every sandbox, so anything it still decrypts stays readable there.

## Implementation record

Implemented and rolled out on 2026-12-05. All code slices merged, the Staging Key is saved in Host Configuration, and the Factory Host migration's dry run found one existing `staging.env`; `--apply` rewrote and verified it, and a second dry run reported zero files needing migration or undecryptable. `modal-sandbox doctor credential-locations` found no Resource Plane credential locations and no Builder databases outside `staging.env`.

Two throwaway sandboxes checked the boundary from the Factory Host with the live launch path and were terminated immediately after. The project sandbox received no `STAGING_AGE_PRIVATE_KEY` and could not decrypt the file with its default age key; the factory-repository sandbox received the key and decrypted the same file with it. The authoring factory-repository sandbox predates the rollout, so it must be relaunched once from outside itself to receive the key; project sandboxes never receive it. Post-rollout live credential rotation for files committed before the migration remains tracked in #371.

## Amendment (2026-12-09): a failed decryption says which key does not match

The "has not been migrated yet" message of `read_staging_env` and `read_env_file_text` belonged to the rollout, when every existing file was still encrypted to the old key. The migration was applied on 2026-12-05 and every file written since uses the Staging Key, so the message was false for a wrong, stale or malformed key. A failed decryption now reads the recipient lines that SOPS keeps in the clear (`sops_age__list_<N>__map_recipient=age1...`) and compares them with the public half of the key in use. If the key's public half is listed, the file "could not be read with this Staging Key" and may be damaged. If it is not, the message gives the first 12 characters of the file's recipient and of the key and says they differ. With no readable recipient line it gives only the exception type. Public keys are not secret; no private key and no decrypted value is ever printed.

`projects verify` reads an existing `staging.env` once in its preflight, before the checkout and the gate, so a wrong key fails in seconds. A project with no `staging.env` yet passes that check. `host migrate-staging-key` stays as the tool for rotating the Staging Key (decision 7).
