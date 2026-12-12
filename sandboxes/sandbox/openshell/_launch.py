"""Launch and terminate OpenShell Development Sandboxes on a Trusted Device."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import re
import shlex
from typing import Any
from uuid import uuid4

from shared.image import manifest_digest

from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.trusted_devices import _bundle, _state, _tailnet
from sandbox.trusted_devices._models import DeviceRecord, public_device
from sandbox.workstation import WorkstationContext

from . import _tokens
from ._image import DEFAULT_LAYERS, build_context, image_tag

T3_PORT = 3775
_CREATE_BEGIN = "__SF_OPENSHELL_CREATE_BEGIN__"
_CREATE_END = "__SF_OPENSHELL_CREATE_END__"
_PAIR_BEGIN = "__SF_OPENSHELL_PAIR_BEGIN__"
_PAIR_END = "__SF_OPENSHELL_PAIR_END__"
_FORWARD = "__SF_OPENSHELL_FORWARD__"


class OpenShellError(ValueError):
    """A refused or failed OpenShell launch, with a message safe to show the operator."""


@dataclass
class OpenShellRunning:
    """The launch result shape the rest of the app reads (`response`)."""

    response: LaunchResponse
    device: DeviceRecord

    @property
    def sandbox(self) -> OpenShellRunning:
        return self

    def __iter__(self):
        return iter((self, self.response))


def _device(store, reference: str, *, require_ready: bool = True) -> DeviceRecord:
    state = _state.read(store)
    wanted = (reference or "").strip().casefold()
    row = next(
        (item for item in state.devices if item.id == reference or item.name.casefold() == wanted),
        None,
    )
    if row is None:
        raise OpenShellError("The selected Trusted Device is not registered in Factory Settings.")
    if row.access_state != "installed":
        raise OpenShellError("Install Factory access on the selected Trusted Device before launching OpenShell.")
    if not require_ready:
        return row
    readiness = public_device(row)["workstation"]["openshell"]
    if not readiness["ready"]:
        raise OpenShellError(readiness["reason"] or "OpenShell is not ready on the selected Trusted Device.")
    return row


def workstation_context(req: LaunchRequest, device: DeviceRecord, name: str, repository: str | None) -> WorkstationContext:
    capabilities = ["browser", "docker-isolation", "openshell", "t3"]
    if req.modal:
        capabilities.append("modal")
    if req.react_native:
        capabilities.append("react-native")
    return WorkstationContext(
        kind="openshell-sandbox",
        backend="openshell",
        isolation="docker",
        parent_device=device.name,
        device_id=device.id,
        sandbox_id=name,
        hostname=device.device.get("hostname"),
        repository=repository,
        manifest_version=1,
        manifest_digest=manifest_digest(),
        capabilities=tuple(sorted(set(capabilities))),
        access={"github": "none", "factory_host": "none"},
    )


def _layers(req: LaunchRequest) -> tuple[str, ...]:
    layers = list(DEFAULT_LAYERS)
    if req.modal:
        layers.append("modal_tooling")
    if req.react_native:
        layers.append("react_native")
    return tuple(dict.fromkeys(layers))


def launch(req: LaunchRequest, *, store, client=None, log_cb=None) -> OpenShellRunning:
    """Build the manifest image on the device, then create and pair a T3 sandbox."""
    if req.from_snapshot:
        raise OpenShellError("OpenShell does not support filesystem snapshots in the initial scope.")
    device = _device(store, req.backend_device or "")
    origin = _bundle.public_origin()
    if not origin:
        raise OpenShellError("The Factory needs a public HTTPS address before it can build an OpenShell image on a device.")
    token = _tokens.issue(build_context(layers=_layers(req)))
    repository = (req.repo or "").strip().rstrip("/") or None
    base = (req.name or (repository.rsplit("/", 1)[-1] if repository else "") or "sandbox").strip()
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", base).strip("-") or "sandbox"
    name = f"{base}-{uuid4().hex[:8]}"
    image = image_tag(manifest_digest(), _layers(req))
    context = workstation_context(req, device, name, repository)
    markdown = context.markdown()
    if log_cb:
        log_cb("Preparing the OpenShell image from the shared Image Manifest...")
    command = _launch_command(
        device_id=device.id,
        token=token,
        origin=origin,
        name=name,
        image=image,
        layers=_layers(req),
        context=context,
        markdown=markdown,
        req=req,
        repository=repository,
    )
    output = _run(device, command, client=client, timeout=1500)
    created = _json_between(output, _CREATE_BEGIN, _CREATE_END, "OpenShell did not return sandbox metadata.")
    sandbox_name = str(created.get("name") or created.get("sandbox") or name)
    service_url, device_port = _service_url(created), None
    forwarded = _forward(output)
    if forwarded:
        device_port, service_url = forwarded
    if not service_url:
        raise OpenShellError(
            "The OpenShell sandbox started, but its T3 service URL was not reported. "
            "Check `openshell service list` on the Trusted Device."
        )
    if device_port is None and _is_loopback(service_url):
        _run(device, f"openshell sandbox delete {shlex.quote(sandbox_name)} 2>&1 || true", client=client, timeout=120)
        raise OpenShellError(
            "The Trusted Device's OpenShell gateway returned a device-local T3 URL. "
            "Enable Tailscale on the device or configure the OpenShell gateway service domain, then retry."
        )
    if log_cb:
        log_cb("Minting the OpenShell T3 Pairing URL...")
    try:
        pair_output = _run(
            device,
            _pair_command(sandbox_name, service_url, device.name),
            client=client,
            timeout=180,
        )
        pairing = _json_between(pair_output, _PAIR_BEGIN, _PAIR_END, "OpenShell did not return a T3 Pairing URL.")
    except Exception:
        # Do not leave an unlisted sandbox behind when pairing fails.
        _run(device, f"openshell sandbox delete {shlex.quote(sandbox_name)} 2>&1 || true", client=client, timeout=120)
        raise
    t3_url = service_url.rstrip("/")
    t3_pair_url = _pairing_url(pairing, t3_url)
    response = LaunchResponse(
        sandbox_id=f"openshell-{device.id}-{sandbox_name}",
        app_name=req.name or base,
        sandbox_name=sandbox_name,
        backend="openshell",
        device_id=device.id,
        device_name=device.name,
        t3_url=t3_url,
        t3_port=T3_PORT,
        t3_pair_url=t3_pair_url,
        device_port=device_port,
        cloudflare_enabled=False,
        is_vm=False,
    )
    return OpenShellRunning(response=response, device=device)


def terminate(record, *, store, client=None) -> dict[str, Any]:
    """Delete one OpenShell sandbox on the device named by its Sandbox Features record."""
    device_ref = getattr(record, "device_id", None) or ""
    device = _device(store, device_ref, require_ready=False)
    name = getattr(record, "sandbox_name", None) or ""
    if not name:
        raise OpenShellError("The OpenShell sandbox name is missing from its record.")
    port = getattr(record, "device_port", None)
    if port:
        _run(device, f"openshell forward stop {int(port)} {shlex.quote(name)} 2>&1 || true", client=client, timeout=60)
    output = _run(device, f"openshell sandbox delete {shlex.quote(name)} 2>&1 || true", client=client, timeout=180)
    if "error" in output.casefold() and name in output:
        raise OpenShellError(output.strip()[-400:] or "OpenShell did not confirm deletion.")
    return {"sandbox_id": record.sandbox_id, "terminated": True}


def _run(device: DeviceRecord, command: str, *, client=None, timeout: int) -> str:
    try:
        tailnet = _tailnet.verified_origin(device.origin)
        result = (client or _client()).run(
            device.origin,
            device.identity,
            device.session,
            command,
            timeout=timeout,
            tailnet_origin=tailnet,
        )
    except Exception as exc:  # noqa: BLE001
        message = getattr(exc, "message", None) or str(exc)
        raise OpenShellError(f"The Trusted Device could not run the OpenShell launch ({message}).") from None
    return str(result.get("output") or "")


def _client():
    from sandbox.t3_device_client import AccessClient

    return AccessClient()


def _launch_command(
    *,
    device_id: str,
    token: str,
    origin: str,
    name: str,
    image: str,
    layers: tuple[str, ...],
    context: WorkstationContext,
    markdown: str,
    req: LaunchRequest,
    repository: str | None,
) -> str:
    env = context.environment()
    env.update({
        "T3_PORT": str(T3_PORT),
        "WORKSTATION_HOSTNAME": context.hostname or "",
        "WORKSTATION_CONTEXT_FILE": "/sandbox/.config/software-factory/workstation.json",
        "WORKSTATION_CONTEXT_MARKDOWN": "/sandbox/.config/software-factory/workstation.md",
        "WORKSTATION_CONTEXT_B64": base64.b64encode(
            json.dumps(context.document(), separators=(",", ":")).encode("utf-8")
        ).decode("ascii"),
        "WORKSTATION_CONTEXT_MARKDOWN_B64": base64.b64encode(markdown.encode("utf-8")).decode("ascii"),
    })
    if repository:
        env["GH_REPO"] = repository
        env["GITHUB_BRANCH"] = req.github_branch or "main"
        if req.full_clone:
            env["FULL_CLONE"] = "1"
    env_args = " ".join(
        f"--env {shlex.quote(f'{key}={value}')}" for key, value in sorted(env.items()) if value
    )
    labels = f"--label factory=software-factory --label device={device_id}"
    if repository:
        labels += f" --label repository={shlex.quote(repository)}"
    return f"""set -euo pipefail
. "$HOME/.config/software-factory/device.env"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
curl -fsSL -H "Authorization: Bearer {token}" '{origin.rstrip('/')}/api/device-access/openshell-image?id={token}' -o "$tmp/context.tar.gz"
mkdir -p "$tmp/context"
tar -xzf "$tmp/context.tar.gz" -C "$tmp/context"
if ! docker build --label software-factory.manifest={manifest_digest()} -t {shlex.quote(image)} "$tmp/context" >"$tmp/build.log" 2>&1; then
  tail -100 "$tmp/build.log" || true
  exit 1
fi
if [ -r "$HOME/.config/software-factory/github_token" ]; then
  export GH_TOKEN="$(cat "$HOME/.config/software-factory/github_token")"
fi
printf '%s\\n' {_CREATE_BEGIN!r}
create_json="$(openshell sandbox create --name {shlex.quote(name)} --from {shlex.quote(image)} --detach --policy "$tmp/context/factory/shared/openshell-policy.yaml" {env_args} {labels} --expose {T3_PORT} --output json -- /sandbox/.startup/openshell-startup.sh)"
printf '%s\\n' "$create_json"
printf '%s\\n' {_CREATE_END!r}
url="$(printf '%s' "$create_json" | grep -oE '"url"[[:space:]]*:[[:space:]]*"[^"]+"' | head -n 1 | sed -E 's/.*"([^"]+)"$/\\1/')"
case "$url" in
  *localhost*|*127.0.0.1*)
    ip="$(tailscale ip -4 2>/dev/null | head -n 1 || true)"
    if [ -z "$ip" ]; then ip="$(hostname -I 2>/dev/null | awk '{{print $1}}')"; fi
    if [ -n "$ip" ]; then
      port=$((18000 + ($$ % 1000)))
      nohup openshell forward start "$ip:$port" {shlex.quote(name)} >"$tmp/forward.log" 2>&1 &
      sleep 2
      if grep -q 'http' "$tmp/forward.log" 2>/dev/null; then
        printf '%s\\n' "{_FORWARD} $port http://$ip:$port"
      fi
    fi
    ;;
esac
"""


def _pair_command(name: str, service_url: str, device_name: str) -> str:
    origin = service_url.split("/", 3)
    base_url = "/".join(origin[:3])
    label = shlex.quote(f"OpenShell on {device_name}")
    write_runtime = f"""import json, pathlib, sys
base = pathlib.Path('/sandbox/.t3')
base.mkdir(parents=True, exist_ok=True)
(base / 'public_url').write_text(sys.argv[1] + '\\n')
runtime = base / 'userdata' / 'server-runtime.json'
if runtime.is_file():
    data = json.loads(runtime.read_text())
    data['devUrl'] = sys.argv[1]
    runtime.write_text(json.dumps(data, indent=2))
"""
    return f"""set -euo pipefail
openshell sandbox exec -n {shlex.quote(name)} --no-login-shell -- python3 -c {shlex.quote(write_runtime)} {shlex.quote(base_url)}
printf '%s\\n' {_PAIR_BEGIN!r}
pairing=""
for attempt in $(seq 1 30); do
  if pairing="$(openshell sandbox exec -n {shlex.quote(name)} --no-login-shell --env HOME=/sandbox -- /usr/local/bin/t3 auth pairing create --base-dir /sandbox/.t3 --ttl 24h --label {label} --base-url {shlex.quote(base_url)} --json 2>&1)"; then
    break
  fi
  sleep 2
done
printf '%s\\n' "$pairing"
printf '%s\\n' {_PAIR_END!r}
"""


def _forward(output: str) -> tuple[int, str] | None:
    """Read the device-bound Tailscale forward a local OpenShell service needed."""
    for line in reversed(output.splitlines()):
        if not line.startswith(_FORWARD):
            continue
        parts = line[len(_FORWARD):].split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].startswith("http"):
            return int(parts[0]), parts[1]
    return None


def _is_loopback(url: str) -> bool:
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "").casefold()
    return host in {"localhost", "127.0.0.1", "::1", "openshell.localhost"} or host.endswith(".localhost")


def _json_between(output: str, begin: str, end: str, error: str) -> dict:
    start = output.rfind(begin)
    finish = output.rfind(end)
    if start < 0 or finish <= start:
        raise OpenShellError(error + " " + (output.strip()[-400:] or ""))
    try:
        value = json.loads(output[start + len(begin):finish].strip())
    except ValueError:
        raise OpenShellError(error) from None
    if not isinstance(value, dict):
        raise OpenShellError(error)
    return value


def _service_url(payload: dict) -> str | None:
    urls = payload.get("service_urls") or payload.get("serviceUrls") or payload.get("services")
    if isinstance(urls, dict):
        for value in urls.values():
            if isinstance(value, str) and value.startswith("http"):
                return value
            if isinstance(value, dict) and isinstance(value.get("url"), str):
                return value["url"]
    if isinstance(urls, list):
        for item in urls:
            if isinstance(item, dict) and isinstance(item.get("url"), str):
                return item["url"]
            if isinstance(item, str) and item.startswith("http"):
                return item
    for key in ("url", "t3_url", "service_url"):
        value = payload.get(key)
        if isinstance(value, str) and value.startswith("http"):
            return value
    return None


def _pairing_url(payload: dict, t3_url: str) -> str:
    url = payload.get("url")
    if isinstance(url, str) and url.startswith("http"):
        return url
    credential = payload.get("credential")
    if isinstance(credential, str) and credential:
        return f"{t3_url.rstrip('/')}/pair#token={credential}"
    raise OpenShellError("OpenShell created the sandbox, but T3 did not return a Pairing URL.")
