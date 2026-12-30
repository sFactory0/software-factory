"""LAUNCH_OPTIONS: every Launch Option of a Development Sandbox, declared once (ADR 0150, principle 12).

The order is the order of the options in ``modal-sandbox --help``. Add an option by adding one entry here.
"""

from __future__ import annotations

from sandbox.config import DEFAULT_METRO_PORT, DEFAULT_T3_PORT, DEFAULT_WEB_PORT, DEFAULT_XFCE_PORT
from sandbox.docker_cloud_sizes import DOCKER_CLOUD_SIZE_CHOICES
from sandbox.host_config._registry import ADMIN_SANDBOX_ENV, ADMIN_SANDBOX_MARKER

from ._option import DashboardControl, EnvVar, LaunchOption, Tunnel, UnconditionalEffect
from ._stages import Stage
from ._validate import validate_options

_ON = "1"
MEMORY_ERROR = "--memory must be positive GB and can only be used with --vm."

LAUNCH_OPTIONS: tuple[LaunchOption, ...] = (
    LaunchOption(
        "backend", "--backend", "value", "modal",
        "Sandbox Backend to launch in: modal (default), openshell on a qualified Trusted Device, or docker in Docker Cloud.",
        doc='Choose the Sandbox Backend: `modal`, `openshell`, or `docker`. Docker Cloud uses the shared environment image with a 24-hour lifetime.',
        dashboard=DashboardControl(
            label="Sandbox Backend",
            description="Modal runs in the cloud. OpenShell runs on a qualified Trusted Device. Docker runs in Docker Cloud for 24 hours.",
            order=0,
            fresh="editable",
            snapshot="omitted",
            fresh_default="modal",
            retained=False,
        ),
    ),
    LaunchOption(
        "backend_device", "--backend-device", "value", None,
        "Trusted Device id (or exact name) for --backend openshell.",
        requires=("backend",),
        requires_error="--backend-device can only be used with --backend openshell.",
        doc='Target Trusted Device for an `openshell` launch.',
        dashboard=DashboardControl(
            label="Trusted Device",
            description="The Linux x86_64 Trusted Device that runs the OpenShell sandbox.",
            order=1,
            fresh="editable",
            snapshot="omitted",
            fresh_default=None,
            retained=False,
        ),
    ),
    LaunchOption(
        "docker_size", "--docker-size", "value", None,
        "Docker Cloud size for a --backend docker launch: micro, small, medium, large or xl. Omit it to use the saved Host Default.",
        choices=DOCKER_CLOUD_SIZE_CHOICES,
        doc='Docker Cloud size for a `docker` launch: one named CPU and memory pair. Omitted, the saved Host Default applies.',
        doc_default="Host Default",
        dashboard=DashboardControl(
            label="Docker Cloud size",
            description="The CPU and memory pair for this Docker Cloud sandbox. Omit it to use the saved Host Default.",
            order=2,
            fresh="editable",
            snapshot="omitted",
            fresh_default=None,
            retained=False,
            backends=("docker",),
            host_default="docker_cloud_size",
        ),
    ),
    LaunchOption(
        "admin", "--admin", "switch", False,
        "Launch as an Admin Sandbox with Factory Host SSH access, admin-scoped launch secrets and tooling defaults.",
        env=(EnvVar(ADMIN_SANDBOX_ENV, ADMIN_SANDBOX_MARKER),),
        doc='Launch an **Admin Sandbox** with the Factory Host SSH connection and pin, `ADMIN_SANDBOX=1`, admin-scoped Host Configuration launch secrets and Modal/SOPS defaults where supported.',
        dashboard=DashboardControl(
            label="Is this admin sandbox?",
            description="Admin Sandboxes receive the Factory Host SSH connection, admin-scoped launch secrets and the default factory tooling.",
            order=15,
            fresh="editable",
            snapshot="readonly",
            fresh_default=True,
            fresh_scope="all",
            retained=True,
        ),
    ),
    LaunchOption(
        "full_clone", "--full-clone", "switch", False,
        "Clone complete Git commit history instead of default shallow clone (--depth 50).",
        env=(EnvVar("FULL_CLONE", _ON),),
        doc='Perform a full Git clone (default is shallow clone with depth 50).',
        dashboard=DashboardControl(
            label="Full Git clone (bypass depth 50 limit)",
            order=20,
            fresh="editable",
            snapshot="omitted",
            fresh_default=False,
            fresh_scope="repo",
            retained=False,
        ),
    ),
    LaunchOption(
        "react_native", "--react-native", "switch", False,
        "Also configure Android SDK, NDK, OpenJDK 17, Gradle cache volumes, and Metro bundler port forwarding for React Native.",
        env=(EnvVar("ENABLE_REACT_NATIVE", _ON), EnvVar("METRO_PORT", option="metro_port")),
        tunnel=Tunnel("metro_port", rank=3), hook="gradle_volumes", match_rank=2,
        stage=(Stage("tooling", "react-native", 20),), image_layers=("react_native",),
        doc='Install Android SDK/NDK, OpenJDK 17, Watchman, and Metro bundler tunnel.',
        dashboard=DashboardControl(
            label="React Native",
            order=70,
            fresh="hidden",
            snapshot="readonly",
            fresh_default=False,
            retained=True,
        ),
    ),
    LaunchOption(
        "modal", "--modal", "switch", False,
        "Also configure Python 3, virtual environment, Modal SDK, and decrypt Modal client credentials.",
        env=(EnvVar("ENABLE_MODAL", _ON),), match_rank=5,
        stage=(Stage("tooling", "modal", 30),), image_layers=("modal_tooling",),
        doc='Create the sandbox virtualenv, install Modal and requirements.txt, and configure Modal Profiles from required `MODAL_TOKENS`.',
        dashboard=DashboardControl(
            label="Modal SDK",
            order=50,
            fresh="hidden",
            snapshot="readonly",
            fresh_default=False,
            retained=True,
            omit_when_hidden_in_fresh=True,
        ),
    ),
    LaunchOption(
        "profile", "--profile", "value", None,
        "Modal workspace profile to launch the sandbox in and set as active in the sandbox.",
        env=(EnvVar("MODAL_PROFILE", option="profile"),),
        doc='Modal Profile for launch and in-sandbox tooling.',
        dashboard=DashboardControl(
            label="Target Modal Profile Workspace",
            order=10,
            fresh="editable",
            snapshot="editable",
            fresh_default=None,
            retained=False,
        ),
    ),
    LaunchOption(
        "metro_port", "--metro-port", "value", DEFAULT_METRO_PORT,
        f"Port for the React Native Metro bundler, only used with --react-native (default: {DEFAULT_METRO_PORT})",
        type=int,
        doc='Metro port, used with `--react-native`.',
        dashboard=DashboardControl(
            label="Metro Bundler Port",
            order=80,
            fresh="hidden",
            snapshot="readonly",
            fresh_default=DEFAULT_METRO_PORT,
            retained=True,
            applies_when="react_native",
        ),
    ),
    LaunchOption(
        "vm", "--vm", "switch", False,
        "Launch as a full Linux VM Sandbox (virtualization, Docker daemon, custom kernel privileges, swapfile allocation).",
        env=(EnvVar("ENABLE_DOCKER", _ON),), hook="vm_swap", match_rank=1,
        stage=(Stage("daemons", "docker", 20),),
        doc='Provision a Linux VM Sandbox with Docker daemon instead of standard container.',
        dashboard=DashboardControl(
            label="Linux VM Sandbox Mode",
            description="Enables virtualized hardware and Docker daemon",
            order=30,
            fresh="editable",
            snapshot="readonly",
            fresh_default=True,
            retained=True,
        ),
    ),
    LaunchOption(
        "memory", "--memory", "value", None,
        "With --vm, sizes the swapfile to 2 * N GB (2 GB by default); VM RAM is burstable up to the VM memory limit in Host Defaults (16 GB by default).",
        metavar="GB", type=int, requires=("vm",),
        requires_error=MEMORY_ERROR,
        check_rank=-1,
        doc='With `--vm`, sizes the swapfile to 2 x this value in GB (2 GB by default); VM RAM is burstable up to the VM memory limit in Host Defaults (16 GB by default).',
        dashboard=DashboardControl(
            label="Swap base (GB)",
            description="The swapfile is 2 x this value. VM RAM is burstable up to the VM memory limit in Host Defaults (16 GB by default).",
            order=40,
            fresh="editable",
            snapshot="readonly",
            fresh_default=1,
            retained=True,
            applies_when="vm",
            min_value=1,
            max_value=16,
            placeholder="1",
        ),
    ),
    LaunchOption(
        "no_cloudflare", "--no-cloudflare", "switch", False,
        "Disable the default Cloudflare Tunnel for this sandbox.",
        env=(EnvVar("ENABLE_CLOUDFLARE", "0"),),
        stage=(Stage("daemons", "cloudflare-tunnel", 10), Stage("tooling", "cloudflare-inspector", 60)),  # on unless this is set
        doc='Disable Cloudflare application ingress; without a tunnel token startup also skips initialization.',
        dashboard=DashboardControl(
            label="Cloudflare Tunnel",
            order=90,
            fresh="hidden",
            snapshot="readonly",
            fresh_default=False,
            retained=True,
            inverted_label=True,
        ),
    ),
    LaunchOption(
        "sops", "--sops", "switch", False,
        "Retain SOPS age private key and credentials in ~/.config/sops for interactive debugging.",
        env=(EnvVar("ENABLE_SOPS", _ON),), match_rank=6,
        stage=(Stage("credentials", "sops", 10),),
        doc='Retain Age private key in `~/.config/sops` for interactive debugging.',
        dashboard=DashboardControl(
            label="SOPS",
            order=60,
            fresh="hidden",
            snapshot="readonly",
            fresh_default=False,
            retained=True,
            omit_when_hidden_in_fresh=True,
        ),
    ),
    LaunchOption(
        "xfce", "--xfce", "switch", False,
        "Also run an XFCE 4 desktop with TigerVNC, noVNC, and Google Chrome exposed over Cloudflare Tunnel (implies --vm).",
        env=(
            EnvVar("ENABLE_XFCE", _ON), EnvVar("XFCE_PORT", option="xfce_port"),
            EnvVar("XFCE_PASSWORD", option="xfce_password"),
        ),
        tunnel=Tunnel("xfce_port", rank=2, skip_port=DEFAULT_WEB_PORT), implies=("vm",), match_rank=4,
        stage=(Stage("tooling", "xfce-inspector", 70), Stage("services", "xfce-desktop", 10)), image_layers=("xfce",),
        doc='Provision an interactive XFCE 4 desktop and Google Chrome (automatically enforces `--vm`).',
        dashboard=DashboardControl(
            label="XFCE Desktop",
            order=100,
            fresh="hidden",
            snapshot="readonly",
            fresh_default=False,
            retained=True,
        ),
    ),
    LaunchOption(
        "xfce_port", "--xfce-port", "value", DEFAULT_XFCE_PORT,
        f"Port for the noVNC web server, only used with --xfce (default: {DEFAULT_XFCE_PORT})", type=int,
        doc='Port for the noVNC websockify desktop bridge.',
        dashboard=DashboardControl(
            label="XFCE noVNC Port",
            order=110,
            fresh="hidden",
            snapshot="readonly",
            fresh_default=DEFAULT_XFCE_PORT,
            retained=True,
            applies_when="xfce",
        ),
    ),
    LaunchOption(
        "xfce_password", "--xfce-password", "value", None,
        "Optional password for VNC / noVNC authentication (defaults to passwordless with auto-connect).",
        doc='Optional password for VNC session authentication (defaults to passwordless).',
        dashboard=DashboardControl(
            label="VNC Password",
            order=120,
            fresh="hidden",
            snapshot="readonly",
            fresh_default=None,
            retained=True,
            applies_when="xfce",
            secret=True,
        ),
    ),
)

UNCONDITIONAL_EFFECTS: tuple[UnconditionalEffect, ...] = (
    UnconditionalEffect(
        "browser", env=(EnvVar("ENABLE_BROWSER", _ON),),
        stage=(Stage("tooling", "browser", 40),),
    ),
    UnconditionalEffect(
        "t3", env=(EnvVar("ENABLE_T3", _ON), EnvVar("T3_PORT", str(DEFAULT_T3_PORT)),
                  EnvVar("FLAGS_enforce_kernel_ipv6_support", "false"),
                  EnvVar("T3_SSH_HOST", instance_name=True)),
        tunnel_port=DEFAULT_T3_PORT, hook="t3_persistence",
        stage=(Stage("tooling", "t3-profile", 10), Stage("tooling", "t3-inspector", 50),
               Stage("services", "t3-server", 20)),
        image_layers=("t3_opencode", "t3_runtime"),
    ),
)

validate_options(LAUNCH_OPTIONS, UNCONDITIONAL_EFFECTS)
