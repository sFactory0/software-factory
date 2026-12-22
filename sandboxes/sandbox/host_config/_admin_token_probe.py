"""The Resource Plane admin-token check of the credential health panel (ADR 0227).

One read-only ``list_projects`` call with the saved admin token. Its answer is classified into a state, and the
detail text is for the CLI only: the Factory Backend's route returns the state and fixed wording, never the detail.
Nothing calls this on a timer, on page load, or as a save gate.
"""

from collections.abc import Callable
from typing import Any

import httpx

PROBE_TOOL = "list_projects"


def probe_admin_token(
    timeout: float,
    client: httpx.Client | None = None,
    call: Callable[..., Any] | None = None,
) -> tuple[str, str]:
    """``(state, detail)``: ``accepted``, ``rejected``, ``unreachable``, or ``not checked`` when there is nothing to call with."""
    from sandbox.db_host_client import ResourcePlaneAuthError, call_mcp_tool, resolve_db_host_config

    try:
        config = resolve_db_host_config()
    except ValueError as exc:
        return "not checked", str(exc)
    try:
        (call or call_mcp_tool)(
            config.base_url,
            config.admin_token,
            PROBE_TOOL,
            {},
            timeout=timeout,
            client=client,
        )
    except ResourcePlaneAuthError as exc:
        return "rejected", str(exc)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code == 403:
            return (
                "rejected",
                f"{config.base_url} answered HTTP 403 Forbidden to the admin token.",
            )
        return "unreachable", f"{config.base_url} answered HTTP {code}."
    except (httpx.TransportError, OSError) as exc:
        return "unreachable", f"cannot reach {config.base_url} ({type(exc).__name__})."
    except RuntimeError:
        # The server authenticated the call and then refused the tool: the token itself is fine.
        return "accepted", ""
    except ValueError:
        return (
            "unreachable",
            f"{config.base_url} gave an answer that is not a Resource Plane response.",
        )
    return "accepted", ""
