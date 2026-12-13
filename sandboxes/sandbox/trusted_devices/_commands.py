"""Shell commands and result markers exchanged with a Trusted Device over T3 terminal."""

from __future__ import annotations

STATUS_PREFIX = "__SF_DEVICE_STATUS__"
OK = "__SF_DEVICE_OK__"
INSTALLED = "__SF_DEVICE_INSTALLED__"
REFRESHED = "__SF_DEVICE_REFRESHED__"
ERROR = "__SF_DEVICE_ERROR__"
REMOVED = "__SF_DEVICE_REMOVED__"
AGENT = '"$HOME/.local/bin/software-factory-device"'


def status_values(output: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in output.splitlines():
        line = raw.strip()
        if not line.startswith(STATUS_PREFIX):
            continue
        key, separator, value = line[len(STATUS_PREFIX):].partition("=")
        if separator and key:
            values[key] = value
    return values


def identity_mismatch(values: dict[str, str], device_id: str) -> str | None:
    """Refuse an agent installed by another Factory when it reports its identity.

    Agents installed before this check report no ``device_id`` status line, so their
    behavior is unchanged.
    """
    reported = values.get("device_id")
    if not reported or reported == device_id:
        return None
    return (
        "The installed device agent is bound to another Factory. "
        "Remove this device, then add it again and install access from this Factory."
    )


def error_marker(output: str) -> str | None:
    index = output.find(ERROR)
    if index < 0:
        return None
    return output[index + len(ERROR):].strip().splitlines()[0][:400] or "The device reported a failure."


def access_from(values: dict[str, str], available: dict) -> dict:
    return {
        "factory_host": values.get("factory_host") == "ok",
        "github": values.get("github") == "ok",
        "organization": available.get("organization"),
        "host": available.get("host"),
        "user": available.get("user"),
        "port": available.get("port"),
    }


def device_with_openshell(device: dict, values: dict[str, str]) -> dict:
    """Fold the installer's capability lines back into the device record, preserving probe data."""
    result = dict(device)
    tools = dict(result.get("tools") or {})
    if "docker" in values:
        tools["docker"] = values.get("docker") in {"ready", "not-running"}
        tools["dockerRunning"] = values.get("docker") == "ready"
    if "openshell" in values:
        tools["openshell"] = values.get("openshell") == "ready"
    if "tailscale_ssh" in values:
        tools["tailscaleSsh"] = values.get("tailscale_ssh") == "ready"
    if "landlock" in values:
        tools["landlock"] = values.get("landlock") == "yes"
    result["tools"] = tools
    if values.get("arch"):
        result["arch"] = values["arch"]
    return result


def install_command(origin: str, device_id: str, token: str) -> str:
    base = origin.rstrip("/")
    return (
        "tmp=\"$(mktemp)\" && "
        f"curl -fsSL --max-time 30 -H 'Authorization: Bearer {token}' "
        f"'{base}/api/device-access/installer.sh?device={device_id}' -o \"$tmp\" && "
        f"sh \"$tmp\" install --backend '{base}' --device '{device_id}' --token '{token}'; rc=$?; "
        "rm -f \"$tmp\"; "
        "if [ \"$rc\" -eq 0 ]; then printf '\\n__SF_DEVICE_OK__ installed\\n'; "
        "else printf '\\n__SF_DEVICE_ERROR__ installer exited %s\\n' \"$rc\"; fi"
    )


def agent_status_command() -> str:
    return f"{AGENT} status"


def agent_refresh_command() -> str:
    return (
        'cfg="${XDG_CONFIG_HOME:-$HOME/.config}/software-factory/device.env"; '
        'if [ -r "$cfg" ]; then '
        '. "$cfg"; '
        'tmp="$(mktemp)"; '
        'if curl -fsSL --max-time 30 -H "Authorization: Bearer $CLIENT_TOKEN" '
        '"${BACKEND%/}/api/device-access/installer.sh?device=$DEVICE_ID" -o "$tmp" 2>/dev/null '
        '&& grep -q "run_status()" "$tmp" 2>/dev/null; then '
        'mkdir -p "$HOME/.local/bin" && mv "$tmp" "$HOME/.local/bin/software-factory-device" && chmod 755 "$HOME/.local/bin/software-factory-device"; '
        'else rm -f "$tmp"; fi; '
        'fi; '
        f"{AGENT} refresh"
    )


def agent_remove_command() -> str:
    return (
        "if [ -x \"$HOME/.local/bin/software-factory-device\" ]; then "
        f"{AGENT} remove; "
        "else printf '__SF_DEVICE_REMOVED__ already absent\\n'; fi"
    )
