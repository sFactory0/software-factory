"""Embedded in-sandbox helpers for UID-0 alias accounts and exact sshd session teardown."""

from __future__ import annotations

ACCOUNT_HELPERS = r"""
import crypt
import os
import re
import secrets
import signal
import stat
import warnings
from pathlib import Path

warnings.filterwarnings('ignore', category=DeprecationWarning)

USERNAME_RE = re.compile(r'^sf-[0-9a-f]{8}$')

def _atomic_write_bytes(path, data, mode):
    # Create the temporary file with the target mode from the start; never expose a 0644
    # plaintext password or /etc/shadow hash before chmod.
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp.' + str(os.getpid()) + '.' + secrets.token_hex(4))
    fd = None
    try:
        fd = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        view = memoryview(data)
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

def _atomic_write(path, text, mode):
    _atomic_write_bytes(path, text.encode('utf-8', 'surrogateescape'), mode)

def _existing_mode(path, default):
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return default

def _restore_bytes(path, data):
    if data is None:
        path.unlink(missing_ok=True)
    else:
        _atomic_write_bytes(path, data, _existing_mode(path, 0o600 if path.name == 'shadow' else 0o644))

def _read_optional_bytes(path):
    return path.read_bytes() if path.is_file() else None

def _rewrite_entries(path, username, add_line=None):
    # Replace only one username's lines atomically; never delete /root or other users.
    if not path.is_file():
        if add_line is None:
            return
        lines = []
    else:
        lines = path.read_text(encoding='utf-8', errors='surrogateescape').splitlines(keepends=True)
    prefix = username + ':'
    kept = [line for line in lines if not line.startswith(prefix)]
    if add_line:
        kept.append(add_line if kept and kept[-1].endswith('\n') else '\n' + add_line)
    _atomic_write(path, ''.join(kept), _existing_mode(path, 0o644))

def add_alias_user(root, username, password):
    # Create a UID-0/GID-0 alias user sharing /root by editing account files directly.
    if not USERNAME_RE.fullmatch(username):
        raise ValueError('invalid username')
    passwd = root / 'etc/passwd'
    shadow = root / 'etc/shadow'
    if any(line.startswith(username + ':') for line in (
        passwd.read_text(encoding='utf-8', errors='surrogateescape').splitlines()
        if passwd.is_file() else []
    )):
        raise ValueError('username already exists')
    digest = crypt.crypt(password, crypt.mksalt(crypt.METHOD_SHA512))
    if not digest:
        raise RuntimeError('password hashing failed')
    previous_passwd = _read_optional_bytes(passwd)
    previous_shadow = _read_optional_bytes(shadow)
    try:
        _rewrite_entries(passwd, username, f'{username}:x:0:0::/root:/bin/bash\n')
        _rewrite_entries(shadow, username, f'{username}:{digest}:0::0:99999:7:::\n')
    except BaseException:
        _restore_bytes(shadow, previous_shadow)
        _restore_bytes(passwd, previous_passwd)
        raise

def remove_alias_user(root, username):
    # Atomically remove only this alias user from passwd and shadow; /root is untouched.
    if not USERNAME_RE.fullmatch(username):
        raise ValueError('invalid username')
    _rewrite_entries(root / 'etc/passwd', username)
    _rewrite_entries(root / 'etc/shadow', username)

def _sshd_session_user(cmd):
    if not cmd or ':' not in cmd[0]:
        return None
    head, rest = cmd[0].split(':', 1)
    if Path(head).name != 'sshd':
        return None
    tokens = rest.split()
    return tokens[0].split('@', 1)[0] if tokens else None

def kill_exact_sshd_sessions(username):
    # Signal only sshd session processes whose cmdline names this exact username.
    if not USERNAME_RE.fullmatch(username):
        return []
    killed = []
    proc_root = Path('/proc')
    if not proc_root.is_dir():
        return killed
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid <= 1 or pid == os.getpid():
            continue
        try:
            raw = entry.joinpath('cmdline').read_bytes().rstrip(b'\0').split(b'\0')
            cmd = [part.decode('utf-8', 'replace') for part in raw if part]
        except OSError:
            continue
        if _sshd_session_user(cmd) != username:
            continue
        try:
            os.kill(pid, signal.SIGTERM)
            killed.append(pid)
        except OSError:
            continue
    return killed
""".strip()
