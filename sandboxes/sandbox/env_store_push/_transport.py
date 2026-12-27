"""Transport, SOPS encryption, repository environment record write, and Git identity helpers for repository environments."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any

from sandbox import secrets_store

def resolve_age_recipient(recipient: str | None = None, *, age_key: str | None = None) -> str:
    """Resolve an Age recipient from an explicit value, environment, or private key."""
    if recipient and recipient.strip():
        return recipient.strip()
    for name in ("AGE_RECIPIENT", "SOPS_AGE_RECIPIENT"):
        configured = os.environ.get(name)
        if configured and configured.strip():
            return configured.strip()
    from sandbox.env_store import resolve_age_key

    key = age_key if age_key is not None else resolve_age_key()
    if key and key.strip():
        try:
            from pyrage.x25519 import Identity

            return str(Identity.from_str(key.strip()).to_public())
        except Exception:  # noqa: BLE001 - library errors must not expose the private key
            raise ValueError("Configured Age private key is malformed.") from None
    raise ValueError(
        "Age recipient not configured. Pass --recipient or set AGE_RECIPIENT to the public key; "
        "AGE_PRIVATE_KEY is also accepted."
    )


class NonInteractivePromptError(RuntimeError):
    """Raised when interactive confirmation is required on a non-TTY stdin."""


@dataclass
class PushFileOutcome:
    """Outcome for an individual file within an env-store push operation."""

    vault_name: str
    rel_path: str
    target_path: str
    success: bool
    commit_sha: str | None = None
    message: str = ""


@dataclass
class PushResult:
    """Outcome of an env-store push operation."""

    success: bool
    repo_name: str
    target_path: str
    commit_sha: str | None = None
    message: str = ""
    org_name: str | None = None
    pushed_files: list[PushFileOutcome] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    failed_files: list[PushFileOutcome] = field(default_factory=list)
    declined_all: bool = False


def ensure_gitignore(repo_dir: Path) -> bool:
    """Ensures .gitignore in the target repository ignores .env files."""
    gitignore = repo_dir / ".gitignore"
    if not gitignore.is_file():
        gitignore.write_text(".env*\n", encoding="utf-8")
        return True
    content = gitignore.read_text(encoding="utf-8")
    if any(p in (".env", ".env*", ".env.*") for p in [line.strip() for line in content.splitlines()]):
        return False
    with open(gitignore, "a", encoding="utf-8") as f:
        f.write(("" if content.endswith("\n") or not content else "\n") + ".env*\n")
    return True


def run_sops_encrypt(
    src_file: Path,
    dest_file: Path,
    recipient: str,
    filename_override: str | None = None,
) -> None:
    """Encrypts src_file with SOPS using recipient Age key."""
    if not shutil.which("sops"):
        raise RuntimeError("sops executable not found in PATH.")
    cmd = ["sops", "--encrypt"]
    if filename_override:
        cmd.extend(["--filename-override", filename_override])
    cmd.extend(["--age", recipient, str(src_file)])
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"SOPS encryption failed: {res.stderr.strip()}")
    dest_file.write_text(res.stdout, encoding="utf-8")


def write_project_record(
    owner: str,
    env_repo: str,
    path: str,
    content_bytes: bytes,
    token: str,
    commit_message: str | None = None,
    store: Any = None,
) -> str:
    """Write one environment record to the factory repository environment records, replacing its content (ADR 0182).

    ``owner``, ``env_repo`` and ``token`` are unused. They keep the call shape of the retired GitHub writer
    that the push tooling still passes; nothing here writes to GitHub.
    """
    del owner, env_repo, token
    from sandbox.environment_records._remote_store import open_project_record_store

    parts = [p for p in path.strip("/").split("/") if p]
    scope = parts[1] if len(parts) >= 3 and parts[0] in ("env", "caddy") else (parts[0] if parts else "config")
    filename = parts[-1] if parts else path
    message = commit_message or f"chore({scope}): update {filename}"
    commit = (store or open_project_record_store()).upsert(path, content_bytes, message)
    return commit.commit_sha or commit.sha


def copy_plaintext(src_path: Path, dst_path: Path, recipient: str, filename_override: str | None = None) -> None:
    """The Secrets Store path: the file goes up as plain text over the Factory channel, which encrypts it (ADR 0241)."""
    shutil.copyfile(src_path, dst_path)


def _encrypt_and_commit(
    src_path: Path,
    owner: str,
    vault_repo: str,
    vault_path: str,
    token: str,
    recipient: str,
    commit_msg: str | None = None,
    encrypt_fn: Any = None,
    commit_fn: Any = None,
    filename_override: str | None = None,
) -> str:
    enc = encrypt_fn or (copy_plaintext if secrets_store.writes_enabled() else run_sops_encrypt)
    com = commit_fn or write_project_record
    with tempfile.NamedTemporaryFile("w+", suffix=".env", delete=False) as tmp_enc:
        tmp_enc_path = Path(tmp_enc.name)
    try:
        try:
            enc(src_path, tmp_enc_path, recipient, filename_override=filename_override)
        except TypeError:
            enc(src_path, tmp_enc_path, recipient)
        return com(
            owner=owner,
            env_repo=vault_repo,
            path=vault_path,
            content_bytes=tmp_enc_path.read_bytes(),
            token=token,
            commit_message=commit_msg,
        )
    finally:
        if tmp_enc_path.is_file():
            tmp_enc_path.unlink()


def _resolve_repo_context(
    repo_dir: Path,
    repo_name: str | None,
    org_name: str | None,
    gh_token: str | None,
    recipient: str | None,
) -> tuple[str, str | None, str | None, str, str | None]:
    """Resolves the repository and Age recipient; the GitHub arguments are retained for compatibility."""
    from sandbox.env_store import detect_repo_name, resolve_gh_token

    det_org, det_name = detect_repo_name(repo_dir)
    final_repo = repo_name or det_name
    final_org = org_name or det_org or os.environ.get("GH_ORG_NAME")
    token = resolve_gh_token(gh_token) or ""
    try:
        recip = resolve_age_recipient(recipient)
    except ValueError as exc:
        return final_repo, final_org, token, "", str(exc)
    return final_repo, final_org or "", token, recip, None


def push_repo_git_identity(
    repo_dir: Path,
    name: str | None = None,
    email: str | None = None,
    repo_name: str | None = None,
    org_name: str | None = None,
    gh_token: str | None = None,
    recipient: str | None = None,
    vault_repo: str | None = None,
    encrypt_fn: Any = None,
    commit_fn: Any = None,
) -> PushResult:
    """Encrypts repository-specific Git authorship and writes env/<repo>/git.env to the repository environment record store."""
    from sandbox.env_store import DEFAULT_VAULT_REPO, ENV_STORE_PREFIX

    target_vault_repo = vault_repo or DEFAULT_VAULT_REPO
    final_repo, final_org, token, recip, err = _resolve_repo_context(repo_dir, repo_name, org_name, gh_token, recipient)
    if err:
        return PushResult(False, final_repo, "", message=err)

    final_name = name or os.environ.get("GIT_AUTHOR_NAME")
    final_email = email or os.environ.get("GIT_AUTHOR_EMAIL")
    if not final_name or not final_email:
        for cmd, attr in [("user.name", "final_name"), ("user.email", "final_email")]:
            if not locals()[attr]:
                res = subprocess.run(["git", "-C", str(repo_dir), "config", cmd], capture_output=True, text=True, check=False)
                if res.returncode == 0 and res.stdout.strip():
                    if attr == "final_name":
                        final_name = res.stdout.strip()
                    if attr == "final_email":
                        final_email = res.stdout.strip()

    if not final_name or not final_email:
        return PushResult(False, final_repo, "", message="Git author name and email are required. Provide --name and --email, or configure git user.name and user.email.")

    raw_env_content = f"GIT_AUTHOR_NAME='{final_name}'\nGIT_AUTHOR_EMAIL='{final_email}'\n"
    with tempfile.NamedTemporaryFile("w+", suffix=".env", delete=False) as tmp_src:
        tmp_src.write(raw_env_content)
        tmp_src_path = Path(tmp_src.name)
    try:
        vault_path = f"{ENV_STORE_PREFIX}/{final_repo}/git.env"
        sha = _encrypt_and_commit(
            tmp_src_path,
            final_org,
            target_vault_repo,
            vault_path,
            token,
            recip,
            commit_msg=f"chore({final_repo}): update git.env authorship",
            encrypt_fn=encrypt_fn,
            commit_fn=commit_fn,
        )
        return PushResult(True, final_repo, vault_path, commit_sha=sha, message="Pushed git authorship successfully.", org_name=final_org)
    finally:
        if tmp_src_path.is_file():
            tmp_src_path.unlink()
