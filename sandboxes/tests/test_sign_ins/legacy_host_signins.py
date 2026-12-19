"""Frozen copy of the pre-unification host Sign-in store, used only to write legacy rows for migration tests."""

from __future__ import annotations

import json
import time
import uuid

from sandbox.factory_db import FactoryDatabase
from sandbox.providers import host_signin_files

_SCHEMA = """
CREATE TABLE IF NOT EXISTS host_signins (
    id TEXT PRIMARY KEY, provider TEXT NOT NULL, name TEXT NOT NULL,
    ready INTEGER NOT NULL DEFAULT 0, account TEXT, credentials TEXT NOT NULL DEFAULT '{}',
    reservation TEXT, reservation_until REAL, reservation_owner TEXT,
    attempt TEXT, attempt_secret TEXT, created REAL NOT NULL
);
"""


def _migrate(conn) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(host_signins)")}
    if "reservation_owner" not in columns:
        conn.execute("ALTER TABLE host_signins ADD COLUMN reservation_owner TEXT")


class HostSignInStore:
    """Owns a host SQLite file. Credential payloads are never returned by list/get."""

    def __init__(self, path: str | FactoryDatabase):
        self.database = FactoryDatabase.coerce(path)
        self.path = str(self.database.path)
        self.database.register_schema("host_signins", _SCHEMA, migrate=_migrate)

    def create(self, provider: str, name: str) -> dict:
        if provider not in host_signin_files():
            raise ValueError("Unsupported host sign-in provider")
        name = name.strip()
        if not name or len(name) > 80:
            raise ValueError("Name must be 1 to 80 characters")
        key = uuid.uuid4().hex
        with self.database.transaction() as db:
            db.execute("INSERT INTO host_signins(id,provider,name,created) VALUES(?,?,?,?)", (key, provider, name, time.time()))
        return self.get(key)

    def list(self) -> list[dict]:
        with self.database.read() as db:
            rows = db.execute("SELECT * FROM host_signins ORDER BY created,id").fetchall()
        return [self._public(row) for row in rows]

    def get(self, key: str) -> dict | None:
        with self.database.read() as db:
            row = db.execute("SELECT * FROM host_signins WHERE id=?", (key,)).fetchone()
        return self._public(row) if row else None

    @staticmethod
    def _public(row) -> dict:
        attempt = json.loads(row["attempt"]) if row["attempt"] else None
        expires = attempt.get("expires_at") if attempt else None
        if (attempt and attempt.get("status") in {"starting", "pending", "saving"}
                and ((expires if expires is not None else (row["reservation_until"] or 0)) <= time.time()
                     or row["reservation"] != "login:" + attempt["id"])):
            attempt.update(status="expired", detail="Login expired. Start a new login.")
            for field in ("user_code", "verification_url", "authorization_url"):
                attempt.pop(field, None)
        return {"id": row["id"], "provider": row["provider"], "name": row["name"],
                "ready": bool(row["ready"]), "account": row["account"],
                "busy": bool(row["reservation"] and (row["reservation_until"] or 0) > time.time()), "attempt": attempt,
                "detail": "Ready" if row["ready"] else (attempt.get("detail") if attempt else "Not signed in")}

    def begin_attempt(self, key: str) -> dict:
        attempt_id = uuid.uuid4().hex
        with self.database.transaction() as db:
            row = db.execute("SELECT * FROM host_signins WHERE id=?", (key,)).fetchone()
            if row is None:
                raise KeyError(key)
            if row["reservation"] and (row["reservation_until"] or 0) > time.time():
                raise RuntimeError("Sign-in is currently in use")
            expires_at = time.time() + 900
            attempt = {"id": attempt_id, "status": "starting", "detail": "Starting sign-in", "expires_at": expires_at}
            db.execute("UPDATE host_signins SET reservation=?,reservation_until=?,reservation_owner=NULL,attempt=?,attempt_secret=NULL WHERE id=?",
                       ("login:" + attempt_id, expires_at, json.dumps(attempt), key))
        return attempt

    def update_attempt(self, key: str, attempt_id: str, **changes) -> dict:
        with self.database.transaction() as db:
            row = db.execute("SELECT attempt,reservation,reservation_until FROM host_signins WHERE id=?", (key,)).fetchone()
            if not row or not row[0]:
                raise RuntimeError("Sign-in attempt is no longer active")
            attempt = json.loads(row[0])
            if attempt.get("id") != attempt_id or row["reservation"] != "login:" + attempt_id:
                raise RuntimeError("Sign-in attempt is no longer active")
            if row["reservation_until"] <= time.time() and changes.get("status") not in {"failed", "cancelled"}:
                raise RuntimeError("Sign-in attempt expired")
            attempt.update(changes)
            if attempt.get("status") in {"ready", "failed", "cancelled"}:
                db.execute("UPDATE host_signins SET attempt=?,attempt_secret=NULL,reservation=NULL,reservation_until=NULL,reservation_owner=NULL WHERE id=?", (json.dumps(attempt), key))
            else:
                db.execute("UPDATE host_signins SET attempt=? WHERE id=?", (json.dumps(attempt), key))
        return attempt

    def set_attempt_secret(self, key: str, attempt_id: str, secret: dict) -> None:
        with self.database.transaction() as db:
            row = db.execute("SELECT attempt,reservation,reservation_until FROM host_signins WHERE id=?", (key,)).fetchone()
            attempt = json.loads(row["attempt"]) if row and row["attempt"] else None
            if (not attempt or attempt.get("id") != attempt_id or row["reservation"] != "login:" + attempt_id
                    or row["reservation_until"] <= time.time()):
                raise RuntimeError("Sign-in attempt is no longer active")
            db.execute("UPDATE host_signins SET attempt_secret=? WHERE id=?", (json.dumps(secret), key))

    def attempt_secret(self, key: str, attempt_id: str) -> dict:
        with self.database.read() as db:
            row = db.execute("SELECT attempt,attempt_secret,reservation,reservation_until FROM host_signins WHERE id=?", (key,)).fetchone()
        attempt = json.loads(row["attempt"]) if row and row["attempt"] else None
        if (not attempt or attempt.get("id") != attempt_id or not row["attempt_secret"]
                or row["reservation"] != "login:" + attempt_id or row["reservation_until"] <= time.time()):
            raise RuntimeError("Sign-in attempt is no longer active")
        return json.loads(row["attempt_secret"])

    def claim_code_exchange(self, key: str, attempt_id: str) -> None:
        with self.database.transaction() as db:
            row = db.execute("SELECT attempt,reservation,reservation_until FROM host_signins WHERE id=?", (key,)).fetchone()
            attempt = json.loads(row["attempt"]) if row and row["attempt"] else None
            if (not attempt or attempt.get("id") != attempt_id or attempt.get("status") != "pending"
                    or row["reservation"] != "login:" + attempt_id or row["reservation_until"] <= time.time()):
                raise RuntimeError("Sign-in code exchange is no longer available")
            attempt.update(status="saving", detail="Verifying sign-in")
            db.execute("UPDATE host_signins SET attempt=? WHERE id=?", (json.dumps(attempt), key))

    def credentials(self, key: str, ttl_seconds: int, owner: str | None = None) -> tuple[str, dict, bool, bool]:
        with self.database.transaction() as db:
            row = db.execute("SELECT * FROM host_signins WHERE id=?", (key,)).fetchone()
            if row is None:
                raise KeyError(key)
            now = time.time()
            same_owner = (owner is not None and row["reservation_owner"] == owner
                          and row["reservation"] and not str(row["reservation"]).startswith("login:"))
            if row["reservation"] and (row["reservation_until"] or 0) > now and not same_owner:
                raise RuntimeError("Sign-in is currently reserved")
            token = row["reservation"] if same_owner else uuid.uuid4().hex
            db.execute("UPDATE host_signins SET reservation=?,reservation_until=?,reservation_owner=? WHERE id=?",
                       (token, now + ttl_seconds, owner, key))
            return token, json.loads(row["credentials"]), bool(row["ready"]), bool(same_owner)

    def save_reserved(self, key: str, token: str, files: dict[str, bytes], ttl: int) -> None:
        encoded = {name: value.decode("utf-8") for name, value in files.items()}
        with self.database.transaction() as db:
            row = db.execute("SELECT reservation,reservation_until FROM host_signins WHERE id=?", (key,)).fetchone()
            if not row or row["reservation"] != token or row["reservation_until"] <= time.time():
                raise RuntimeError("Sign-in reservation expired or was fenced")
            db.execute("UPDATE host_signins SET credentials=?,ready=1,reservation_until=? WHERE id=?",
                       (json.dumps(encoded), time.time() + ttl, key))

    def hold_reserved(self, key: str, token: str) -> None:
        """An unconfirmed runtime stop needs explicit recovery, rather than lease expiry."""
        with self.database.transaction() as db:
            db.execute("UPDATE host_signins SET reservation_until=? WHERE id=? AND reservation=?",
                       (float("inf"), key, token))

    def release(self, key: str, token: str) -> None:
        with self.database.transaction() as db:
            db.execute("UPDATE host_signins SET reservation=NULL,reservation_until=NULL,reservation_owner=NULL WHERE id=? AND reservation=?", (key, token))

    def publish_login(self, key: str, attempt_id: str, files: dict[str, bytes], account: str | None):
        encoded = {name: value.decode("utf-8") for name, value in files.items()}
        with self.database.transaction() as db:
            row = db.execute("SELECT attempt,reservation,reservation_until FROM host_signins WHERE id=?", (key,)).fetchone()
            attempt = json.loads(row["attempt"]) if row and row["attempt"] else None
            if (not attempt or attempt.get("id") != attempt_id or row["reservation"] != "login:" + attempt_id
                    or row["reservation_until"] <= time.time()):
                raise RuntimeError("Sign-in attempt is no longer active")
            attempt.update(status="ready", detail="Ready")
            attempt.pop("user_code", None)
            attempt.pop("verification_url", None)
            db.execute("UPDATE host_signins SET credentials=?,ready=1,account=?,attempt=?,attempt_secret=NULL,reservation=NULL,reservation_until=NULL,reservation_owner=NULL WHERE id=?",
                       (json.dumps(encoded), account, json.dumps(attempt), key))

    def remove(self, key: str) -> bool:
        with self.database.transaction() as db:
            row = db.execute("SELECT reservation,reservation_until FROM host_signins WHERE id=?", (key,)).fetchone()
            if row is None:
                return False
            if row["reservation"] and (row["reservation_until"] or 0) > time.time():
                raise RuntimeError("Sign-in is currently in use")
            db.execute("DELETE FROM host_signins WHERE id=?", (key,)); return True
