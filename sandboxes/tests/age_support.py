"""Helpers for ``age_passphrase`` tests: decrypt with the standard ``age`` command and check it is installed."""

import os
import pty
import select
import shutil
import time


def age_decrypt(path, passphrase, out):
    """Decrypt with the standard ``age`` command, which only reads its passphrase from a terminal, through a pty."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("age", ["age", "-d", "-o", str(out), str(path)])
    sent, deadline, seen = False, time.time() + 60, b""
    while time.time() < deadline:
        ready, _, _ = select.select([fd], [], [], 0.5)
        if ready:
            try:
                chunk = os.read(fd, 1024)
            except OSError:
                break
            if not chunk:
                break
            seen += chunk
            if b"passphrase" in seen.lower() and not sent:
                os.write(fd, passphrase.encode() + b"\n")
                sent = True
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


AGE_AVAILABLE = shutil.which("age") is not None
