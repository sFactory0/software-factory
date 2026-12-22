"""Contract tests for the local Better Auth login used by `run-project`.

A real loopback HTTP server plays Better Auth's sign-in, sign-up and get-session
routes, so the script's fallback and cookie handling run through the same HTTP
interface the app exposes.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import socket
from pathlib import Path
import stat
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest

from scripts.local_dev_login import main

pytestmark = pytest.mark.slow_sandbox


EMAIL = "local-dev@example.test"
PASSWORD = "test-password-123"
NAME = "Local Dev"
TOKEN = "sandbox-credential.test-secret"
ENSURE_PATH = "/api/auth/factory-test-user/ensure"


class FakeAuth:
    def __init__(
        self,
        *,
        users: dict[str, str] | None = None,
        signup_closed: bool = False,
        has_ensure: bool = True,
        ensure_conflict: bool = False,
    ):
        self.users = dict(users or {})
        self.signup_closed = signup_closed
        self.has_ensure = has_ensure
        self.ensure_conflict = ensure_conflict
        self.calls: list[str] = []
        self.sessions: set[str] = set()


def _handler(state: FakeAuth) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: object) -> None:
            return

        def _send(
            self, status: int, payload: object, cookie: str | None = None
        ) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)

        def _json_body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(length) or b"{}")

        def _cookie_token(self) -> str:
            header = self.headers.get("Cookie", "")
            for part in header.split(";"):
                name, _, value = part.strip().partition("=")
                if name == "better-auth.session_token":
                    return value
            return ""

        def do_POST(self) -> None:
            body = self._json_body()
            state.calls.append(self.path)
            email, password = body.get("email", ""), body.get("password", "")
            if self.path == "/api/auth/sign-in/email":
                if state.users.get(email) == password:
                    token = f"token-{email}"
                    state.sessions.add(token)
                    self._send(
                        200,
                        {"user": {"email": email}},
                        f"better-auth.session_token={token}; Path=/; HttpOnly",
                    )
                else:
                    self._send(
                        401,
                        {
                            "code": "INVALID_EMAIL_OR_PASSWORD",
                            "message": "Invalid email or password",
                        },
                    )
                return
            if self.path == "/api/auth/sign-up/email":
                if state.signup_closed:
                    self._send(
                        403, {"code": "SIGNUP_CLOSED", "message": "Sign-up is closed"}
                    )
                elif email in state.users:
                    self._send(
                        422,
                        {
                            "code": "USER_ALREADY_EXISTS",
                            "message": "User already exists",
                        },
                    )
                else:
                    state.users[email] = password
                    token = f"token-{email}"
                    state.sessions.add(token)
                    self._send(
                        200,
                        {"user": {"email": email}},
                        f"better-auth.session_token={token}; Path=/; HttpOnly",
                    )
                return
            if self.path == ENSURE_PATH and state.has_ensure:
                if state.ensure_conflict:
                    self._send(
                        409,
                        {
                            "code": "FACTORY_TEST_USER_EMAIL_TAKEN",
                            "message": "That email already belongs to another account",
                        },
                    )
                else:
                    state.users[email] = password
                    self._send(200, {"id": "factory-test-user", "email": email, "status": "updated"})
                return
            self._send(404, {"message": "not found"})

        def do_GET(self) -> None:
            state.calls.append(self.path)
            if self.path != "/api/auth/get-session":
                self._send(404, {"message": "not found"})
                return
            token = self._cookie_token()
            self._send(
                200, {"user": {"email": EMAIL}} if token in state.sessions else None
            )

    return Handler


class FakeFactory:
    """The Factory Host's Factory Test User route: a bearer check, then the configured status and payload."""

    def __init__(self) -> None:
        self.status = 200
        self.payload: dict = {"enabled": True, "email": EMAIL, "name": NAME, "password": PASSWORD}
        self.calls: list[str] = []
        self.authorizations: list[str] = []


def _factory_handler(state: FakeFactory) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: object) -> None:
            return

        def do_GET(self) -> None:
            state.calls.append(self.path)
            authorization = self.headers.get("Authorization", "")
            state.authorizations.append(authorization)
            if self.path != "/api/factory-test-user":
                status, payload = 404, {"message": "not found"}
            elif authorization != f"Bearer {TOKEN}":
                status, payload = 401, {"message": "unauthorized"}
            elif state.status != 200:
                status, payload = state.status, {"message": "refused"}
            else:
                status, payload = 200, state.payload
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


class LocalDevLoginTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state = FakeAuth(users={EMAIL: PASSWORD})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self.state))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.factory = FakeFactory()
        self.factory_server = ThreadingHTTPServer(("127.0.0.1", 0), _factory_handler(self.factory))
        self.factory_thread = threading.Thread(target=self.factory_server.serve_forever, daemon=True)
        self.factory_thread.start()
        self.factory_url = f"http://127.0.0.1:{self.factory_server.server_address[1]}"
        self._saved_env = {
            name: os.environ.pop(name, None)
            for name in (
                "FACTORY_API_URL",
                "FACTORY_API_TOKEN",
                "RUN_ORG_APP_LOGIN_EMAIL",
                "RUN_ORG_APP_LOGIN_PASSWORD",
                "RUN_ORG_APP_LOGIN_NAME",
            )
        }

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.factory_server.shutdown()
        self.factory_server.server_close()
        self.factory_thread.join(timeout=5)
        for name, value in self._saved_env.items():
            if value is not None:
                os.environ[name] = value
            else:
                os.environ.pop(name, None)

    def run_login(
        self, *extra: str, factory_env: dict[str, str] | None = None
    ) -> tuple[int, str, str]:
        env = (
            factory_env
            if factory_env is not None
            else {"FACTORY_API_URL": self.factory_url, "FACTORY_API_TOKEN": TOKEN}
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, env, clear=False):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main(["--url", self.url, "--json", *extra])
        return code, stdout.getvalue(), stderr.getvalue()

    def run_prepare(self, env_file: Path) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        env = {"FACTORY_API_URL": self.factory_url, "FACTORY_API_TOKEN": TOKEN}
        with patch.dict(os.environ, env, clear=False):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main(["--prepare-env", str(env_file), "--json"])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_existing_user_signs_in_and_never_calls_sign_up(self) -> None:
        code, out, err = self.run_login()

        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual((result["action"], result["authenticated"]), ("sign-in", True))
        self.assertNotIn("/api/auth/sign-up/email", self.state.calls)
        self.assertIn("/api/auth/get-session", self.state.calls)

    def test_ensure_creates_the_missing_user_so_no_sign_up_runs(self) -> None:
        self.state.users.clear()

        code, out, err = self.run_login()

        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual((result["action"], result["provisioned"]), ("sign-in", "ensured"))
        self.assertEqual(
            self.state.calls,
            [ENSURE_PATH, "/api/auth/sign-in/email", "/api/auth/get-session"],
        )

    def test_auth_without_the_ensure_route_falls_back_to_sign_up_then_verifies_the_session(
        self,
    ) -> None:
        self.state.users.clear()
        self.state.has_ensure = False

        code, out, err = self.run_login()

        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual((result["action"], result["provisioned"]), ("sign-up", "unavailable"))
        self.assertEqual(
            self.state.calls,
            [
                ENSURE_PATH,
                "/api/auth/sign-in/email",
                "/api/auth/sign-up/email",
                "/api/auth/get-session",
            ],
        )

    def test_ensure_resets_a_different_password_so_the_sign_in_succeeds(self) -> None:
        self.state.users[EMAIL] = "stored-different-password"

        code, out, err = self.run_login()

        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["provisioned"], "ensured")
        self.assertNotIn("/api/auth/sign-up/email", self.state.calls)

    def test_an_email_owned_by_another_account_stops_before_sign_in(self) -> None:
        self.state.ensure_conflict = True

        code, out, err = self.run_login()

        self.assertEqual(code, 1)
        self.assertIn("belongs to another account", err)
        self.assertEqual(self.state.calls, [ENSURE_PATH])

    def test_closed_sign_up_names_the_allowlist_setting_and_the_email(self) -> None:
        self.state.users.clear()
        self.state.has_ensure = False
        self.state.signup_closed = True

        code, out, err = self.run_login()

        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("SIGNUP_ALLOWLIST", err)
        self.assertIn(EMAIL, err)
        self.assertNotIn(PASSWORD, err)

    def test_a_different_password_for_an_existing_user_is_reported_without_retrying(
        self,
    ) -> None:
        self.state.users[EMAIL] = "stored-different-password"
        self.state.has_ensure = False

        code, out, err = self.run_login()

        self.assertEqual(code, 3)
        self.assertIn("password differs", err)
        self.assertNotIn(PASSWORD, err)
        self.assertEqual(
            self.state.calls,
            [ENSURE_PATH, "/api/auth/sign-in/email", "/api/auth/sign-up/email"],
        )

    def test_non_local_origin_is_refused_before_any_request(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        env = {"FACTORY_API_URL": self.factory_url, "FACTORY_API_TOKEN": TOKEN}
        with patch.dict(os.environ, env, clear=False):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main(["--url", "http://example.com"])

        self.assertEqual(code, 2)
        self.assertIn("localhost", stderr.getvalue())
        self.assertEqual(self.state.calls, [])
        self.assertEqual(self.factory.calls, [])

    def test_cookie_jar_is_written_private_for_a_follow_up_browser_or_curl(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            jar = Path(directory) / "cookies.txt"
            code, out, err = self.run_login("--cookie-jar", str(jar))

            self.assertEqual(code, 0, err)
            self.assertTrue(jar.is_file())
            self.assertEqual(stat.S_IMODE(jar.stat().st_mode), 0o600)
            self.assertIn("better-auth.session_token", jar.read_text(encoding="utf-8"))
            self.assertNotIn(PASSWORD, out + err + jar.read_text(encoding="utf-8"))

    def test_the_identity_is_fetched_with_the_scoped_bearer_credential(self) -> None:
        code, out, err = self.run_login()

        self.assertEqual(code, 0, err)
        self.assertEqual(self.factory.calls, ["/api/factory-test-user"])
        self.assertEqual(self.factory.authorizations, [f"Bearer {TOKEN}"])
        self.assertNotIn(PASSWORD, out + err)

    def test_missing_factory_credential_skips_before_any_app_request(self) -> None:
        code, out, err = self.run_login(factory_env={})

        self.assertEqual(code, 4)
        self.assertTrue(json.loads(err)["skipped"])
        self.assertIn("FACTORY_API_TOKEN", err)
        self.assertEqual((self.state.calls, self.factory.calls), ([], []))

    def test_unreachable_factory_host_skips_and_the_app_is_not_touched(self) -> None:
        closed = socket.socket()
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
        closed.close()

        code, out, err = self.run_login(
            factory_env={"FACTORY_API_URL": f"http://127.0.0.1:{port}", "FACTORY_API_TOKEN": TOKEN}
        )

        self.assertEqual(code, 4)
        self.assertIn("unreachable", err)
        self.assertEqual(self.state.calls, [])

    def test_disabled_factory_test_user_skips_login(self) -> None:
        self.factory.payload = {"enabled": False}

        code, out, err = self.run_login()

        self.assertEqual(code, 4)
        self.assertIn("off in Factory Settings", err)
        self.assertEqual(self.state.calls, [])

    def test_a_credential_without_the_factory_test_user_action_skips_with_the_reason(self) -> None:
        self.factory.status = 403

        code, out, err = self.run_login()

        self.assertEqual(code, 4)
        self.assertIn("factory-test-user action", err)
        self.assertEqual(self.state.calls, [])

    def test_an_incomplete_factory_test_user_skips_login(self) -> None:
        self.factory.status = 409

        code, out, err = self.run_login()

        self.assertEqual(code, 4)
        self.assertIn("no email or password saved", err)
        self.assertEqual(self.state.calls, [])

    def test_retired_login_variables_are_never_read(self) -> None:
        retired = {
            "RUN_ORG_APP_LOGIN_EMAIL": EMAIL,
            "RUN_ORG_APP_LOGIN_PASSWORD": PASSWORD,
            "RUN_ORG_APP_LOGIN_NAME": NAME,
        }

        code, out, err = self.run_login(factory_env=retired)

        self.assertEqual(code, 4)
        self.assertEqual((self.state.calls, self.factory.calls), ([], []))

    def make_env_file(self, text: str) -> tuple[Path, tempfile.TemporaryDirectory]:
        directory = tempfile.TemporaryDirectory()
        env_file = Path(directory.name) / ".env"
        env_file.write_text(text, encoding="utf-8")
        return env_file, directory

    def test_prepare_env_adds_the_factory_email_and_keeps_every_other_line(self) -> None:
        env_file, directory = self.make_env_file(
            "NEXT_PUBLIC_APP_URL=http://localhost:3000\n"
            "SIGNUP_ALLOWLIST=Other@Example.test\n"
            "DATABASE_URL=postgres://u:p@localhost/app\n"
        )
        with directory:
            code, out, err = self.run_prepare(env_file)

            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["action"], "added")
            self.assertEqual(
                env_file.read_text(encoding="utf-8"),
                "NEXT_PUBLIC_APP_URL=http://localhost:3000\n"
                f"SIGNUP_ALLOWLIST=Other@Example.test,{EMAIL}\n"
                "DATABASE_URL=postgres://u:p@localhost/app\n",
            )
            self.assertEqual(stat.S_IMODE(env_file.stat().st_mode), 0o600)
            self.assertNotIn(PASSWORD, out + err)

    def test_prepare_env_creates_the_key_once_and_matches_case_insensitively(self) -> None:
        env_file, directory = self.make_env_file("DATABASE_URL=postgres://u:p@localhost/app")
        with directory:
            first = self.run_prepare(env_file)
            second = self.run_prepare(env_file)

            self.assertEqual(json.loads(first[1])["action"], "added")
            self.assertEqual(json.loads(second[1])["action"], "present")
            self.assertEqual(
                env_file.read_text(encoding="utf-8"),
                f"DATABASE_URL=postgres://u:p@localhost/app\nSIGNUP_ALLOWLIST={EMAIL}\n",
            )

    def test_prepare_env_leaves_the_file_alone_when_the_factory_test_user_is_off(self) -> None:
        self.factory.payload = {"enabled": False}
        env_file, directory = self.make_env_file("DATABASE_URL=x\n")
        with directory:
            code, out, err = self.run_prepare(env_file)

            self.assertEqual(code, 4)
            self.assertEqual(env_file.read_text(encoding="utf-8"), "DATABASE_URL=x\n")


if __name__ == "__main__":
    unittest.main()
