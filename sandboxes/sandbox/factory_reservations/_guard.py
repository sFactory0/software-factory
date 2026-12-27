"""Holds one Factory Reservation for the length of a command or job (ADR 0188).

A command either runs under a reservation its caller already holds (`FACTORY_RESERVATION_ID` and
`FACTORY_RESERVATION_TOKEN`, from `modal-sandbox reservation acquire`), or acquires one for itself and heartbeats
it until it finishes. A command that cannot prove its scope is free is refused before it changes anything.
"""

from __future__ import annotations

from contextlib import contextmanager
import os
import socket
import sys
import threading
from typing import Iterator, Mapping

from ._ledger import ReservationConflict, ReservationError, ReservationRefused

RESERVATION_ID_ENV = "FACTORY_RESERVATION_ID"
RESERVATION_TOKEN_ENV = "FACTORY_RESERVATION_TOKEN"
OWNER_ENV = "FACTORY_RESERVATION_OWNER"
AUTO_TTL_SECONDS = 300
HEARTBEAT_SECONDS = 60
BLOCKED_EXIT_STATUS = 3


@contextmanager
def held(
    transport,
    *,
    scope: str,
    purpose: str,
    owner: str | None = None,
    environ: Mapping[str, str] | None = None,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
) -> Iterator[dict]:
    """Yields the reservation record for `scope`. `transport` is a ReservationLedger or RemoteLedger."""
    env = os.environ if environ is None else environ
    reservation_id = env.get(RESERVATION_ID_ENV, "").strip()
    if reservation_id:
        token = env.get(RESERVATION_TOKEN_ENV, "")
        if not token:
            raise ReservationRefused(f"{RESERVATION_ID_ENV} is set but {RESERVATION_TOKEN_ENV} is not.")
        yield transport.verify(reservation_id=reservation_id, token=token, scope=scope)
        return

    record = transport.acquire(
        scope=scope,
        owner=owner or env.get(OWNER_ENV, "").strip() or _default_owner(),
        purpose=purpose,
        ttl_seconds=AUTO_TTL_SECONDS,
    )
    beat = _Heartbeat(transport, record["id"], record["token"], heartbeat_seconds)
    beat.start()
    try:
        yield record
    finally:
        beat.stop()
        try:
            transport.release(reservation_id=record["id"], token=record["token"])
        except ReservationError as exc:
            print(
                f"Warning: could not release Factory Reservation {record['id']} ({exc}); it expires after "
                f"{AUTO_TTL_SECONDS // 60} minutes without a heartbeat.",
                file=sys.stderr,
            )


def is_blocked(exc: BaseException) -> bool:
    """True when the reservation was refused because another holder or an invalid session owns the scope."""
    return isinstance(exc, (ReservationConflict, ReservationRefused))


class _Heartbeat:
    def __init__(self, transport, reservation_id: str, token: str, interval: float):
        self._transport = transport
        self._reservation_id = reservation_id
        self._token = token
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="factory-reservation-heartbeat", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=30)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self._transport.renew(reservation_id=self._reservation_id, token=self._token, ttl_seconds=AUTO_TTL_SECONDS)
            except ReservationError as exc:
                print(f"Warning: heartbeat for Factory Reservation {self._reservation_id} failed ({exc}).", file=sys.stderr)


def _default_owner() -> str:
    return f"pid {os.getpid()} on {socket.gethostname()}"
