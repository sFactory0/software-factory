"""``/api/host-config/credential-health``: the status-only credential health panel (ADR 0227).

``GET`` reads the saved state and the process environment and contacts no provider. ``POST .../refresh`` is the explicit
Refresh: it runs the Resource Plane admin-token check once. Responses carry labels, states and enum values only, never a
credential value, a masked hint, a line of a ``.env`` file or an exception message. The dashboard writes all wording.
"""

from fastapi import APIRouter, Depends

from sandbox._route_helpers import fail as _fail
from sandbox._route_helpers import no_cache as _no_cache
from sandbox.host_key._doctor import Report, build_report
from sandbox.host_key._resolve import pin_status as pin_status_fn

from ._service import HostConfig

router = APIRouter(
    prefix="/api/host-config/credential-health",
    tags=["Host Configuration"],
    dependencies=[Depends(_no_cache)],
)

PROBE_TIMEOUT_SECONDS = 10.0


def _status(report: Report, *, probe_run: bool) -> dict:
    items = [
        {
            "group": row.group,
            "label": row.label,
            "state": row.base,
            "ok": row.ok,
            "origin": row.origin,
            "probe": row.probe,
        }
        for row in report.rows
        if row.label  # explanation lines carry free text from the probe, so they never leave the Factory Backend
    ]
    return {"probe_run": probe_run, "needs_attention": report.problems, "items": items}


def _report(*, probe: bool) -> dict:
    try:
        report = build_report(
            PROBE_TIMEOUT_SECONDS,
            dotenv={},  # the Factory Backend reads its environment and its store, never a .env file
            status_fn=pin_status_fn,
            saved_for=HostConfig().saved_for,
            probe=probe,
        )
    except Exception:
        # Never echo the exception: a store or probe error may carry a submitted value.
        raise _fail(503, "Credential status is temporarily unavailable.") from None
    return _status(report, probe_run=probe)


@router.get("")
def credential_health_status():
    """The saved status. No provider is contacted, and the admin token is reported as not run."""
    return _report(probe=False)


@router.post("/refresh")
def credential_health_refresh():
    """The explicit Refresh: one read-only Resource Plane call for the admin token, nothing else."""
    return _report(probe=True)
