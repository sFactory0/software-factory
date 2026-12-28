"""Holds the per-sandbox developer check lock for one `pnpm check` run (ADR 0187 amendment 2026-12-28).

scripts/checks/lock.mjs starts this helper and reads its stdout: "waiting" while another run holds the lock, then "locked"
once this helper holds it. The helper keeps the lock until its standard input reaches end of file. The runner closes that
pipe when it releases the lock, and the kernel closes it when the runner exits or crashes, so the lock never outlives its
run. It uses flock(2), as the claim and merge locks do (ADR 0237). The lock file holds no data and is never deleted.
Usage: check_lock.py LOCK_FILE
"""

import fcntl
import os
import select
import sys

POLL_SECONDS = 0.5
CHUNK_BYTES = 4096


def hold(lock_file: str) -> int:
    """Waits for the lock, reports it, and holds it until standard input ends."""
    os.makedirs(os.path.dirname(lock_file), exist_ok=True)
    stdin = sys.stdin.fileno()
    fd = os.open(lock_file, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        announced = False
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not announced:
                    print("waiting", flush=True)
                    announced = True
                # Poll instead of blocking in flock, so a runner that exits while it waits leaves no queued helper behind.
                readable, _, _ = select.select([stdin], [], [], POLL_SECONDS)
                if readable and os.read(stdin, CHUNK_BYTES) == b"":
                    return 0
        print("locked", flush=True)
        while os.read(stdin, CHUNK_BYTES):
            pass
        return 0
    finally:
        os.close(fd)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        sys.stderr.write("usage: check_lock.py LOCK_FILE\n")
        return 64
    return hold(argv[0])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
