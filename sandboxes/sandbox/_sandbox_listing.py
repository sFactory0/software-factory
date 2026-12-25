"""Lists Modal Sandboxes through App-scoped calls, which exclude stopped Sandboxes.

The environment-wide ``Sandbox.list()`` is deprecated (2026-08-10) and sets ``include_finished=False``, so it drops
stopped Sandboxes too. An unscoped listing enumerates the live Apps of an Environment and asks each App for its
Sandboxes. An App that Modal reports as stopped is not enumerated, so its Sandboxes are not listed either.
"""

from __future__ import annotations

import modal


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
    raw: list[modal.Sandbox] = []
    for app in environment.apps.list():
        raw.extend(modal.Sandbox.list(app_id=app.app_id, client=client))
    return raw
