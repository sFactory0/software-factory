#!/usr/bin/env python3
"""Provision the Factory Test User on a local Better Auth app, then sign in as it (ADR 0234).

`run-project` calls this after the dev server answers. The identity is read from the Factory Host at run time through
`GET /api/factory-test-user`, authenticated with the sandbox's `FACTORY_API_TOKEN` at `FACTORY_API_URL`; it is never
taken from the environment. The app's local-only ensure endpoint then makes its user match, and the script signs in and
verifies the session. `--prepare-env` adds the identity's email to `SIGNUP_ALLOWLIST` in a checkout's `.env` before the
dev server starts. The password is never printed, and the target is localhost only.

Exit codes: 0 signed in or prepared; 1 failed; 2 refused (not localhost, sign-up closed, ensure refused); 3 the local
user has a different password; 4 skipped (Factory Host or credential unavailable, or the Factory Test User is off or
incomplete). A skip never blocks the app: the caller starts it normally and reports the reason.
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
FACTORY_TEST_USER_PATH = "/api/factory-test-user"
ENSURE_PATH = "/factory-test-user/ensure"
NOT_LOCAL_CODE = "FACTORY_TEST_USER_NOT_LOCAL"
EMAIL_TAKEN_CODE = "FACTORY_TEST_USER_EMAIL_TAKEN"
ALLOWLIST_KEY = "SIGNUP_ALLOWLIST"
DEFAULT_NAME = "Local User"
SKIPPED_EXIT_CODE = 4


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
    headers: dict[str, str] | None = None,
) -> tuple[int, str]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if data else {}),
            **(headers or {}),
        },
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", errors="replace")
    except OSError as error:  # URLError, refused connections and timeouts alike
        raise LoginError(f"Cannot reach {url}: {getattr(error, 'reason', error)}", 1) from error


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


def _skip(reason: str) -> LoginError:
    return LoginError(f"{reason} Login is skipped; the app still runs.", SKIPPED_EXIT_CODE)


def fetch_factory_test_user(factory_url: str, token: str, timeout: float = 15.0) -> dict[str, str]:
    """Read the Factory Test User from the Factory Host now (ADR 0234). Every failure is a skip, never a block."""
    if not (factory_url.strip() and token.strip()):
        raise _skip("The Factory Host is not reachable from this sandbox: FACTORY_API_URL or FACTORY_API_TOKEN is unset.")
    try:
        _origin(factory_url.strip())
    except LoginError as error:
        raise _skip(f"FACTORY_API_URL is not usable ({error}).") from error
    url = factory_url.strip().rstrip("/") + FACTORY_TEST_USER_PATH
    try:
        status, body = _request(
            urllib.request.build_opener(), "GET", url, None, timeout, {"Authorization": f"Bearer {token.strip()}"}
        )
    except LoginError as error:
        raise _skip(f"The Factory Host is unreachable ({error}).") from error
    if status != 200:
        reasons = {
            401: "The sandbox credential was not accepted.",
            403: "The sandbox credential lacks the factory-test-user action; relaunch the sandbox without --admin (a non-admin sandbox).",
            404: "This Factory Host has no Factory Test User route; upgrade the factory.",
            409: "The Factory Test User is enabled but has no email or password saved in Factory Settings.",
        }
        reason = reasons.get(status) or f"The Factory Host answered HTTP {status}."
        raise _skip(f"The Factory Test User was not read. {reason}")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = None
    if not isinstance(payload, dict):
        raise _skip("The Factory Host returned an unreadable Factory Test User.")
    if payload.get("enabled") is not True:
        raise _skip("The Factory Test User is off in Factory Settings.")
    email = str(payload.get("email") or "").strip()
    password = str(payload.get("password") or "")
    if not (email and password):
        raise _skip("The Factory Test User has no email or password saved.")
    return {"email": email, "name": str(payload.get("name") or "").strip() or DEFAULT_NAME, "password": password}


def _ensure_factory_test_user(
    opener: urllib.request.OpenerDirector, base: str, identity: dict[str, str], timeout: float
) -> str:
    """Make the app's Factory Test User match the Factory Host's identity. Returns `ensured`, or `unavailable` when the
    auth feature predates the ensure capability; the sign-in and sign-up path then runs as before."""
    status, body = _request(opener, "POST", f"{base}{ENSURE_PATH}", identity, timeout)
    if status == 200:
        return "ensured"
    if status == 404:
        return "unavailable"
    code = _body_code(body)
    if status == 403 and NOT_LOCAL_CODE in code:
        raise LoginError(
            "The app refused to ensure the Factory Test User: it is not a local development server "
            "(NODE_ENV must be development or test, served from localhost).",
            2,
        )
    if status == 409 and EMAIL_TAKEN_CODE in code:
        raise LoginError(
            f"The email {identity['email']} already belongs to another account, so the Factory Test User was not "
            "changed. Choose a different Factory Test User email in Factory Settings.",
            1,
        )
    if status == 400:
        raise LoginError(
            f"The app rejected the Factory Test User ({code or 'invalid values'}). "
            "Check its email, name and password in Factory Settings.",
            1,
        )
    raise LoginError(f"Ensuring the Factory Test User failed with HTTP {status}: {body[:400]}", 1)


def _is_allowlist_line(line: str) -> bool:
    key, separator, _ = line.partition("=")
    return bool(separator) and key.strip() == ALLOWLIST_KEY


def prepare_allowlist(env_path: Path, email: str) -> str:
    """Add `email` to SIGNUP_ALLOWLIST in a checkout's `.env`, keeping every other line. Returns `added` or `present`."""
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError as error:
        raise LoginError(f"Cannot read {env_path}: {error.strerror or error}", 1) from error
    wanted = email.strip().lower()
    index = next((i for i in reversed(range(len(lines))) if _is_allowlist_line(lines[i])), None)
    if index is None:
        separator = "" if not lines or lines[-1].endswith("\n") else "\n"
        lines.append(f"{separator}{ALLOWLIST_KEY}={wanted}\n")
    else:
        key, _, raw = lines[index].partition("=")
        value = raw.strip()
        quote = value[0] if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0] else ""
        inner = value[1:-1] if quote else value
        entries = [entry.strip() for entry in inner.split(",") if entry.strip()]
        if wanted in {entry.lower() for entry in entries}:
            return "present"
        entries.append(wanted)
        ending = "\n" if raw.endswith("\n") else ""
        lines[index] = f"{key}={quote}{','.join(entries)}{quote}{ending}"
    env_path.write_text("".join(lines), encoding="utf-8")
    try:
        env_path.chmod(0o600)
    except OSError:
        pass
    return "added"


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
    """Ensure the Factory Test User on the app, sign in (signing up when missing), and return a JSON-safe result.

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
    provisioned = _ensure_factory_test_user(
        opener, base, {"email": email, "name": name, "password": password}, timeout
    )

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
                f"The local user {email} exists but sign-in failed, so its password differs from "
                "the Factory Test User. Upgrade the auth feature to a release with the ensure capability, "
                "or delete and recreate that local user. The password is never printed.",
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
        "provisioned": provisioned,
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
        "--prepare-env",
        type=Path,
        default=None,
        help="Before the dev server starts: add the Factory Test User email to SIGNUP_ALLOWLIST in this .env file",
    )
    parser.add_argument("--base-path", default=DEFAULT_BASE_PATH)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--cookie-jar", type=Path, default=None)
    parser.add_argument(
        "--allow-remote", action="store_true", help="Allow a non-localhost origin"
    )
    parser.add_argument("--json", action="store_true", help="Print one JSON object")
    return parser.parse_args(argv)


def _report_error(error: LoginError, as_json: bool) -> int:
    skipped = error.exit_code == SKIPPED_EXIT_CODE
    if as_json:
        payload = {"ok": False, "skipped": skipped, "error": str(error), "exit_code": error.exit_code}
        print(json.dumps(payload), file=sys.stderr)
    else:
        print(f"{'⚠️' if skipped else '❌'} {error}", file=sys.stderr)
    return error.exit_code


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    factory_url = os.environ.get("FACTORY_API_URL", "")
    token = os.environ.get("FACTORY_API_TOKEN", "")
    try:
        if args.prepare_env is not None:
            identity = fetch_factory_test_user(factory_url, token, args.timeout)
            status = prepare_allowlist(args.prepare_env, identity["email"])
            verb = "already lists" if status == "present" else "now lists"
            result = {"ok": True, "action": status, "email": identity["email"]}
            message = f"✅ SIGNUP_ALLOWLIST {verb} {identity['email']} in {args.prepare_env}"
        else:
            origin = _origin(args.url)
            if not args.allow_remote:
                _check_local(origin)
            identity = fetch_factory_test_user(factory_url, token, args.timeout)
            result = local_dev_login(
                url=args.url,
                email=identity["email"],
                password=identity["password"],
                name=identity["name"],
                base_path=args.base_path,
                timeout=args.timeout,
                cookie_jar=args.cookie_jar,
                allow_remote=args.allow_remote,
            )
            target = f" ({args.cookie_jar})" if args.cookie_jar else ""
            message = (
                f"✅ Local user ready via {result['action']} (ensure: {result['provisioned']}): "
                f"{identity['email']} (session active){target}"
            )
    except LoginError as error:
        return _report_error(error, args.json)
    print(json.dumps(result) if args.json else message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
