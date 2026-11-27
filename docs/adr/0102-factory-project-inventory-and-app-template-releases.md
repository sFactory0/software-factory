# ADR 0102: Factory Project Inventory and App Template Releases

**Status**: Accepted. Extends [ADR 0093](0093-central-config-store-and-dashboard-scratchpad.md) and [ADR 0087](0087-app-template-and-scaffolder-integration.md).

The Repository Catalog describes accessible repositories, while Builder Workspaces have sandbox-bound lifetimes. Neither is a durable inventory of connected repositories and completed factory integrations. Store that inventory in the Central Config Store, independently of development workspaces and desired configuration.

## Registration

The Central Config Store will contain `projects/<repo>/features.yml` for repositories explicitly connected to Software Factory. The bare repository name resolves within the configured GitHub organization. A Project Feature Manifest establishes a Factory Project's registration, independently of the Repository Catalog's list of accessible repositories and independently of Builder Workspaces or Resource Plane Projects.

Existing repositories remain untouched unless an operator explicitly executes `modal-sandbox projects connect <repo>` for that specific repository. There is no bulk enrollment or backfill from the Repository Catalog; accessible repositories may never become Factory Projects. Connection establishes membership without modifying application code. It creates `schema_version: 1` with `features: {}` when no baseline has been verified, rather than inferring a version from application package metadata or resemblance to the current template.

Successful creation of a new GitHub repository through the App Scaffolder enrolls it automatically. Local-only scaffolds and pre-existing unconnected repositories still require explicit connection. Registration and a verified feature claim are distinct: a connected repository may have an empty inventory.

Repository renames require an explicit move of `projects/<old-name>/` to `projects/<new-name>/`. Removing registration affects only factory membership and inventory; it leaves the GitHub repository, stored environments, and provisioned resources intact.

## Inventory and verification

The manifest records implemented Factory Features, such as the App Template or authentication integration. It describes completed integration rather than desired configuration: editing the file does not apply changes to the project. Application-specific product features are outside its scope. Registration and inventory belong in the durable Central Config Store so their lifetime is independent of any development sandbox or workspace.

The manifest uses a versioned schema and a mapping of stable feature identifiers:

```yaml
schema_version: 1
features:
  app-template:
    version: "1.0.0"
    verified_commit: "<full project commit SHA>"
```

The version identifies the App Template Release; `verified_commit` identifies the full Factory Project commit supporting the implementation claim. An absent feature entry means there is no verified record, rather than proof that the capability is absent.

The manifest describes verified integrations committed to the Factory Project repository's default branch. Local sandbox changes and feature-branch work do not advance this shared record until integrated into that branch.

A Factory Feature counts as implemented only when its required code and configuration have been integrated and verified. Copied scaffolding alone is insufficient for a capability requiring further integration. Temporary live resource outages do not remove a completed integration from the inventory.

For the initial App Template feature, verification requires successful dependency installation, typechecking, and a production web build against the project revision being recorded. Skipped or failed checks leave the template feature unrecorded. Other capabilities will define their own checks when their integrations are added.

## App Template releases

The App Template will have its own explicit, immutable `major.minor.patch` releases, starting at `1.0.0`, separate from generated application package versions. Each release includes `app-template/VERSION` and an immutable Git tag such as `app-template/v1.0.0` identifying its committed source. Breaking changes to generated projects require a major release, compatible additions a minor release, and fixes a patch release. Changed distributed template content always receives a new version; fixes never replace published content.

The manifest's App Template version records the Applied Template Baseline: the latest release whose required changes have been fully integrated and verified. Partial upgrades do not advance it; application-specific changes may coexist with it. An older sandbox must identify the release it actually contains rather than claiming the newest available release.

Automatic recording requires evidence that the template input content matches its published release; a copied `VERSION` file is insufficient. The App Scaffolder compares local template files with the immutable tag tree. Sandbox image staging carries a SHA-256 tree attestation only when the source matched the release tag. Local or custom scaffolding remains possible, but modified template content or unestablished release identity cannot automatically claim a released baseline. This check concerns template input identity, while the generated application may contain project-specific changes.

## Publication and recovery

Factory tools responsible for implementing capabilities will update the manifest after successful implementation. Reviewed manual entries remain available for registering existing projects and correcting their inventory. If implementation succeeds but the Central Config Store write fails, the tool reports partial success and supports retrying only the inventory update. It preserves the completed implementation and does not repeat provisioning to repair the manifest.

Writers preserve unrelated entries, merge independent feature changes, and reject conflicting edits to the same feature using conditional writes. An older operation must not silently overwrite newer inventory.

A failed inventory write saves a local Inventory Retry Receipt and prints an exact command using `modal-sandbox projects retry <receipt>`. The receipt identifies the pending update and its expected prior state, including the verified project revision and template release when recording App Template. Before writing a feature claim, retry checks the current default-branch revision and the expected feature state. A changed project revision requires verification again; a concurrent change to the same feature is a conflict. Independent feature changes remain mergeable, and retry never repeats provisioning.

## Delivery scope

The initial delivery provides project registration, the manifest format, App Template release identity, and automatic App Template recording through the App Scaffolder, including inventory-write recovery. Other capability integrations, dashboard management, and automated template upgrades are subsequent work. The operator interfaces are `modal-sandbox projects connect <repo>` and `modal-sandbox projects retry <receipt>`.
