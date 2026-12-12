#!/usr/bin/env python3
"""CLI entrypoint for scaffolding applications from the Software Factory App Template."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

# Ensure sandboxes package root is on sys.path when invoked directly as script
_SANDBOXES_ROOT = Path(__file__).resolve().parent.parent
if _SANDBOXES_ROOT.is_dir():
    _root_str = str(_SANDBOXES_ROOT)
    if sys.path[:1] != [_root_str]:
        sys.path.insert(0, _root_str)
elif Path("/opt/sandboxes").is_dir() and "/opt/sandboxes" not in sys.path:
    sys.path.append("/opt/sandboxes")

from sandbox.app_scaffolder import (
    AppScaffoldRequest,
    CloudWiringOptions,
    scaffold_app,
)


def create_parser() -> argparse.ArgumentParser:
    """Builds the argument parser for create-app."""
    parser = argparse.ArgumentParser(
        prog="create-app",
        description="Scaffold a new Next.js + optional Expo app from the Software Factory App Template.",
    )
    parser.add_argument(
        "dir",
        nargs="?",
        default=None,
        help="Target directory or project name (default: my-base-app).",
    )
    parser.add_argument(
        "--mobile-app",
        dest="mobile_app",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Include React Native / Expo mobile client.",
    )
    parser.add_argument(
        "--db",
        dest="db",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Adopt the database feature: @repo/db, Drizzle config, migrations runner and local PostgreSQL (default: enabled).",
    )
    parser.add_argument(
        "--auth",
        dest="auth",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Adopt the auth feature: @repo/auth on Better Auth (requires --db; default: enabled with --db).",
    )
    parser.add_argument(
        "--skills",
        dest="skills",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Include allowlisted agent skills and docs (default: enabled).",
    )
    parser.add_argument(
        "--install",
        dest="install",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Run pnpm install after scaffolding, which downloads the factory packages from GitHub Releases (default: enabled).",
    )
    parser.add_argument(
        "--git",
        dest="git",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Initialize Git repository with initial commit (default: enabled).",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Continue an existing committed scaffold: verify, push, and register it without regenerating files (requires --github).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow scaffolding into a non-empty directory.",
    )
    parser.add_argument(
        "-y",
        "--default",
        action="store_true",
        help="Use default template options without prompting.",
    )

    # Factory cloud automation flags
    parser.add_argument(
        "--github",
        action="store_true",
        help="Create GitHub repository in GH_ORG_NAME and push initial commit.",
    )
    parser.add_argument(
        "--public",
        action="store_true",
        help="Create public GitHub repository (used with --github; default: private).",
    )
    parser.add_argument(
        "--repo-name",
        default=None,
        help="Override GitHub/config env repository name (<repo> or <owner>/<repo>).",
    )
    parser.add_argument(
        "--provision-db",
        action="store_true",
        help="Provision a Resource Plane PostgreSQL database into the connected project's staging.env.",
    )
    parser.add_argument(
        "--provision-s3",
        action="store_true",
        help="Provision a Resource Plane S3 bucket into the connected project's staging.env.",
    )
    parser.add_argument(
        "--deploy",
        action="store_true",
        help="Deploy the pushed GitHub repository to the Resource Plane VPS; requires --github.",
    )
    parser.add_argument(
        "--subdomain",
        default=None,
        help="Override subdomain label when used with --deploy.",
    )
    parser.add_argument(
        "--base-domain",
        default=None,
        help="Override APPS_BASE_DOMAIN when used with --deploy.",
    )
    parser.add_argument(
        "--skip-migrate",
        action="store_true",
        help="Skip automatic database migration when used with --deploy.",
    )
    return parser


def _prompt_text(prompt: str, default: str) -> str:
    answer = input(f"? {prompt} ({default}): ").strip()
    return answer or default


def _prompt_bool(prompt: str, default: bool) -> bool:
    hint = "Y/n" if default else "y/N"
    answer = input(f"? {prompt} ({hint}): ").strip().lower()
    if not answer:
        return default
    return answer in ("y", "yes")


def _has_git_authorship(project_dir: Path) -> bool:
    """Checks the identity create-app will use for its initial commit before writing files."""
    if os.environ.get("GIT_AUTHOR_NAME") and os.environ.get("GIT_AUTHOR_EMAIL"):
        return True
    config_dir = project_dir if (project_dir / ".git").exists() else Path.cwd()
    values = []
    for key in ("user.name", "user.email"):
        result = subprocess.run(
            ["git", "-C", str(config_dir), "config", "--get", key],
            capture_output=True,
            text=True,
            check=False,
        )
        values.append(result.stdout.strip() if result.returncode == 0 else "")
    return all(values)


def _resolve_options(args: argparse.Namespace, argv: list[str]) -> tuple[AppScaffoldRequest, CloudWiringOptions]:
    has_explicit_flags = any(arg.startswith("-") for arg in argv)
    is_interactive = bool(sys.stdin.isatty() and not args.default and not has_explicit_flags)

    target_dir_raw = args.dir
    mobile_app = args.mobile_app
    db = args.db
    auth = args.auth
    skills = args.skills
    install = args.install
    git = args.git

    if is_interactive:
        if not target_dir_raw:
            target_dir_raw = _prompt_text("What will your project be called?", "my-base-app")
        if mobile_app is None:
            mobile_app = _prompt_bool("Include React Native / Expo mobile app?", False)
        if db is None:
            db = _prompt_bool("Include the database feature (PostgreSQL, Drizzle)?", True)
        if auth is None:
            auth = _prompt_bool("Include Better Auth?", True) if db else False
        if skills is None:
            skills = _prompt_bool("Include allowlisted Agent Skills Suite?", True)
        if install is None:
            install = _prompt_bool("Run pnpm install?", True)
        if git is None:
            git = _prompt_bool("Initialize a new Git repository?", True)
    else:
        target_dir_raw = target_dir_raw or "my-base-app"
        mobile_app = bool(mobile_app) if mobile_app is not None else False
        db = True if db is None else bool(db)
        # Authentication persists to the database (ADR 0139), so it defaults on only with --db.
        auth = db if auth is None else bool(auth)
        skills = True if skills is None else bool(skills)
        install = True if install is None else bool(install)
        git = True if git is None else bool(git)

    if auth and not db:
        raise ValueError("--auth requires --db: authentication persists to the database (ADR 0139).")

    raw_path = Path(target_dir_raw)
    project_dir = raw_path if raw_path.is_absolute() else (Path.cwd() / raw_path)
    project_dir = project_dir.resolve()
    project_name = project_dir.name

    scaffold_req = AppScaffoldRequest(
        project_name=project_name,
        project_dir=project_dir,
        mobile_app=mobile_app,
        db=db,
        auth=auth,
        skills=skills,
        install=install,
        git=git,
        force=args.force,
    )

    github = bool(args.github)
    provision_db = bool(args.provision_db)
    provision_s3 = bool(args.provision_s3)
    if args.deploy and not github:
        raise ValueError("--deploy requires --github so the repository is pushed before deployment.")
    if (provision_db or provision_s3) and not github:
        raise ValueError("--provision-db and --provision-s3 require --github to connect the project first.")
    if github:
        if not args.resume and not git:
            raise ValueError("--github requires Git initialization so the generated project can be committed and pushed.")
        from sandbox.config import resolve_factory_credentials, resolve_factory_root
        from sandbox.env_store import resolve_gh_token

        credentials = resolve_factory_credentials(
            repo_root=resolve_factory_root(),
            mutate_environ=False,
        )
        if not (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or credentials.gh_token or resolve_gh_token()):
            raise ValueError("GitHub token is required for --github. Configure GH_TOKEN or authenticate with `gh auth login`.")
        repository = (args.repo_name or project_name).strip().rstrip("/")
        if "/" not in repository:
            if not (os.environ.get("GH_ORG_NAME") or os.environ.get("GH_ORG") or credentials.gh_org_name):
                raise ValueError("GitHub repository owner is required. Set GH_ORG_NAME or pass --repo-name <owner>/<repo>.")
        if not args.resume and not _has_git_authorship(scaffold_req.project_dir):
            raise ValueError("Git author name and email are required for --github. Configure `git config user.name` and `git config user.email` first.")

    cloud_opts = CloudWiringOptions(
        github=github,
        public_repo=args.public,
        repo_name=args.repo_name,
        provision_db=provision_db,
        provision_s3=provision_s3,
        deploy=bool(args.deploy),
        subdomain=args.subdomain,
        base_domain=args.base_domain,
        skip_migrate=bool(args.skip_migrate),
    )
    return scaffold_req, cloud_opts


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for create-app."""
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = create_parser()
    args = parser.parse_args(raw_argv)

    from sandbox.projects._instructions import instruction_notice

    notice = instruction_notice()
    if notice:
        print(notice, file=sys.stderr)

    try:
        scaffold_req, cloud_opts = _resolve_options(args, raw_argv)
        verification = None
        if args.resume:
            if not cloud_opts.github:
                raise ValueError("--resume requires --github so the existing scaffold is pushed and registered.")
            from sandbox.app_scaffolder._resume import resume_scaffold

            print(f"Resuming existing project at {scaffold_req.project_dir}...")
            res, verification = resume_scaffold(scaffold_req)
            print(f"✓ Reused the committed scaffold at {res.git_commit[:12]} without rewriting project files")
            print("✓ Adopted features: " + ", ".join(f"{item.feature_id} {item.version}" for item in res.features))
            if verification is not None:
                for message in verification.messages:
                    icon = "✓" if message.endswith("passed") else "⚠"
                    print(f"{icon} Project verification: {message}")
            else:
                print(f"⚠ Factory features not recorded: {res.template_release_error}")
        else:
            print(f"Creating app '{scaffold_req.project_name}' at {scaffold_req.project_dir}...")
            res = scaffold_app(scaffold_req)
            print(f"✓ Scaffolded App Template ({'web + mobile' if res.mobile_app else 'web'})")
            print("✓ Adopted features: " + ", ".join(f"{item.feature_id} {item.version}" for item in res.features))
            if res.install_message:
                print(f"⚠ {res.install_message}")
            for note in res.install_notes:
                print(f"⚠ {note}")
            if res.payload_resynced:
                print(f"✓ Updated payload files to the installed package versions: {', '.join(res.payload_resynced)}")

            if cloud_opts.github and res.template_release:
                from sandbox.app_scaffolder._verification import verify_app_template_project
                from sandbox.projects._registry import load_registry

                verification = verify_app_template_project(
                    res.project_dir,
                    dependencies_installed=res.installed_deps,
                    committed=res.git_committed,
                    expected_commit=res.git_commit,
                    registry=load_registry(res.template_dir),
                )
                for message in verification.messages:
                    icon = "✓" if message.endswith("passed") else "⚠"
                    print(f"{icon} Project verification: {message}")
            elif cloud_opts.github:
                print(f"⚠ Factory features not recorded: {res.template_release_error}")

        has_cloud = any(
            [
                cloud_opts.github,
                cloud_opts.provision_db,
                cloud_opts.provision_s3,
                cloud_opts.deploy,
            ]
        )
        cloud_res = None
        if has_cloud:
            from sandbox.app_scaffolder import wire_cloud_resources

            def report_inventory_retry(receipt_id: str) -> None:
                print(
                    "⚠ Project work succeeded, but its inventory update is pending. "
                    f"Retry only that update with: modal-sandbox projects retry {receipt_id}",
                    file=sys.stderr,
                )

            cloud_res = wire_cloud_resources(
                res.project_name,
                res.project_dir,
                cloud_opts,
                scaffold_result=res,
                verification=verification,
                inventory_pending_fn=report_inventory_retry,
                resuming=bool(args.resume),
            )
            if cloud_res.github_repo:
                print(f"✓ Pushed GitHub repository: https://github.com/{cloud_res.github_repo}")
            if cloud_res.project_registered:
                print(f"✓ Connected Factory Project: {cloud_res.github_repo}")
            if cloud_res.recorded_features:
                versions = {item.feature_id: item.version for item in res.features}
                print(
                    "✓ Recorded in the Project Feature Manifest: "
                    + ", ".join(
                        f"{feature_id} {versions.get(feature_id, 'unknown')}"
                        for feature_id in cloud_res.recorded_features
                    )
                )
            elif cloud_res.inventory_message:
                print(f"⚠ Project inventory: {cloud_res.inventory_message}")
            if cloud_res.inventory_notice:
                print(f"⚠ Project inventory: {cloud_res.inventory_notice}")
            if cloud_res.provision_report:
                from sandbox.projects._provision_cli import format_report

                print("✓ Provisioned project resources:")
                print("\n".join(format_report(cloud_res.provision_report)))
                if scaffold_req.auth and cloud_opts.provision_db and cloud_res.github_repo:
                    repo = cloud_res.github_repo.rsplit("/", 1)[-1]
                    print(f"  To provision auth, run: modal-sandbox projects provision {repo} auth")
            if cloud_res.pending_features:
                repo = cloud_res.github_repo.rsplit("/", 1)[-1]
                print("Features awaiting staging verification: " + ", ".join(cloud_res.pending_features))
                print(
                    "  After provisioning every selected feature and pushing any changes, run from the operator's "
                    "machine, Factory Host, or factory-repository sandbox: "
                    f"modal-sandbox projects verify {repo} {' '.join(cloud_res.pending_features)}"
                )
            if cloud_res.deploy_result is not None:
                print(f"✓ Deployed Hosted App: {cloud_res.deploy_result.url} ({cloud_res.deploy_result.remote_dir})")
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print("\nNext steps:")
    print(f"  cd {res.project_dir}")
    if not res.installed_deps:
        print("  pnpm install")
    if res.db:
        print("  docker compose -f docker-compose.db.yml up -d --wait")
        print("  pnpm --filter ./apps/web db:migrate")
    print("  pnpm dev")
    if res.mobile_app:
        print("  pnpm mobile")
    return 2 if has_cloud and cloud_res is not None and cloud_res.inventory_receipt_id else 0


if __name__ == "__main__":
    sys.exit(main())
