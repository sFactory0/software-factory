"""Short-lived GitHub installation tokens fetched by an installed Trusted Device."""

from __future__ import annotations


def device_token(store, device_id: str, client_token: str) -> dict:
    """Mint a short-lived GitHub installation token for one installed Trusted Device.

    The device authenticates with its existing bound client token; the App private key stays on the Factory Host.
    """
    from sandbox.github_app._runtime import runtime_installation_token

    from . import _bundle, _state
    from ._models import TrustedDeviceError
    from ._service import _DEVICE_ID, _lock, _record

    if not _DEVICE_ID.match(device_id or ""):
        raise TrustedDeviceError("The device identifier is invalid.", 422)
    with _lock(store, device_id, kind="delivery"):
        row = _record(_state.read(store), device_id)
        if row.access_state == "removing":
            raise TrustedDeviceError("This device is being removed. Retry removal in Factory Settings.", 409)
        if not _bundle.matches(client_token, row.client_token_hash):
            raise TrustedDeviceError("This device is no longer authorized. Add it again from Factory Settings.", 401)
        if not row.install_certificate or not row.ssh_public_key:
            raise TrustedDeviceError("This device is not fully installed. Add it again from Factory Settings.", 409)
    try:
        token = runtime_installation_token()
    except Exception as exc:  # noqa: BLE001 - map a connection failure to a device-safe error
        status = 409 if getattr(exc, "status", None) in (401, 403, 404, 409, 422) else 503
        raise TrustedDeviceError(str(exc), status) from None
    if token is None:
        raise TrustedDeviceError(
            "Connect a GitHub Organization in Connections before using this device.", 409
        )
    return {"token": token.token, "expires_at": token.expires_at}
