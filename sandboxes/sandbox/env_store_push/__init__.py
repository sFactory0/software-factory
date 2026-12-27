"""repository environment record store (env/) push and secret encryption package.

Handles encrypting local environment secrets with SOPS using recipient Age keys,
writing encrypted payloads to `factory.db` under env/<repo>/, and managing the
env.map mapping manifest.
"""

from sandbox.env_store_push._sync import push_repo_env
from sandbox.env_store_push._transport import (
    NonInteractivePromptError,
    PushFileOutcome,
    PushResult,
    write_project_record,
    ensure_gitignore,
    push_repo_git_identity,
    run_sops_encrypt,
    resolve_age_recipient,
)

__all__ = [
    "NonInteractivePromptError",
    "PushFileOutcome",
    "PushResult",
    "write_project_record",
    "ensure_gitignore",
    "push_repo_env",
    "push_repo_git_identity",
    "run_sops_encrypt",
    "resolve_age_recipient",
]
