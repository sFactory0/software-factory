"""Reading a deployed project's `/api/health` and requiring the checks its resource-backed features need.

ADR 0139: the route always answers HTTP 200 with a `checks` map keyed by service. Verification requires the check
for each resource-backed feature to be `ok` and ignores every other check, so a `degraded` status caused by an
unrelated service does not block recording. Only the check names and statuses are ever returned or printed.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass

# Resource-backed feature id -> the key its check has in the health body (ADR 0139).
HEALTH_CHECKS = {"database": "database", "object-storage": "storage"}
HEALTH_PATH = "/api/health"
MAX_BODY_BYTES = 1_000_000
# `checks.database` also reports `unavailable` for a database whose factory migrations were not applied (`db` 1.1.0),
# which is what a deploy that skipped the compose `migrate` service leaves behind.
DATABASE_MIGRATIONS_HINT = (
    "The database check also fails when the database migrations have not been applied: "
    "run the app's compose `migrate` service."
)


class HealthError(RuntimeError):
    """The health route could not be read as ADR 0139 describes. The message is safe to print."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_health(url: str, *, timeout: float = 10.0) -> dict:
    """GET the route once, without credentials and without following redirects (a redirect is not the health route)."""
    if not url.startswith("https://"):
        raise HealthError("The health route is only read over https.")
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "software-factory-verify"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            status, raw = response.status, response.read(MAX_BODY_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise HealthError(f"HTTP {exc.code} from {HEALTH_PATH}") from None
    except (OSError, ValueError) as exc:
        raise HealthError(f"{HEALTH_PATH} could not be reached ({type(exc).__name__})") from None
    if status != 200 or len(raw) > MAX_BODY_BYTES:
        raise HealthError(f"{HEALTH_PATH} answered HTTP {status} or an oversized body")
    try:
        body = json.loads(raw)
    except ValueError:
        raise HealthError(f"{HEALTH_PATH} did not answer JSON") from None
    if not isinstance(body, dict):
        raise HealthError(f"{HEALTH_PATH} did not answer a JSON object")
    return body


@dataclass(frozen=True)
class HealthOutcome:
    passed: bool
    status: str | None
    checks: dict[str, str]
    # feature id -> why its check does not count; empty when passed
    failures: dict[str, str]
    error: str | None = None


def required_checks(features: Iterable[str]) -> dict[str, str]:
    """feature id -> health check key, for the resource-backed features among `features`."""
    return {feature: HEALTH_CHECKS[feature] for feature in features if feature in HEALTH_CHECKS}


def evaluate_health(body: dict, required: dict[str, str]) -> HealthOutcome:
    raw_checks = body.get("checks")
    checks = {str(k)[:40]: str(v)[:40] for k, v in raw_checks.items()} if isinstance(raw_checks, dict) else {}
    status = body.get("status") if isinstance(body.get("status"), str) else None
    failures: dict[str, str] = {}
    for feature, key in required.items():
        if not isinstance(raw_checks, dict) or key not in checks:
            failures[feature] = f"the health route reports no checks.{key}"
        elif checks[key] != "ok":
            failures[feature] = f"checks.{key} is {checks[key]!r}, not 'ok'"
            if key == "database":
                failures[feature] += f". {DATABASE_MIGRATIONS_HINT}"
    return HealthOutcome(not failures, status, checks, failures)


def await_health(
    url: str, required: dict[str, str], *, fetch: Callable[[str], dict] = fetch_health,
    attempts: int = 12, delay: float = 5.0, sleep: Callable[[float], None] = time.sleep,
) -> HealthOutcome:
    """Read the route until every required check is `ok`, allowing a just-started app a short time to connect."""
    last = HealthOutcome(False, None, {}, {feature: "the health route was not read" for feature in required})
    for attempt in range(max(1, attempts)):
        if attempt:
            sleep(delay)
        try:
            outcome = evaluate_health(fetch(url), required)
        except HealthError as exc:
            reason = str(exc)
            last = HealthOutcome(False, None, {}, {feature: reason for feature in required}, error=reason)
            continue
        if outcome.passed:
            return outcome
        last = outcome
    return last
