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


class FakeAuth:
    def __init__(
        self, *, users: dict[str, str] | None = None, signup_closed: bool = False
    ):
        self.users = dict(users or {})
        self.signup_closed = signup_closed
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


class LocalDevLoginTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state = FakeAuth(users={EMAIL: PASSWORD})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self.state))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._saved_env = {
            name: os.environ.pop(name, None)
            for name in (
                "RUN_ORG_APP_LOGIN_EMAIL",
                "RUN_ORG_APP_LOGIN_PASSWORD",
                "RUN_ORG_APP_LOGIN_NAME",
            )
        }

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        for name, value in self._saved_env.items():
            if value is not None:
                os.environ[name] = value
            else:
                os.environ.pop(name, None)

    def run_login(
        self, *extra: str, password: str | None = PASSWORD
    ) -> tuple[int, str, str]:
        env = {"RUN_ORG_APP_LOGIN_PASSWORD": password} if password is not None else {}
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, env, clear=False):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main(
                    [
                        "--url",
                        self.url,
                        "--email",
                        EMAIL,
                        "--name",
                        NAME,
                        "--json",
                        *extra,
                    ]
                )
        return code, stdout.getvalue(), stderr.getvalue()

    def test_existing_user_signs_in_and_never_calls_sign_up(self) -> None:
        code, out, err = self.run_login()

        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual((result["action"], result["authenticated"]), ("sign-in", True))
        self.assertNotIn("/api/auth/sign-up/email", self.state.calls)
        self.assertIn("/api/auth/get-session", self.state.calls)

    def test_missing_user_is_created_then_the_session_is_verified(self) -> None:
        self.state.users.clear()

        code, out, err = self.run_login()

        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual((result["action"], result["authenticated"]), ("sign-up", True))
        self.assertEqual(
            self.state.calls,
            [
                "/api/auth/sign-in/email",
                "/api/auth/sign-up/email",
                "/api/auth/get-session",
            ],
        )

    def test_closed_sign_up_names_the_allowlist_setting_and_the_email(self) -> None:
        self.state.users.clear()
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

        code, out, err = self.run_login()

        self.assertEqual(code, 3)
        self.assertIn("password differs", err)
        self.assertEqual(
            self.state.calls, ["/api/auth/sign-in/email", "/api/auth/sign-up/email"]
        )

    def test_non_local_origin_is_refused_before_any_request(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(
            os.environ, {"RUN_ORG_APP_LOGIN_PASSWORD": PASSWORD}, clear=False
        ):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main(["--url", "http://example.com", "--email", EMAIL])

        self.assertEqual(code, 2)
        self.assertIn("localhost", stderr.getvalue())
        self.assertEqual(self.state.calls, [])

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

    def test_missing_credentials_fail_before_any_request(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(["--url", self.url, "--email", EMAIL])

        self.assertEqual(code, 2)
        self.assertIn("RUN_ORG_APP_LOGIN_PASSWORD", stderr.getvalue())
        self.assertEqual(self.state.calls, [])


if __name__ == "__main__":
    unittest.main()
