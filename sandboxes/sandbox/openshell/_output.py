"""Read the structured results the OpenShell CLI writes for one launch."""

from __future__ import annotations

import json

from . import _scripts
from ._errors import OpenShellError


def service_url(created: dict) -> str | None:
    urls = created.get("service_urls")
    if isinstance(urls, dict):
        for value in urls.values():
            if isinstance(value, str) and value.startswith("http"):
                return value
    for key in ("service_url", "url"):
        value = created.get(key)
        if isinstance(value, str) and value.startswith("http"):
            return value
    return None


def forward(output: str) -> tuple[int, str] | None:
    """Read the device-bound Tailscale forward a local OpenShell service needed."""
    for line in reversed(output.splitlines()):
        if not line.startswith(_scripts.FORWARD):
            continue
        parts = line[len(_scripts.FORWARD):].split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].startswith("http"):
            return int(parts[0]), parts[1]
    return None


def is_loopback(url: str) -> bool:
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "").casefold()
    return host in {"localhost", "127.0.0.1", "::1", "openshell.localhost"} or host.endswith(".localhost")


def json_between(output: str, begin: str, end: str, error: str) -> dict:
    start = output.rfind(begin)
    finish = output.rfind(end)
    if start < 0 or finish <= start:
        raise OpenShellError(error + " " + (output.strip()[-400:] or ""))
    body = output[start + len(begin):finish].strip()
    try:
        value = json.loads(body)
    except ValueError:
        decoder = json.JSONDecoder()
        value = None
        for index, character in enumerate(body):
            if character not in "[{":
                continue
            try:
                candidate, _ = decoder.raw_decode(body[index:])
            except ValueError:
                continue
            if isinstance(candidate, dict):
                value = candidate
                break
        if value is None:
            raise OpenShellError(error) from None
    if not isinstance(value, dict):
        raise OpenShellError(error)
    return value


def pairing_url(payload: dict, t3_url: str) -> str:
    url = payload.get("url")
    if isinstance(url, str) and url.startswith("http"):
        return url
    credential = payload.get("credential")
    if isinstance(credential, str) and credential:
        return f"{t3_url.rstrip('/')}/pair#token={credential}"
    raise OpenShellError("OpenShell created the sandbox, but T3 did not return a Pairing URL.")
