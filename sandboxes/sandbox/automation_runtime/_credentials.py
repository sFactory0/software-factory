"""Stage task-scoped Provider Sign-ins into an isolated T3 state directory, and settle the leases behind them."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sandbox.agent_config._compiler import (
    CLAUDE_PATH, CLAUDE_SETTINGS_PATH, CODEX_PATH, OPENCODE_PATH, T3_DEFAULTS_PATH,
    compile_files,
)
from sandbox.providers import sign_in_blob_names, with_automation
from sandbox.sign_in_consumers import UNCONFIRMED, live_leases, release_all
from sandbox.sign_in_consumers import hold_all as hold_leases
from sandbox.sign_ins import Lease, NoSignInAvailable, SignIns

from ._run_leases import (
    CONSUMER_KIND, UNAVAILABLE_TEXT, WAITABLE_REASONS, RunLeases, Selection, SignInWait,
    acquire, selection_key, signs_for,
)
from ._run_leases import required_waits as required_waits  # re-exported: the wait check gates these credentials too
from ._run_leases import get_field as _get
from ._run_leases import selections as _selections

RUN_DEFAULT_FILES = {
    path: Path("agent-defaults") / path.lstrip("/")
    for path in (CODEX_PATH, CLAUDE_PATH, CLAUDE_SETTINGS_PATH, OPENCODE_PATH)
}
_PROVIDER = {row.id: row.automation.binary for row in with_automation()}
_T3_DRIVER = {row.id: row.automation.driver for row in with_automation()}
# Every automation driver except Codex's, which _base_settings disables under its own key and each
# Codex instance re-enables; then the T3 drivers Factory never uses.
_DISABLED = tuple(row.automation.driver for row in with_automation() if row.id != "codex") + (
    "cursor", "grok", "fx", "kiro", "muse", "pi")
_OPENCODE_INSTANCE_ID = "opencode"
_USAGE_DRIVERS = ("claudeAgent", "codex")


class OrchestrationSpecUnavailable(RuntimeError):
    """The Factory Backend could not provide the effective run defaults."""


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


def _safe_id(value: str) -> bool:
    return bool(value and len(value) <= 128 and value[0].isalnum()
                and all(char.isalnum() or char in "_-" for char in value))


class RuntimeCredentials:
    """Lease the Factory Host Sign-ins a run uses and materialize only the task's available selections.

    ``save`` or ``settle`` must follow the runtime's stop. Leases are never dropped: on exit a saved or shared
    lease is released, and any other unsettled exclusive lease is held. State is retained on exit so an
    interrupted run can be recovered.
    """

    def __init__(self, factory_store, task, run_id, state_directory: Path, ttl_seconds: int, run=None, *,
                 recovering: bool = False, clock=time.time):
        self.factory_store = factory_store
        self.task = task
        self.run_id = str(run_id)
        self.state_directory = Path(state_directory).resolve()
        self.ttl_seconds = int(ttl_seconds)
        self.run = run
        self.recovering = recovering
        self.unavailable: list[dict[str, Any]] = []
        self.exhausted_quotas: set[tuple[str, str]] = set()
        self._clock = clock
        self._leases = RunLeases()
        self._instances: dict[tuple[str, str], str] = {}
        self._quota: dict[tuple[str, str], str] = {}
        self._quiesced = False
        self._signs: SignIns | None = None
        self._t3_defaults: dict[str, Any] = {}

    @property
    def signs(self) -> SignIns:
        if self._signs is None:
            self._signs = signs_for(self.factory_store)
        return self._signs

    @property
    def quiesced(self) -> bool:
        """True once the runtime has been stopped and its leases are settled, held, or left to the exit path."""
        return self._quiesced

    def __enter__(self):
        try:
            self.state_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._secure_dir(self.state_directory)
            settings = self._base_settings()
            live = self._live_leases()
            for entry, required in _selections(self.task, self.run):
                self._open_selection(settings, entry, required, live)
            for state, lease in live:  # this run's leftovers that no selection uses: nothing runs on them
                if state == "active":
                    release_all([lease])
            self._stage_agent_defaults(self._instance_for(_get(self.run, "subagent")))
            settings.update(self._t3_defaults)
            self._write_json(self.state_directory / "t3" / "userdata" / "settings.json", settings)
            self.exhausted_quotas = self._known_exhausted_quotas()
            return self
        except Exception:
            self._leases.abort()
            raise

    def _open_selection(self, settings, entry, required, live) -> None:
        provider = _get(entry, "provider")
        sign_in_id = _get(entry, "sign_in_id")
        if provider not in _PROVIDER or (sign_in_id is not None and not _safe_text(sign_in_id)):
            self._mark_unavailable(entry, "Invalid saved Sign-in selection")
            return
        try:
            item = acquire(self.signs, run_id=self.run_id, provider=provider, selection=sign_in_id,
                           ttl_seconds=self._remaining(), live=live)
        except NoSignInAvailable as exc:
            if required and exc.reason in WAITABLE_REASONS:
                raise SignInWait(provider, exc.reason) from None
            self._mark_unavailable(entry, UNAVAILABLE_TEXT.get(exc.reason, "No eligible Sign-in is available"))
            return
        self._leases.items.append(item)
        try:
            instance_id = self._stage(item)
        except Exception:  # noqa: BLE001 - an unusable saved credential is unavailable, never substituted
            self._drop(item)
            self._mark_unavailable(entry, "Saved Sign-in is unavailable")
            return
        self._instances[(provider, item.key)] = instance_id
        identity = item.lease.identity or item.lease.sign_in_id
        self._quota[(provider, item.key)] = str(identity).strip().lower()
        settings["providerInstances"][instance_id] = self._instance_config(provider, instance_id, item.lease.sign_in_id)

    def _drop(self, item: Selection) -> None:
        """Give back a lease this run just took and cannot use. A reattached lease may still have a live runtime."""
        if not item.reattached:
            release_all([item.lease])
            item.settled = True

    def _live_leases(self) -> list[tuple[str, Lease]]:
        if not self.recovering:
            return []
        rows = live_leases(self.signs, consumer_kind=CONSUMER_KIND, external_ref=self.run_id)
        # A shared lease carries no blobs and is never reattached: release it and lease the Sign-in afresh.
        release_all([lease for _, lease in rows if lease.sharing != "exclusive"])
        return [(state, lease) for state, lease in rows if lease.sharing == "exclusive"]

    def _remaining(self) -> int:
        """Seconds left until the run's deadline, or the ttl given when the run has no deadline yet."""
        deadline = _get(self.run, "deadline_at") if self.run is not None else None
        if not deadline:
            return self.ttl_seconds
        return max(1, int(datetime.fromisoformat(str(deadline)).timestamp() - self._clock()))

    def _instance_for(self, entry) -> str | None:
        if entry is None:
            return None
        return self._instances.get((_get(entry, "provider"), selection_key(_get(entry, "sign_in_id"))))

    def __exit__(self, *_):
        # Releasing reservations never removes staged data: recovery needs its state.
        self._leases.close()
        self._quiesced = True

    def retain_reservations(self):
        """Keep the leases held after an unconfirmed stop, until an operator recovers them."""
        self.hold_all(UNCONFIRMED)

    def hold_all(self, reason: str) -> None:
        """An unconfirmed stop or save: every unsettled lease is held, so no other consumer takes a credential."""
        self._leases.hold(reason)
        self._quiesced = True

    def save(self) -> None:
        """Persist the exclusive Sign-ins' rotations from the stopped runtime, renewing each lease for the run."""
        failure = self._save_pending()
        self._renew()
        if failure is not None:
            raise failure

    def settle(self) -> None:
        """The normal end of a runtime: save each exclusive Sign-in back, then release what is saved or shared."""
        failure = self._save_pending()
        self._renew()
        self._leases.release_settled()
        self._quiesced = True
        if failure is not None:
            raise failure

    def _save_pending(self) -> Exception | None:
        failure: Exception | None = None
        for item in self._leases.unsettled():
            if item.lease.sharing != "exclusive" or item.saved:
                continue
            try:
                home = self.state_directory / "profiles" / item.lease.sign_in_id
                files = {name: self._read_regular(home / name) for name in sign_in_blob_names(item.lease.provider)}
                self._validate_auth(item.lease.provider, files)
                item.lease.save(files)
                item.saved = True
            except Exception as exc:  # noqa: BLE001 - keep the lease rather than reuse a stale credential
                hold_leases([item.lease], UNCONFIRMED)
                item.settled = True
                failure = failure or exc
        return failure

    def _renew(self) -> None:
        for item in self._leases.unsettled():
            if item.lease.sharing == "exclusive":
                try:
                    item.lease.renew(self._remaining())
                except RuntimeError:  # a held lease cannot be renewed; it already waits for an operator
                    pass

    def selection(self, entry) -> dict[str, Any]:
        provider = _get(entry, "provider")
        instance = self._instance_for(entry) if provider in _PROVIDER else None
        if instance is None:
            raise ValueError("Provider selection is unavailable")
        return {"instanceId": instance, "model": _get(entry, "model"), "options": _get(entry, "options", {})}

    def quota_key(self, entry) -> tuple[str, str]:
        """Return the shared quota identity for an attempted or skipped Provider Sign-in."""
        provider = str(_get(entry, "provider") or "")
        key = selection_key(_get(entry, "sign_in_id"))
        return provider, self._quota.get((provider, key), key)

    def _known_exhausted_quotas(self) -> set[tuple[str, str]]:
        getter = getattr(self.factory_store, "get_quota_state", None)
        if not callable(getter):
            return set()
        try:
            state = getter()
            profiles = getattr(state, "profiles", None) or []
        except Exception:
            return set()
        now_ts = datetime.now(timezone.utc).timestamp()
        exhausted: set[tuple[str, str]] = set()
        for row in profiles:
            quota = getattr(row, "quota", None)
            if quota is None:
                continue
            windows = (getattr(quota, "five_hour", None), getattr(quota, "weekly", None))
            is_exhausted = any(
                w is not None and getattr(w, "remaining_pct", 100) <= 0
                and getattr(w, "reset_at", None) is not None
                and w.reset_at.timestamp() > now_ts
                for w in windows
            )
            if not is_exhausted:
                continue
            provider = str(getattr(row, "provider", "") or "")
            for candidate in (getattr(row, "profile", None), getattr(row, "display_name", None)):
                if isinstance(candidate, str) and candidate.strip():
                    exhausted.add((provider, candidate.strip().lower()))
        return exhausted

    def _stage(self, item: Selection) -> str:
        if item.provider == "antigravity":
            return self._stage_antigravity(item)
        if item.provider == "opencode":
            return self._stage_opencode(item)
        self._stage_exclusive(item)
        return "host-" + item.lease.sign_in_id

    def _stage_exclusive(self, item: Selection) -> None:
        lease = item.lease
        home = self.state_directory / "profiles" / lease.sign_in_id
        self._secure_dir(home)
        names = sign_in_blob_names(lease.provider)
        if item.reattached and all((home / name).exists() for name in names):
            # The staged files may be newer than the saved copy: a previous worker can have rotated them.
            self._validate_auth(lease.provider, {name: self._read_regular(home / name) for name in names})
            return
        self._validate_auth(lease.provider, lease.files)
        for filename, data in lease.files.items():
            if filename not in names:
                raise ValueError("Unexpected credential file")
            self._write_bytes(home / filename, data)

    def _stage_opencode(self, item: Selection) -> str:
        """Reuse the one Factory Host OpenCode Sign-in as an env-file; the key never enters an API response."""
        try:
            key = item.lease.files.get("key", b"").decode("utf-8").strip()
        except UnicodeDecodeError:
            raise ValueError("OpenCode Sign-in is unavailable") from None
        if not key or "\n" in key or "\r" in key:
            raise ValueError("OpenCode Sign-in is unavailable")
        self._write_bytes(self.state_directory / "opencode.env", f"OPENCODE_GO_API_KEY={key}\n".encode(), mode=0o600)
        return _OPENCODE_INSTANCE_ID

    def _stage_antigravity(self, item: Selection) -> str:
        blob = self._decode_json(item.lease.files.get("credentials.json") or b"")
        access_token = blob.get("access_token")
        refresh_token = blob.get("refresh_token")
        if not isinstance(refresh_token, str) or not refresh_token:
            raise ValueError("Antigravity credential data is incomplete")
        instance_id = "agy-" + item.lease.sign_in_id
        digest = hashlib.sha256(instance_id.encode("utf-8")).hexdigest()
        base = self.state_directory / "t3" / "userdata" / "providers" / "antigravity" / digest / "antigravity-acp"
        self._secure_dir(base)
        expires = blob.get("expires_at")
        expiry = (datetime.fromtimestamp(float(expires), timezone.utc).isoformat().replace("+00:00", "Z")
                  if expires else "2020-01-01T00:00:00Z")
        oauth = {"token": {"access_token": access_token or "placeholder", "token_type": "Bearer",
                           "refresh_token": refresh_token, "expiry": expiry}, "auth_method": "consumer"}
        token = {"client_id": blob.get("client_id"), "client_secret": blob.get("client_secret"),
                 "refresh_token": refresh_token, "token_uri": "https://oauth2.googleapis.com/token",
                 "scopes": ["https://www.googleapis.com/auth/cloud-platform",
                            "https://www.googleapis.com/auth/userinfo.email", "https://www.googleapis.com/auth/aicode"]}
        self._write_json(base / "settings.json", {"auth": {"type": "oauth-personal"}})
        self._write_json(base / "acp_token.json", token)
        self._write_json(base / "antigravity-oauth-token", oauth)
        cache = base / "cache"
        self._secure_dir(cache)
        self._write_json(cache / "acp-auth-state.json", {"methodId": "oauth-personal"})
        self._write_json(cache / "onboarding.json", {"consumerOnboardingComplete": False,
                                                       "enterpriseOnboardingComplete": False,
                                                       "onboardingComplete": False})
        return instance_id

    @staticmethod
    def _base_settings():
        disabled = {key: {"driver": key, "enabled": False} for key in _DISABLED}
        disabled["codex"] = {"driver": "codex", "enabled": False}
        return {"providerInstances": disabled, "defaultThreadEnvMode": "worktree",
                "autoResumeLimitedThreads": False, "snoozeLimitedThreads": False,
                "continueThreadsAfterServerUpdate": False}

    def _stage_agent_defaults(self, run_instance_id=None):
        try:
            spec, _ = self.factory_store.get_agent_config()
            run_selection = _get(self.run, "subagent") if self.run is not None else None
            compiled = compile_files(
                spec, run_selection=run_selection, run_instance_id=run_instance_id
            )
            t3_defaults = json.loads(compiled[T3_DEFAULTS_PATH])
        except Exception:
            raise OrchestrationSpecUnavailable("Orchestration Spec unavailable") from None
        # writingModelEntry is only the Development Sandbox startup wrapper for writing_model.py.
        t3_defaults.pop("writingModelEntry", None)
        for target, relative in RUN_DEFAULT_FILES.items():
            self._write_bytes(self.state_directory / relative, compiled[target].encode(), mode=0o644)
        self._t3_defaults = t3_defaults

    def _instance_config(self, provider, instance_id, sign_in_id):
        config = {}
        if provider == "codex":
            config.update(binaryPath="/usr/local/bin/codex", setupMode="existing", homePath=f"/state/profiles/{sign_in_id}")
        elif provider == "claude":
            config.update(binaryPath="/usr/local/bin/claude", homePath=f"/state/profiles/{sign_in_id}")
        elif provider == "opencode":
            return {"driver": _T3_DRIVER[provider], "enabled": True,
                    "binaryPath": "/usr/local/bin/opencode"}
        else:
            config["binaryPath"] = "/usr/local/bin/antigravity"
        entry = {"driver": _T3_DRIVER[provider], "enabled": True, "config": config}
        if _T3_DRIVER[provider] in _USAGE_DRIVERS:
            # T3 Code scans transcripts only with usage access; the Factory collects that usage (ADR 0156).
            entry["usageAccess"] = "allowed"
        return entry

    @staticmethod
    def _validate_auth(provider, files):
        parsed = {name: RuntimeCredentials._decode_json(value) for name, value in files.items()}
        if provider == "codex":
            tokens = parsed["auth.json"].get("tokens")
            if not isinstance(tokens, dict) or not tokens.get("access_token") or not tokens.get("refresh_token"):
                raise ValueError("Codex runtime credential data is incomplete")
        else:
            creds = parsed[".credentials.json"]
            oauth = creds.get("claudeAiOauth") or creds.get("oauth") or creds
            if (not isinstance(oauth, dict) or not (oauth.get("accessToken") or oauth.get("access_token"))
                    or not (oauth.get("refreshToken") or oauth.get("refresh_token"))):
                raise ValueError("Claude runtime credential data is incomplete")

    @staticmethod
    def _decode_json(data):
        try:
            value = json.loads(data.decode("utf-8"))
        except Exception:
            raise ValueError("Runtime credential data is malformed") from None
        if not isinstance(value, dict):
            raise ValueError("Runtime credential data is malformed")
        return value

    def _read_regular(self, path):
        base = self.state_directory.resolve()
        self._assert_safe_path(path)
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(base):
            raise ValueError("Runtime credential file is missing or unsafe")
        return path.read_bytes()

    def _write_json(self, path, value):
        self._write_bytes(path, _json_bytes(value))

    def _write_bytes(self, path, value, *, mode=0o600):
        self._secure_dir(path.parent)
        self._assert_safe_path(path)
        if path.is_symlink():
            raise ValueError("Credential staging path is unsafe")
        descriptor, temporary = tempfile.mkstemp(prefix=".stage-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(value)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, mode)
            try:
                os.chown(temporary, 10001, 10001)
            except PermissionError:
                if os.stat(temporary).st_uid != 10001:
                    raise RuntimeError("Cannot assign runtime file ownership") from None
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _secure_dir(self, path):
        resolved = self._assert_safe_path(path)
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        base = self.state_directory
        if not path.resolve().is_relative_to(base):
            raise ValueError("Credential staging directory is unsafe")
        for current in resolved:
            os.chmod(current, 0o700)
            try:
                os.chown(current, 10001, 10001)
            except PermissionError:
                if current.stat().st_uid != 10001:
                    raise RuntimeError("Cannot assign runtime credential directory ownership") from None

    def _assert_safe_path(self, path):
        base = self.state_directory
        try:
            relative = path.absolute().relative_to(base)
        except ValueError:
            raise ValueError("Credential staging path is unsafe") from None
        current = base
        ancestors = []
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise ValueError("Credential staging path is unsafe")
            ancestors.append(current)
        return ancestors

    def _mark_unavailable(self, entry, reason):
        sign_in_id = _get(entry, "sign_in_id")
        self.unavailable.append({"provider": str(_get(entry, "provider", "unknown")),
                                 "sign_in_id": None if sign_in_id is None else str(sign_in_id)[:100],
                                 "reason": reason})


def _safe_text(value: Any) -> bool:
    return isinstance(value, str) and _safe_id(value)
