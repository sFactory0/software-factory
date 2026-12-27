"""Factory Reservations: one owner at a time for the Live Factory, the Staging Factory, or the Factory Host (ADR 0188).

The scope table, ledger and command guard are imported here. Operator-machine transport (SSH to the Factory Host) is in
`sandbox.factory_reservations._remote` and is imported where a deploy command needs it.
"""

from ._guard import BLOCKED_EXIT_STATUS, OWNER_ENV, RESERVATION_ID_ENV, RESERVATION_TOKEN_ENV, held, is_blocked
from ._ledger import (
    DEFAULT_TTL_SECONDS,
    LEDGER_FILE,
    ReservationConflict,
    ReservationError,
    ReservationLedger,
    ReservationRefused,
    ReservationUnavailable,
    default_ledger_path,
)
from ._scopes import SCOPES, covers, scope_for_factory_db

__all__ = [
    "BLOCKED_EXIT_STATUS",
    "DEFAULT_TTL_SECONDS",
    "LEDGER_FILE",
    "OWNER_ENV",
    "RESERVATION_ID_ENV",
    "RESERVATION_TOKEN_ENV",
    "ReservationConflict",
    "ReservationError",
    "ReservationLedger",
    "ReservationRefused",
    "ReservationUnavailable",
    "SCOPES",
    "covers",
    "default_ledger_path",
    "held",
    "is_blocked",
    "scope_for_factory_db",
]
