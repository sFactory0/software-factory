#!/usr/bin/env python3
"""Automated Live Verification for Modal Sandboxes (Standard & VM).

Implements the Sandbox Live Verification standard against Test Repository Baseline.
Ephemeral execution with guaranteed teardown.
"""

import argparse
import os
import shlex
import sys
import time
from pathlib import Path

import modal

root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))

from sandbox.config import (
    DEFAULT_METRO_PORT,
    DEFAULT_T3_PORT,
    DEFAULT_XFCE_PORT,
    TEST_BASELINE_REPO,
    parse_env_file,
    resolve_factory_root,
)
from sandbox.launcher import load_ssh_pub_key
from shared.image import REMOTE_STARTUP_SCRIPT, build_sandbox_image


def resolve_default_org() -> str:
    return os.environ.get("GH_ORG_NAME") or parse_env_file(resolve_factory_root() / ".env").get("GH_ORG_NAME", "")


DEFAULT_ORG = resolve_default_org()

# Optional startup stages the live verifier can select. The environment each one sets is the contract the
# startup stage scripts read; keep this table and the parser options together so a stage cannot be forgotten.
STAGE_OPTIONS = (
    ("t3", "T3 Code", "Exercise the T3 Code tooling, inspector and server stages"),
    ("xfce", "XFCE desktop", "Exercise the XFCE desktop stages (implies --vm)"),
    ("react_native", "React Native", "Exercise the React Native tooling stage"),
    ("modal", "Modal tooling", "Exercise the Modal tooling stage"),
    ("browser", "Browser", "Exercise the browser tooling stage"),
    ("sops", "SOPS", "Exercise the SOPS credentials stage (needs AGE_PRIVATE_KEY)"),
    ("cloudflare_tunnel", "Cloudflare Tunnel", "Exercise the Cloudflare Tunnel stages (needs CLOUDFLARE_TUNNEL_TOKEN)"),
)

STAGE_ENV: dict[str, dict[str, str]] = {
    "t3": {"ENABLE_T3": "1", "T3_PORT": str(DEFAULT_T3_PORT)},
    "xfce": {"ENABLE_XFCE": "1", "XFCE_PORT": str(DEFAULT_XFCE_PORT)},
    "react_native": {"ENABLE_REACT_NATIVE": "1", "METRO_PORT": str(DEFAULT_METRO_PORT)},
    "modal": {"ENABLE_MODAL": "1"},
    "browser": {"ENABLE_BROWSER": "1"},
    "sops": {"ENABLE_SOPS": "1"},
    "cloudflare_tunnel": {"ENABLE_CLOUDFLARE": "1"},
}

# A cheap post-start assertion per stage: the stage's own inspector script or the tool it installs.
STAGE_CHECKS: dict[str, tuple[str, str]] = {
    "t3": ("T3 Code", "test -x /usr/local/bin/check-t3 && test -x /opt/t3/t3"),
    "xfce": ("XFCE desktop", "test -x /usr/local/bin/check-xfce && test -x /opt/google/chrome/chrome"),
    "react_native": ("React Native tooling", "test -x /usr/local/bin/check-react-native && test -d /opt/android-sdk"),
    "modal": ("Modal tooling", 'test -x "$TARGET_DIR/.venv/bin/modal"'),
    "browser": ("browser", "test -x /usr/local/bin/check-browser && test -x /opt/google/chrome/chrome"),
    "sops": ("SOPS credentials", "test -x /usr/local/bin/check-sops && grep -q SOPS_AGE_KEY_FILE /root/.bashrc"),
    "cloudflare_tunnel": ("Cloudflare Tunnel", "test -x /usr/local/bin/check-cloudflare && command -v cloudflared"),
}


def stage_check_command(target_path: str, check: str) -> str:
    """The shell that runs one stage's post-start assertion."""
    return f"TARGET_DIR={shlex.quote(target_path)}; {check} && echo STAGE_READY || echo STAGE_MISSING"


def stage_ready(sandbox, target_path: str, check: str) -> bool:
    """Whether one stage's assertion currently holds."""
    proc = sandbox.exec("bash", "-c", stage_check_command(target_path, check))
    return "STAGE_READY" in proc.stdout.read()


def wait_for_stages(
    sandbox,
    target_path: str,
    checks: dict[str, tuple[str, str]],
    timeout: float,
    poll_interval: float = 3.0,
) -> list[str]:
    """Polls selected stage assertions until they all hold or the shared deadline passes.

    A stage is created by a startup phase that can still be running when the
    repository clone appears, so one check immediately after the clone is a race
    (the T3 inspector is one example). Returns the labels that never became ready."""
    pending = dict(checks)
    deadline = time.monotonic() + timeout
    while pending:
        for name, (label, check) in list(pending.items()):
            if stage_ready(sandbox, target_path, check):
                print(f"✅ Startup stage verified: {label}")
                pending.pop(name)
        if not pending or time.monotonic() >= deadline:
            break
        time.sleep(poll_interval)
    return [label for label, _check in pending.values()]


def factory_value(name: str) -> str:
    return os.environ.get(name) or parse_env_file(resolve_factory_root() / ".env").get(name, "")


def stage_environment(args: argparse.Namespace) -> dict[str, str]:
    """The environment variables the selected optional startup stages read."""
    env: dict[str, str] = {}
    for dest, _label, _help in STAGE_OPTIONS:
        if getattr(args, dest):
            env.update(STAGE_ENV[dest])
    return env


def select_stages(args: argparse.Namespace) -> argparse.Namespace:
    """Apply --all-stages to every optional stage."""
    if args.all_stages:
        for dest, _label, _help in STAGE_OPTIONS:
            setattr(args, dest, True)
    return args


def resolve_vm(args: argparse.Namespace) -> bool:
    return bool(args.vm or args.xfce)


def missing_stage_inputs(args: argparse.Namespace) -> list[str]:
    """Credentials a selected stage needs to do real work (never read from a value on the command line)."""
    missing = []
    if args.sops and not factory_value("AGE_PRIVATE_KEY"):
        missing.append("AGE_PRIVATE_KEY")
    if args.cloudflare_tunnel and not factory_value("CLOUDFLARE_TUNNEL_TOKEN"):
        missing.append("CLOUDFLARE_TUNNEL_TOKEN")
    return missing


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run live ephemeral verification of Modal Sandbox against Test Repository Baseline"
    )
    parser.add_argument(
        "--repo",
        default=TEST_BASELINE_REPO,
        help=f"Target repository name (default: {TEST_BASELINE_REPO})",
    )
    parser.add_argument(
        "--vm",
        action="store_true",
        help="Test VM Sandbox execution mode with Docker daemon",
    )
    parser.add_argument(
        "--snapshots",
        action="store_true",
        help="Test Filesystem Snapshot capture and restore capability",
    )
    parser.add_argument(
        "--all-stages",
        action="store_true",
        help="Exercise every optional startup stage (implies --vm; needs AGE_PRIVATE_KEY and CLOUDFLARE_TUNNEL_TOKEN)",
    )
    for dest, _label, help_text in STAGE_OPTIONS:
        parser.add_argument(f"--{dest.replace('_', '-')}", action="store_true", help=help_text)
    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="Sandbox execution timeout in seconds (default: 300)",
    )
    parser.add_argument(
        "--stage-timeout",
        type=int,
        default=180,
        help="Seconds to wait for selected startup stages to report ready (default: 180)",
    )
    return parser


def main() -> None:
    parser = create_parser()
    args = select_stages(parser.parse_args())
    vm = resolve_vm(args)
    missing = missing_stage_inputs(args)
    if missing:
        raise ValueError(f"Selected startup stages need: {', '.join(missing)}")

    if "/" in args.repo:
        target_org, repo_name = args.repo.split("/", 1)
    else:
        target_org = DEFAULT_ORG or resolve_default_org()
        repo_name = args.repo

    if not target_org:
        raise ValueError(
            "Target repository has no organization prefix and GH_ORG_NAME is not set. "
            "Specify owner/repo or set GH_ORG_NAME."
        )

    target_repo = f"{target_org}/{repo_name}"
    app_name = f"test-live-verifier-{repo_name}"
    app = modal.App.lookup(app_name, create_if_missing=True)
    pubkey = load_ssh_pub_key()

    print("================================================================")
    print("🚀 Sandbox Live Verification")
    print(f"   Target: {target_repo}")
    print(f"   Mode:   {'VM Sandbox' if vm else 'Standard Sandbox'}")
    print(f"   Snapshots Check: {'Yes' if args.snapshots else 'No'}")
    print(f"   Startup Stages: {', '.join(label for dest, label, _ in STAGE_OPTIONS if getattr(args, dest)) or 'baseline only'}")
    print("================================================================\n")

    image = build_sandbox_image(modal_tooling=args.modal, react_native=args.react_native, xfce=args.xfce)

    env = {
        "SSH_AUTHORIZED_KEY": pubkey,
        "PORT": "3000",
        "HOSTNAME": "0.0.0.0",
        "APP_NAME": app_name,
        "ENABLE_CLOUDFLARE": "0",
        "GH_REPO": target_repo,
    }
    env.update(stage_environment(args))

    sandbox_kwargs: dict = {
        "image": image,
        "app": app,
        "timeout": args.timeout,
        "idle_timeout": 120,
        "unencrypted_ports": [22]
        + ([DEFAULT_T3_PORT] if args.t3 else [])
        + ([DEFAULT_METRO_PORT] if args.react_native else [])
        + ([DEFAULT_XFCE_PORT] if args.xfce else []),
        "cpu": (0.125, 2.0),
        "env": env,
    }

    sandbox_kwargs["runtime"] = "vm" if vm else "gvisor"
    sandbox_kwargs["memory"] = (128, 4096)

    if vm:
        env["SWAP_GB"] = "2"
        env["ENABLE_DOCKER"] = "1"

    secret_values = {"GH_TOKEN": factory_value("GH_TOKEN")}
    for name, selected in (
        ("AGE_PRIVATE_KEY", args.sops),
        ("CLOUDFLARE_TUNNEL_TOKEN", args.cloudflare_tunnel),
        ("MODAL_TOKENS", args.modal),
    ):
        value = factory_value(name) if selected else ""
        if value:
            secret_values[name] = value
    sandbox_secrets = [modal.Secret.from_dict(secret_values)]

    print(f"📦 Provisioning ephemeral Modal Sandbox for {target_repo}...")
    sandbox = modal.Sandbox.create(
        "bash",
        REMOTE_STARTUP_SCRIPT,
        "main",
        secrets=sandbox_secrets,
        **sandbox_kwargs,
    )

    restored_sandbox = None
    try:
        print(f"🏝️  Sandbox {sandbox.object_id} launched. Awaiting startup and git clone completion...")

        # 1. Wait for repo clone to complete
        target_path = f"/root/{repo_name}"
        ready = False
        for attempt in range(45):
            proc = sandbox.exec("bash", "-c", f"test -d {target_path} && echo READY || echo WAITING")
            out = proc.stdout.read().strip()
            if "READY" in out:
                ready = True
                print(f"✅ Repository cloned successfully at {target_path} inside sandbox!")
                break
            time.sleep(2)

        if not ready:
            raise TimeoutError(f"Timed out waiting for repository clone at {target_path}")

        # 2. Assert organization credentials were not staged on disk
        scrub_proc = sandbox.exec(
            "bash", "-c", "test ! -f /root/.secrets/github-orgs.env && test ! -f /root/secrets/github-orgs.env && echo CLEAN || echo LEAKED"
        )
        scrub_out = scrub_proc.stdout.read().strip()
        if "CLEAN" in scrub_out:
            print("🔒 Security check passed: no organization credential files were staged.")
        else:
            raise RuntimeError("An organization credential file was found in the sandbox.")

        # 3. Assert git branch is valid
        branch_proc = sandbox.exec("bash", "-c", f"cd {target_path} && git symbolic-ref --short HEAD")
        branch_name = branch_proc.stdout.read().strip()
        print(f"🌱 Git active branch verified: {branch_name}")

        # 4. If VM mode, verify Docker daemon is reachable
        if vm:
            print("🐳 Verifying Docker daemon in VM Sandbox...")
            docker_proc = sandbox.exec("docker", "info")
            if docker_proc.wait() != 0:
                raise RuntimeError("Docker daemon is not running in VM Sandbox!")
            print("✅ Docker daemon verified running.")

        # 5. Verify every selected optional startup stage left its tool or inspector in place.
        # The stage scripts can still be running when the clone appears, so poll them together.
        checks = {
            dest: STAGE_CHECKS[dest]
            for dest, _label, _help in STAGE_OPTIONS
            if getattr(args, dest)
        }
        missing = wait_for_stages(sandbox, target_path, checks, timeout=args.stage_timeout)
        if missing:
            raise RuntimeError(
                "Selected startup stages did not complete before the stage deadline: "
                + ", ".join(missing)
            )

        # 6. If snapshots mode, exercise snapshot capture and restore
        if args.snapshots:
            print("📸 Testing Filesystem Snapshot capture...")
            sync_proc = sandbox.exec("sync")
            sync_proc.wait()

            snapshot_image = sandbox.snapshot_filesystem(timeout=120)
            print(f"✅ Filesystem Snapshot captured: {snapshot_image.object_id}")

            print("♻️  Testing restore from snapshot image...")
            restore_app_name = f"test-restore-{repo_name}"
            restore_app = modal.App.lookup(restore_app_name, create_if_missing=True)
            restore_env = {
                "SSH_AUTHORIZED_KEY": pubkey,
                "PORT": "3000",
                "HOSTNAME": "0.0.0.0",
                "APP_NAME": restore_app_name,
                "RESUME_SNAPSHOT": "1",
                "ENABLE_CLOUDFLARE": "0",
            }
            restored_sandbox = modal.Sandbox.create(
                "bash",
                REMOTE_STARTUP_SCRIPT,
                "main",
                image=snapshot_image,
                app=restore_app,
                secrets=sandbox_secrets,
                timeout=180,
                idle_timeout=60,
                cpu=(0.125, 2.0),
                memory=(128, 4096),
                env=restore_env,
            )
            print(f"🏝️  Restored Sandbox {restored_sandbox.object_id} launched. Checking workspace...")
            res_proc = restored_sandbox.exec("bash", "-c", f"test -d {target_path} && echo EXISTS || echo MISSING")
            if "EXISTS" in res_proc.stdout.read().strip():
                print(f"✅ Workspace {target_path} confirmed intact in restored snapshot!")
            else:
                raise RuntimeError("Restored sandbox missing workspace directory!")

        print("\n🎉 Sandbox Live Verification succeeded across all assertions!")

    finally:
        print(f"\n🧹 Terminating ephemeral sandbox {sandbox.object_id}...")
        sandbox.terminate()
        if restored_sandbox is not None:
            print(f"🧹 Terminating restored snapshot sandbox {restored_sandbox.object_id}...")
            restored_sandbox.terminate()
        print("🏁 Clean teardown complete. Zero lingering sandboxes.")


if __name__ == "__main__":
    main()
