"""Lists Modal Sandboxes through App-scoped calls, which exclude stopped Sandboxes.

The environment-wide ``Sandbox.list()`` is deprecated (2026-08-10) and sets ``include_finished=False``, so it drops
stopped Sandboxes too. An unscoped listing enumerates the live Apps of an Environment and asks each App for its
Sandboxes. An App that Modal reports as stopped is not enumerated, so its Sandboxes are not listed either.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import modal

_MAX_APP_LISTING_WORKERS = 6


def _list_app_sandboxes(app: modal.App, client: modal.Client) -> list[modal.Sandbox]:
    return list(modal.Sandbox.list(app_id=app.app_id, client=client))


def list_raw_sandboxes(
    client: modal.Client,
    app_id: str | None,
    environment_name: str | None = None,
) -> list[modal.Sandbox]:
    """Lists one App's Sandboxes, or every live App's in an Environment: the named one, else the client's context."""
    if app_id:
        return list(modal.Sandbox.list(app_id=app_id, client=client))
    environment = (
        modal.Environment.from_name(environment_name, client=client)
        if environment_name
        else modal.Environment.from_context(client=client)
    )
    apps = list(environment.apps.list())
    if not apps:
        return []
    if len(apps) == 1:
        return _list_app_sandboxes(apps[0], client)
    workers = min(_MAX_APP_LISTING_WORKERS, len(apps))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        per_app = list(executor.map(lambda app: _list_app_sandboxes(app, client), apps))
    raw: list[modal.Sandbox] = []
    for sandboxes in per_app:
        raw.extend(sandboxes)
    return raw
