"""Read, seed once, edit, validate, and atomically commit Shared Agent Skills in the config repository."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import re

from sandbox.config_store import (
    CentralConfigStore,
    ConfigStoreError,
    ConfigStoreHTTPError,
    ConfigStoreStaleError,
)
from sandbox.skills._bundle import (
    SKILLS_PREFIX,
    CommitResult,
    SkillsSnapshot,
    load_public_defaults,
    relative_path,
    repo_path,
)
from sandbox.skills._errors import (
    SkillsError,
    SkillsStaleError,
    SkillsUnavailableError,
    SkillsUnconfiguredError,
    SkillsValidationError,
)
from sandbox.skills._validate import validate_skills_bundle

SEED_COMMIT_MESSAGE = "Seed Shared Agent Skills from public defaults"
_SKILL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_CONNECTION_HINT = (
    "Run the GitHub connection check in Factory Settings → Connections and verify the "
    "config repository is selected for the GitHub Organization Connection installation."
)


def _context(repository: str, detail: str) -> str:
    return (
        f"Shared Agent Skills could not be loaded from config repository '{repository}' "
        f"at '{SKILLS_PREFIX}': {detail} {_CONNECTION_HINT}"
    )


def _unavailable(repository: str, exc: Exception) -> SkillsUnavailableError:
    if isinstance(exc, ConfigStoreHTTPError):
        if exc.status == 404:
            detail = (
                "the config repository or its skills/ path was not found; confirm the repository "
                "exists and is selected for the GitHub Organization Connection"
            )
        elif exc.status in (401, 403):
            detail = f"GitHub refused access (HTTP {exc.status})"
        else:
            detail = f"GitHub request failed (HTTP {exc.status})"
    elif isinstance(exc, ConfigStoreError):
        detail = f"the Central Config Store failed ({exc})"
    else:
        detail = str(exc) or type(exc).__name__
    return SkillsUnavailableError(_context(repository, detail))


def default_config_store() -> CentralConfigStore:
    """The Central Config Store on the connected organization or the local CLI's GitHub credentials."""
    from sandbox.env_store import resolve_gh_org, resolve_gh_token

    try:
        owner = (resolve_gh_org() or "").strip()
        token = (resolve_gh_token() or "").strip()
    except Exception as exc:  # noqa: BLE001 - a broken connection is a clear unconfigured error
        raise SkillsUnconfiguredError(
            _context("config", f"the GitHub Organization Connection could not be read ({exc})")
        ) from None
    if not owner or not token:
        raise SkillsUnconfiguredError(
            _context(
                "config",
                "the GitHub Organization Connection is not configured or not verified",
            )
        )
    return CentralConfigStore(owner, token)


class SkillsService:
    """One operation set over GitHub `config` and the public seed defaults."""

    def __init__(
        self,
        store_factory: Callable[[], CentralConfigStore] | None = None,
        defaults_loader: Callable[[], dict[str, bytes]] | None = None,
    ):
        self._store_factory = store_factory or default_config_store
        self._defaults_loader = defaults_loader or load_public_defaults

    def _store(self) -> CentralConfigStore:
        try:
            return self._store_factory()
        except SkillsError:
            raise
        except Exception as exc:  # noqa: BLE001 - map every failure into the shared error contract
            raise _unavailable("config", exc) from None

    @staticmethod
    def _blob_entries(tree: list[dict]) -> dict[str, str]:
        selected: dict[str, str] = {}
        for entry in tree:
            if entry.get("type") != "blob":
                continue
            path = entry.get("path")
            if not isinstance(path, str) or not path.startswith(SKILLS_PREFIX):
                continue
            relative = relative_path(path)
            sha = entry.get("sha")
            if not isinstance(sha, str) or not sha:
                raise ConfigStoreError(f"Missing blob version for '{path}'")
            selected[relative] = sha
        return selected

    def _snapshot_from_entries(
        self,
        store: CentralConfigStore,
        repository: str,
        branch: str,
        tree_sha: str,
        head_sha: str,
        entries: dict[str, str],
        *,
        seeded: bool = False,
    ) -> SkillsSnapshot:
        files = {relative: store.read_blob(entries[relative]) for relative in sorted(entries)}
        return SkillsSnapshot(repository, branch, head_sha, files, seeded)

    def _fetch_snapshot(self, store: CentralConfigStore) -> SkillsSnapshot | None:
        repository = f"{store.owner}/{store.repo}"
        try:
            branch, head_sha, tree_sha = store.head()
            entries = self._blob_entries(store.tree(tree_sha, recursive=True))
            if not entries:
                return None
            return self._snapshot_from_entries(
                store, repository, branch, tree_sha, head_sha, entries, seeded=False
            )
        except (ConfigStoreError, ValueError) as exc:
            raise _unavailable(repository, exc) from None

    def _seed(self, store: CentralConfigStore) -> SkillsSnapshot:
        repository = f"{store.owner}/{store.repo}"
        try:
            defaults = self._defaults_loader()
            errors = validate_skills_bundle(defaults)
            if errors:
                raise SkillsValidationError(errors)
            changes = [(repo_path(relative), content) for relative, content in sorted(defaults.items())]
            for attempt in range(2):
                try:
                    branch, head_sha, tree_sha = store.head()
                    entries = self._blob_entries(store.tree(tree_sha, recursive=True))
                    if entries:
                        return self._snapshot_from_entries(
                            store, repository, branch, tree_sha, head_sha, entries, seeded=False
                        )
                    committed = store.commit_files(
                        changes, SEED_COMMIT_MESSAGE, expected_head_sha=head_sha, branch=branch
                    )
                    return SkillsSnapshot(
                        repository, branch, committed.commit_sha, dict(defaults), seeded=True
                    )
                except ConfigStoreStaleError:
                    if attempt:
                        raise
                    continue
        except (ConfigStoreError, ValueError) as exc:
            if isinstance(exc, (SkillsError,)):
                raise
            raise _unavailable(repository, exc) from None
        raise _unavailable(
            repository, ConfigStoreError("the branch kept moving while seeding skills/")
        )

    def _load(self, store: CentralConfigStore) -> SkillsSnapshot:
        snapshot = self._fetch_snapshot(store)
        return snapshot if snapshot is not None else self._seed(store)

    def read(self) -> SkillsSnapshot:
        """Ensure `skills/` exists once and return the current repository snapshot."""
        return self._load(self._store())

    def load_for_launch(self) -> SkillsSnapshot:
        """The fresh-launch read: seed once when absent, then validate fail-closed."""
        try:
            snapshot = self.read()
        except SkillsValidationError as exc:
            raise SkillsUnavailableError(
                _context("config", f"the public defaults or skills/ are invalid ({exc})")
            ) from None
        except SkillsUnavailableError as exc:
            message = str(exc)
            if all(marker in message for marker in (
                "config repository", "skills/", "GitHub connection check",
            )):
                raise
            raise SkillsUnavailableError(_context("config", message)) from None
        errors = validate_skills_bundle(snapshot.files)
        if errors:
            raise SkillsUnavailableError(
                _context(snapshot.repository, f"the skills/ bundle is invalid ({'; '.join(errors)})")
            )
        return snapshot

    def commit(
        self,
        *,
        skill: str,
        message: str,
        expected_head_sha: str,
        changes: Sequence[tuple[str, str | None]],
    ) -> CommitResult:
        """Apply one skill's pending changes as one atomic commit against the expected head."""
        if not skill or not _SKILL_NAME.fullmatch(skill):
            raise SkillsValidationError(
                ["A skill name may contain only letters, digits, dots, underscores, and hyphens."]
            )
        if not message or not message.strip():
            raise SkillsValidationError(["A commit message is required."])
        if not expected_head_sha:
            raise SkillsStaleError(
                "The config repository version was not supplied. Reload the skills, then make the change again."
            )
        if not changes:
            raise SkillsValidationError(["No changes to commit."])
        store = self._store()
        snapshot = self._load(store)
        if snapshot.head_sha != expected_head_sha:
            raise SkillsStaleError(
                "The config repository changed since you loaded the skills. Reload the Skills page "
                "to review the newer content, then make the change again."
            )
        parsed: list[tuple[str, bytes | None]] = []
        seen: set[str] = set()
        for path, content in changes:
            try:
                relative = relative_path(path)
            except ValueError as exc:
                raise SkillsValidationError([str(exc)]) from None
            if "/" not in relative or relative.split("/", 1)[0] != skill:
                raise SkillsValidationError(
                    [f"'{path}' is not inside the '{skill}' skill directory."]
                )
            if path in seen:
                raise SkillsValidationError([f"Duplicate change for '{path}'."])
            seen.add(path)
            parsed.append((relative, None if content is None else content.encode("utf-8")))
        resulting = dict(snapshot.files)
        for relative, content in parsed:
            if content is None:
                if relative not in snapshot.files:
                    raise SkillsValidationError([f"'{repo_path(relative)}' does not exist."])
                resulting.pop(relative)
            else:
                resulting[relative] = content
        actual: list[tuple[str, bytes | None]] = []
        for relative, _content in parsed:
            before = snapshot.files.get(relative)
            after = resulting.get(relative)
            if before != after:
                actual.append((repo_path(relative), after))
        if not actual:
            raise SkillsValidationError(["No changes to commit."])
        # Baseline-aware repair: unrelated pre-existing errors may remain while one skill is fixed,
        # but the changed skill must end valid (when it still exists) and no new error may appear.
        pre_existing = set(validate_skills_bundle(snapshot.files))
        resulting_errors = validate_skills_bundle(resulting)
        new_errors = {error for error in resulting_errors if error not in pre_existing}
        changed_skill_errors = (
            {
                error for error in resulting_errors
                if error.startswith(f"skills/{skill}/") or error.startswith(f"skills/{skill}:")
            }
            if any(relative.startswith(f"{skill}/") for relative in resulting)
            else set()
        )
        rejected = [
            error for error in resulting_errors
            if error in new_errors or error in changed_skill_errors
        ]
        if rejected:
            raise SkillsValidationError(rejected)
        try:
            committed = store.commit_files(
                actual,
                message.strip(),
                expected_head_sha=expected_head_sha,
                branch=snapshot.branch,
            )
        except ConfigStoreStaleError:
            raise SkillsStaleError(
                "The config repository changed since you loaded the skills. Reload the Skills page "
                "to review the newer content, then make the change again."
            ) from None
        except ConfigStoreError as exc:
            raise _unavailable(snapshot.repository, exc) from None
        updated = SkillsSnapshot(
            snapshot.repository,
            snapshot.branch,
            committed.commit_sha,
            resulting,
            seeded=False,
        )
        return CommitResult(updated, committed.tree_sha, committed.changed)


def default_service() -> SkillsService:
    return SkillsService()


def load_skills_for_launch() -> SkillsSnapshot:
    """Read and validate the runtime Shared Agent Skills bundle for one fresh launch."""
    return default_service().load_for_launch()
