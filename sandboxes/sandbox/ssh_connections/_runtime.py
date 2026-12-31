"""Embedded in-sandbox runtime that owns SSH Connection records, alias users, and the OpenSSH drop-in."""

from __future__ import annotations

from ._runtime_accounts import ACCOUNT_HELPERS
from ._runtime_sshd import SSHD_HELPERS

_RUNTIME_HEAD = r"""
import fcntl
import json
import os
import secrets
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

warnings.filterwarnings('ignore', category=DeprecationWarning)
"""

_STORE_AND_DISPATCH = r"""
CONNECTIONS_PATH = '/etc/factory/ssh-connections.json'

def connections_path(root):
    return root / 'etc/factory/ssh-connections.json'

def _lock_connections(root):
    # Serialize concurrent create/delete read-modify-write cycles inside the sandbox.
    path = root / 'etc/factory/.ssh-connections.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd

def _unlock_connections(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)

def load_connections(root):
    path = connections_path(root)
    if not path.is_file():
        return []
    try:
        parsed = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [
        {
            'username': item['username'],
            'password': item['password'],
            'created_at': item.get('created_at'),
        }
        for item in parsed
        if isinstance(item, dict)
        and isinstance(item.get('username'), str)
        and USERNAME_RE.fullmatch(item['username'])
        and isinstance(item.get('password'), str)
    ]

def save_connections(root, connections):
    _atomic_write(connections_path(root), json.dumps(connections, indent=2) + '\n', 0o600)

def _emit(payload):
    print(json.dumps(payload, separators=(',', ':')))

def _allocate_username(root, connections):
    taken = {item['username'] for item in connections}
    passwd = root / 'etc/passwd'
    if passwd.is_file():
        for line in passwd.read_text(encoding='utf-8', errors='surrogateescape').splitlines():
            if ':' in line:
                taken.add(line.split(':', 1)[0])
    for _ in range(32):
        candidate = 'sf-' + secrets.token_hex(4)
        if candidate not in taken:
            return candidate
    raise RuntimeError('could not allocate a unique SSH connection username')

def create_connection(root):
    lock_fd = _lock_connections(root)
    try:
        connections = load_connections(root)
        username = _allocate_username(root, connections)
        password = secrets.token_urlsafe(24)
        created_at = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
        previous_drop_in = read_drop_in(root)
        store_existed = connections_path(root).is_file()
        created_account = False
        changed_drop_in = False
        try:
            add_alias_user(root, username, password)
            created_account = True
            set_drop_in(root, True)
            changed_drop_in = True
            if not validate_sshd(root):
                raise RuntimeError('OpenSSH configuration validation failed')
            if not reload_sshd(root):
                raise RuntimeError('sshd reload failed')
            save_connections(root, [*connections, {
                'username': username, 'password': password, 'created_at': created_at,
            }])
        except Exception:
            if store_existed:
                save_connections(root, connections)
            else:
                connections_path(root).unlink(missing_ok=True)
            if changed_drop_in:
                restore_drop_in(root, previous_drop_in)
            if created_account:
                remove_alias_user(root, username)
            raise RuntimeError('SSH connection creation failed and was rolled back')
        return {'username': username, 'password': password, 'created_at': created_at}
    finally:
        _unlock_connections(lock_fd)

def delete_connection(root, username):
    if not USERNAME_RE.fullmatch(username):
        return {'ok': False, 'error': 'invalid_username'}
    lock_fd = _lock_connections(root)
    try:
        connections = load_connections(root)
        if not any(item['username'] == username for item in connections):
            return {'ok': False, 'error': 'not_found'}
        remaining = [item for item in connections if item['username'] != username]
        passwd = root / 'etc/passwd'
        shadow = root / 'etc/shadow'
        store = connections_path(root)
        previous = {
            'passwd': _read_optional_bytes(passwd),
            'shadow': _read_optional_bytes(shadow),
            'store': _read_optional_bytes(store),
            'drop_in': read_drop_in(root),
        }
        mutated = set()
        reload_failed = False
        try:
            set_drop_in(root, bool(remaining))
            mutated.add('drop_in')
            # Validate before any destructive step so failed validation kills no live sessions.
            if not validate_sshd(root):
                raise RuntimeError('OpenSSH configuration validation failed')
            remove_alias_user(root, username)
            mutated.update(('passwd', 'shadow'))
            save_connections(root, remaining)
            mutated.add('store')
            if not reload_sshd(root):
                reload_failed = True
                raise RuntimeError('sshd reload failed')
        except Exception:
            # Restore every mutated artifact; no session was signalled.
            if 'store' in mutated:
                _restore_bytes(store, previous['store'])
            if 'shadow' in mutated:
                _restore_bytes(shadow, previous['shadow'])
            if 'passwd' in mutated:
                _restore_bytes(passwd, previous['passwd'])
            restore_drop_in(root, previous['drop_in'])
            if reload_failed:
                return {'ok': False, 'error': 'reload_failed'}
            raise RuntimeError('SSH connection deletion failed and was rolled back')
        # Only after validation, account/store removal and reload succeed, drop exact sessions.
        killed = kill_exact_sshd_sessions(username)
        return {'ok': True, 'username': username, 'killed_sessions': len(killed)}
    finally:
        _unlock_connections(lock_fd)

def main(argv):
    root = Path(os.environ.get('SF_SSH_CONNECTIONS_ROOT') or '/')
    action = argv[1] if len(argv) > 1 else ''
    if action == 'list':
        _emit({'ok': True, 'connections': load_connections(root)})
    elif action == 'create':
        _emit({'ok': True, **create_connection(root)})
    elif action == 'delete' and len(argv) > 2:
        _emit(delete_connection(root, argv[2]))
    else:
        raise ValueError('unknown SSH connection action')

if __name__ == '__main__':
    try:
        main(sys.argv)
    except Exception:
        print('SSH connection operation failed', file=sys.stderr)
        sys.exit(1)
""".strip()

SSH_CONNECTIONS_RUNTIME = "\n\n".join(
    (part.strip() for part in (_RUNTIME_HEAD, ACCOUNT_HELPERS, SSHD_HELPERS, _STORE_AND_DISPATCH) if part.strip())
)
