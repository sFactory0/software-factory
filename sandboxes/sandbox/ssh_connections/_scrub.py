"""Snapshot-resume scrub for generated SSH Connection state (embedded in startup defaults)."""

from __future__ import annotations

SSH_CONNECTIONS_SCRUB = r"""
import os
import re
import stat
import sys
from pathlib import Path

root = Path(os.environ.get('SF_SSH_CONNECTIONS_ROOT') or (sys.argv[1] if len(sys.argv) > 1 else '/'))
for relative in ('etc/factory/ssh-connections.json', 'etc/ssh/sshd_config.d/00-sf-connections.conf'):
    candidate = root / relative
    if candidate.is_file() or candidate.is_symlink():
        candidate.unlink()
alias_line = re.compile(r'^sf-[0-9a-f]{8}:')
for relative in ('etc/passwd', 'etc/shadow'):
    path = root / relative
    if not path.is_file():
        continue
    lines = path.read_text(encoding='utf-8', errors='surrogateescape').splitlines(keepends=True)
    kept = [line for line in lines if not alias_line.match(line)]
    if len(kept) == len(lines):
        continue
    mode = stat.S_IMODE(path.stat().st_mode)
    temporary = path.with_name(path.name + '.tmp.scrub.' + str(os.getpid()))
    fd = None
    try:
        fd = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        view = memoryview(''.join(kept).encode('utf-8', 'surrogateescape'))
        while view:
            view = view[os.write(fd, view):]
        os.fchmod(fd, mode)
        os.close(fd)
        fd = None
        os.replace(temporary, path)
    except BaseException:
        if fd is not None:
            os.close(fd)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
""".strip()
