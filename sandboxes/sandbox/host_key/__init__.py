"""The Factory Host's SSH key is pinned once, kept in the Factory Config Store, and checked strictly (ADR 0143, ADR 0210).

``ensure_known_hosts`` is what ``build_ssh_cmd`` calls. ``host pin`` (``_pin_cli``) and ``doctor credentials``
(``_doctor``) are imported on demand, because they import the deploy modules that import this package.
"""

from ._errors import (
    PIN_COMMAND,
    HostKeyError,
    HostKeyNotPinned,
    HostKeyStoreUnreachable,
)
from ._known_hosts import config_dir, known_hosts_path, ssh_option_value
from ._resolve import PinStatus, ensure_known_hosts, explain_ssh_failure, pin_status
from ._deployment import FACTORY_HOST_KNOWN_HOSTS, pin_for_snapshot, write_job_known_hosts
from ._store import STORE_PATH

__all__ = [
    "PIN_COMMAND",
    "STORE_PATH",
    "HostKeyError",
    "HostKeyNotPinned",
    "HostKeyStoreUnreachable",
    "PinStatus",
    "config_dir",
    "ensure_known_hosts",
    "explain_ssh_failure",
    "known_hosts_path",
    "pin_status",
    "ssh_option_value",
    "FACTORY_HOST_KNOWN_HOSTS",
    "pin_for_snapshot",
    "write_job_known_hosts",
]
