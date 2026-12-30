"""Terminal formatting, QR code generation, and SSH configuration helpers."""

import io
import os
from pathlib import Path
import sys
from typing import Any

import modal

from .config import DEFAULT_WEB_PORT, DEFAULT_XFCE_PORT


def generate_ascii_qr(data: str) -> str | None:
    """Generates an inverted unicode ASCII QR code string for terminal display."""
    try:
        import qrcode

        qr = qrcode.QRCode(border=1)
        qr.add_data(data)
        buf = io.StringIO()
        qr.print_ascii(out=buf, invert=True)
        return buf.getvalue().rstrip()
    except Exception:
        return None


def generate_ssh_config_snippet(
    instance_name: str,
    ssh_host: str,
    ssh_port: int,
) -> str:
    """Generates the SSH client config block for the sandbox instance."""
    return (
        f"Host {instance_name}\n"
        f"  HostName {ssh_host}\n"
        f"  Port {ssh_port}\n"
        f"  User root\n"
        f"  IdentityFile ~/.ssh/modal-sandbox\n"
        f"  StrictHostKeyChecking no\n"
        f"  UserKnownHostsFile /dev/null\n"
    )


def append_ssh_config(
    instance_name: str,
    ssh_host: str,
    ssh_port: int,
    config_path: Path | None = None,
) -> bool:
    """Appends SSH connection details to ~/.ssh/config.

    Returns True if successfully appended, False otherwise.
    Never raises an exception; logs warning to stderr on failure.
    """
    if config_path is None:
        config_path = Path("~/.ssh/config").expanduser()

    try:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        snippet = generate_ssh_config_snippet(instance_name, ssh_host, ssh_port)

        prefix = ""
        if config_path.is_file() and config_path.stat().st_size > 0:
            with open(config_path, "r", encoding="utf-8") as f:
                content = f.read()
                if not content.endswith("\n\n"):
                    if content.endswith("\n"):
                        prefix = "\n"
                    else:
                        prefix = "\n\n"

        with open(config_path, "a", encoding="utf-8") as f:
            f.write(prefix + snippet)
        return True
    except Exception as exc:
        print(
            f"⚠️  Warning: Failed to append SSH connection details to {config_path}: {exc}",
            file=sys.stderr,
        )
        return False


_SIGN_IN_PROVIDERS = (
    ("codex", "Codex"),
    ("claude", "Claude"),
    ("antigravity", "Antigravity"),
    ("opencode", "OpenCode"),
)


def _print_sign_ins(sign_ins: list[dict[str, Any]] | None) -> None:
    """Print each Provider's attached Sign-ins and staging, or why none was attached."""
    if not sign_ins:
        return
    for provider, title in _SIGN_IN_PROVIDERS:
        rows = [row for row in sign_ins if isinstance(row, dict) and row.get("provider") == provider]
        if not rows:
            continue
        granted = [row for row in rows if row.get("sign_in_id")]
        if not granted:
            reason = str(rows[0].get("reason") or "manual sign-in")
            print(f"  • {title} Sign-in: none ({reason})")
            continue
        for row in granted:
            account = str(row.get("account_name") or "").strip()
            name = str(row.get("name") or "Sign-in").strip()
            label = f"{account} · {name}" if account else name
            staged = " (staged)" if provider in {"codex", "claude"} else ""
            print(f"  • {title} Sign-in: {label}{staged}")


def print_access_info(
    sandbox: modal.Sandbox | None = None,
    app_name: str = "",
    sandbox_name: str | None = None,
    ssh_info: tuple[str, int] | None = None,
    metro_url: str | None = None,
    metro_port: int | None = None,
    t3_url: str | None = None,
    t3_port: int | None = None,
    t3_pair_url: str | None = None,
    t3_qr_code: str | None = None,
    t3_persist: bool = False,
    xfce_url: str | None = None,
    xfce_port: int | None = None,
    xfce_password: str | None = None,
    memory_gb: int | None = None,
    cloudflare_enabled: bool = True,
    sops_enabled: bool = False,
    is_vm: bool = False,
    sandbox_id: str | None = None,
    sign_ins: list[dict[str, Any]] | None = None,
):
    print("\n" + "=" * 60)
    print("🏝️  Sandbox Ready!")
    print(f"  • App:      {app_name}")
    if sandbox_name:
        print(f"  • Sandbox:  {sandbox_name}")
    sb_id = sandbox_id or (sandbox.object_id if sandbox else "unknown")
    print(f"  • Shell:    modal shell {sb_id}")
    if cloudflare_enabled:
        tunnel_domain = os.getenv("MODAL_SANDBOX_TUNNEL_DOMAIN") or os.getenv("CLOUDFLARE_TUNNEL_DOMAIN", "")
        if tunnel_domain:
            url = tunnel_domain if tunnel_domain.startswith(("http://", "https://")) else f"https://{tunnel_domain}"
            print(f"  • Cloudflare: {url} (port {DEFAULT_WEB_PORT})")
        else:
            print(f"  • Cloudflare: Active on port {DEFAULT_WEB_PORT} (set MODAL_SANDBOX_TUNNEL_DOMAIN to display custom URL)")
    if memory_gb:
        print(f"  • Memory:   Burstable (128 MiB - 16 GiB) + {memory_gb * 2} GB swap")
    elif is_vm:
        print("  • Memory:   Burstable (128 MiB - 16 GiB) + 2 GB swap")
    if metro_url:
        print(f"  • Metro:    {metro_url} (port {metro_port})")
    if sops_enabled:
        print("  • SOPS:     Enabled (the age key is delivered only to Admin Sandboxes)")
    if xfce_url:
        print(f"  • XFCE Desktop: {xfce_url} (port {xfce_port or DEFAULT_XFCE_PORT})")
        if xfce_password:
            print(f"  • VNC Password: {xfce_password}")
    if t3_pair_url:
        print(f"  • T3 Code:  {t3_pair_url}")
    elif t3_url:
        print(f"  • T3 Code:  {t3_url} (port {t3_port})")
        print(f"  • Web UI:   {t3_url}")
    _print_sign_ins(sign_ins)
    if t3_persist and (t3_pair_url or t3_url):
        print("  • T3 Storage: Factory Host persistent store")
    instance_name = sandbox_name or app_name
    if ssh_info:
        ssh_host, ssh_port = ssh_info
        ssh_cmd = (
            f"ssh -i ~/.ssh/modal-sandbox -o StrictHostKeyChecking=no -p {ssh_port} root@{ssh_host}"
        )
        print(f"  • SSH:      {ssh_cmd}")
        print("\nVS Code / SSH Config snippet:")
        print(generate_ssh_config_snippet(instance_name, ssh_host, ssh_port).rstrip("\n"))
    if t3_qr_code:
        print("\nScan with T3 Code Mobile App (iOS / Android):")
        for line in t3_qr_code.splitlines():
            print(f"  {line}")
    print("=" * 60 + "\n")



def print_snapshot_info(
    snapshot_id: str,
    image_id: str,
    name: str,
    ttl_days: int,
    expires_at: float,
    sandbox_id: str,
    profile: str | None = None,
) -> None:
    """Prints friendly CLI summary for captured or inspected snapshots."""
    import datetime

    exp_date = datetime.datetime.fromtimestamp(expires_at, datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )
    print("\n" + "=" * 60)
    print("📸  Snapshot Summary")
    print(f"  • Name:        {name}")
    print(f"  • Snapshot ID: {snapshot_id}")
    print(f"  • Image ID:    {image_id}")
    print(f"  • Source SB:   {sandbox_id}")
    if profile:
        print(f"  • Profile:     {profile}")
    print(f"  • Retention:   {ttl_days} days (Expires: {exp_date})")
    print(f"  • Resume:      modal-sandbox --from-snapshot {image_id} --name resumed-sandbox")
    print("=" * 60 + "\n")


def display_launch_summary(
    response: Any,
    sandbox: modal.Sandbox | None = None,
    register_ssh: bool = True,
    custom_ssh_path: Path | None = None,
) -> None:
    """Unified entry point for displaying sandbox launch summary and configuring SSH access.

    Accepts either a LaunchResponse domain model or a serialized response dictionary.
    """
    if hasattr(response, "as_dict"):
        data = response.as_dict()
        ssh_info = response.ssh_info
    elif isinstance(response, dict):
        data = response
        raw_ssh = data.get("ssh_info")
        ssh_info = tuple(raw_ssh) if raw_ssh else None
    else:
        data = getattr(response, "__dict__", {})
        raw_ssh = getattr(response, "ssh_info", None)
        ssh_info = tuple(raw_ssh) if raw_ssh else None

    app_name = data.get("app_name", "")
    sandbox_name = data.get("sandbox_name")
    sandbox_id = data.get("sandbox_id")

    print_access_info(
        sandbox=sandbox,
        app_name=app_name,
        sandbox_name=sandbox_name,
        sandbox_id=sandbox_id,
        ssh_info=ssh_info,
        metro_url=data.get("metro_url"),
        metro_port=data.get("metro_port"),
        t3_url=data.get("t3_url"),
        t3_port=data.get("t3_port"),
        t3_pair_url=data.get("t3_pair_url"),
        t3_qr_code=data.get("t3_qr_code"),
        t3_persist=bool(data.get("t3_persist", False)),
        sign_ins=data.get("sign_ins"),
        xfce_url=data.get("xfce_url"),
        xfce_port=data.get("xfce_port"),
        xfce_password=data.get("xfce_password"),
        memory_gb=data.get("memory_gb"),
        cloudflare_enabled=data.get("cloudflare_enabled", True),
        sops_enabled=data.get("sops_enabled", False),
        is_vm=data.get("is_vm", False),
    )

    launch_config_warning = data.get("launch_config_warning")
    if launch_config_warning or data.get("launch_config_recorded") is False:
        print(
            f"⚠️  Warning: {launch_config_warning or 'Sandbox launch configuration could not be saved; snapshot capture is blocked.'}",
            file=sys.stderr,
        )

    if ssh_info and register_ssh:
        instance_name = sandbox_name or app_name
        kwargs: dict[str, Any] = {
            "instance_name": instance_name,
            "ssh_host": ssh_info[0],
            "ssh_port": ssh_info[1],
        }
        if custom_ssh_path is not None:
            kwargs["config_path"] = custom_ssh_path
        append_ssh_config(**kwargs)

