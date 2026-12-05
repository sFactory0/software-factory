#!/usr/bin/env python3
"""Create or sign in a local development user for a Better Auth app and verify the session.

`run-org-app` calls this after the dev server answers. The password is read from
`RUN_ORG_APP_LOGIN_PASSWORD` (or `--password`) and is never printed. The default
target is localhost only: the operator's development password must never be sent
to a Staging Environment by accident.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE_PATH = "/api/auth"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SIGNUP_CLOSED_CODE = "SIGNUP_CLOSED"
USER_EXISTS_CODE = "USER_ALREADY_EXISTS"


class LoginError(Exception):
    """A local-login failure with the exit code the skill uses to choose its advice."""

    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


def _origin(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise LoginError(f"Not an HTTP(S) app URL: {url}", 2)
    return f"{parsed.scheme}://{parsed.netloc}"


def _check_local(origin: str) -> None:
    host = urllib.parse.urlsplit(origin).hostname
    if host not in LOCAL_HOSTS:
        raise LoginError(
            f"Refusing to send the development password to {host!r}; "
            "local_dev_login is for localhost only. Pass --allow-remote only when you really mean it.",
            2,
        )


def _request(
    opener: urllib.request.OpenerDirector,
    method: str,
    url: str,
    payload: dict | None,
    timeout: float,
) -> tuple[int, str]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if data else {}),
        },
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as error:
        raise LoginError(f"Cannot reach {url}: {error.reason}", 1) from error


def _body_code(body: str) -> str:
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return ""
    return str(data.get("code") or data.get("message") or "")


def _session_is_active(
    opener: urllib.request.OpenerDirector, url: str, timeout: float
) -> bool:
    status, body = _request(opener, "GET", url, None, timeout)
    if status != 200:
        return False
    try:
        return json.loads(body) is not None
    except json.JSONDecodeError:
        return False


def _allowlist_hint(email: str) -> str:
    return (
        f"Sign-up is closed. Add {email} to SIGNUP_ALLOWLIST in the checkout's .env, "
        "restart the dev server, and run the login again."
    )


def local_dev_login(
    *,
    url: str,
    email: str,
    password: str,
    name: str,
    base_path: str = DEFAULT_BASE_PATH,
    timeout: float = 15.0,
    cookie_jar: Path | None = None,
    allow_remote: bool = False,
) -> dict:
    """Sign in, create the user when missing, and return a JSON-safe result.

    `action` is `sign-in` or `sign-up`. The returned dict never contains the password.
    """
    origin = _origin(url)
    if not allow_remote:
        _check_local(origin)
    base = origin + "/" + base_path.strip("/")
    jar = http.cookiejar.MozillaCookieJar(str(cookie_jar) if cookie_jar else None)
    if cookie_jar and cookie_jar.exists():
        try:
            jar.load(ignore_discard=True, ignore_expires=True)
        except (OSError, http.cookiejar.LoadError):
            pass
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    status, body = _request(
        opener,
        "POST",
        f"{base}/sign-in/email",
        {"email": email, "password": password},
        timeout,
    )
    action = "sign-in"
    if status != 200:
        status, body = _request(
            opener,
            "POST",
            f"{base}/sign-up/email",
            {"email": email, "password": password, "name": name},
            timeout,
        )
        action = "sign-up"
        code = _body_code(body)
        if status == 403 and (
            SIGNUP_CLOSED_CODE in code or "Sign-up is closed" in body
        ):
            raise LoginError(_allowlist_hint(email), 2)
        if status == 422 and (
            USER_EXISTS_CODE in code or "already exists" in body.lower()
        ):
            raise LoginError(
                f"The login user {email} exists but sign-in failed, so its password differs from "
                "RUN_ORG_APP_LOGIN_PASSWORD. Change the setting or reset that user.",
                3,
            )
        if status not in (200, 201):
            raise LoginError(f"Sign-up failed with HTTP {status}: {body[:400]}", 1)

    if not _session_is_active(opener, f"{base}/get-session", timeout):
        raise LoginError(
            f"Signed in with {email}, but the session check returned no active session.",
            1,
        )

    if cookie_jar:
        cookie_jar.parent.mkdir(parents=True, exist_ok=True)
        jar.save(ignore_discard=True, ignore_expires=True)
        try:
            cookie_jar.chmod(0o600)
        except OSError:
            pass

    return {
        "ok": True,
        "action": action,
        "email": email,
        "origin": origin,
        "authenticated": True,
        "cookie_names": sorted({cookie.name for cookie in jar}),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url",
        default="http://localhost:3000",
        help="App origin (default: http://localhost:3000)",
    )
    parser.add_argument(
        "--email", default=os.environ.get("RUN_ORG_APP_LOGIN_EMAIL", "")
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Prefer RUN_ORG_APP_LOGIN_PASSWORD; argv is visible in ps",
    )
    parser.add_argument(
        "--name", default=os.environ.get("RUN_ORG_APP_LOGIN_NAME", "Local User")
    )
    parser.add_argument("--base-path", default=DEFAULT_BASE_PATH)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--cookie-jar", type=Path, default=None)
    parser.add_argument(
        "--allow-remote", action="store_true", help="Allow a non-localhost origin"
    )
    parser.add_argument("--json", action="store_true", help="Print one JSON object")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    email = args.email.strip()
    password = args.password or os.environ.get("RUN_ORG_APP_LOGIN_PASSWORD", "")
    if not email or not password:
        message = "Set RUN_ORG_APP_LOGIN_EMAIL and RUN_ORG_APP_LOGIN_PASSWORD (or pass --email/--password)."
        print(
            json.dumps({"ok": False, "error": message})
            if args.json
            else f"❌ {message}",
            file=sys.stderr,
        )
        return 2
    try:
        result = local_dev_login(
            url=args.url,
            email=email,
            password=password,
            name=args.name,
            base_path=args.base_path,
            timeout=args.timeout,
            cookie_jar=args.cookie_jar,
            allow_remote=args.allow_remote,
        )
    except LoginError as error:
        print(
            json.dumps({"ok": False, "error": str(error), "exit_code": error.exit_code})
            if args.json
            else f"❌ {error}",
            file=sys.stderr,
        )
        return error.exit_code

    if args.json:
        print(json.dumps(result))
    else:
        target = f" ({args.cookie_jar})" if args.cookie_jar else ""
        print(
            f"✅ Local user ready via {result['action']}: {email} (session active){target}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
