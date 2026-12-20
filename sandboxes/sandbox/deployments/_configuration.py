"""Complete, immutable Factory Host configuration snapshots for deployment workers."""

import hashlib
import json
import os

from sandbox.bootstrap_config import deployment_values

CONFIG_KEY = "DEPLOYMENT_FACTORY_CONFIG"
PROVENANCE_KEYS = {"SOFTWARE_FACTORY_COMMIT", "SOFTWARE_FACTORY_COMMIT_SHORT", "SOFTWARE_FACTORY_REF", "SOFTWARE_FACTORY_DIRTY"}


def encode_configuration(values: dict[str, str]) -> dict[str, str]:
    # Existing snapshots retain their content identities for recovery. Filter new Factory Host snapshots at
    # write_snapshot and configuration refresh, never reinterpret an already-recorded legacy payload here.
    clean = {k: v for k, v in values.items() if k not in PROVENANCE_KEYS
             and k not in (CONFIG_KEY, "FACTORY_CONFIG_ID", "FACTORY_CONFIG_SECRET")}
    raw = json.dumps(clean, sort_keys=True, separators=(",", ":"))
    return {**clean, CONFIG_KEY: raw, "FACTORY_CONFIG_ID": hashlib.sha256(raw.encode()).hexdigest()}


def configuration() -> dict[str, str]:
    if os.environ.get("FACTORY_DEPLOYMENT_HOST") == "1":
        config_id = os.environ.get("FACTORY_DEPLOYMENT_CONFIG_ID")
        if config_id:
            return load_snapshot(config_id)
    raw = os.environ.get(CONFIG_KEY, "")
    if not raw:
        raise ValueError("Complete factory configuration is missing; bootstrap Deployment Backend through the CLI.")
    values = json.loads(raw)
    if not isinstance(values, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in values.items()):
        raise ValueError("Factory configuration must be a string-to-string mapping.")
    return values


def load_snapshot(config_id: str) -> dict[str, str]:
    from sandbox.deployment_host._snapshots import SnapshotStore
    return SnapshotStore().get(config_id)


def snapshot_id(values: dict[str, str]) -> str:
    return f"factory-config-{encode_configuration(values)['FACTORY_CONFIG_ID'][:40]}"


def write_snapshot(values: dict[str, str]) -> str:
    """Writes a content identified config snapshot atomically for host workers."""
    from sandbox.deployment_host._snapshots import SnapshotStore

    return SnapshotStore().put(deployment_values(values))
