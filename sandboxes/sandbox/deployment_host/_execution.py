"""Dispatches one durable job using its immutable host configuration snapshot."""

from contextlib import contextmanager
import os
from pathlib import Path
import tempfile

from sandbox.deployments._configuration import CONFIG_KEY, load_snapshot
from sandbox.host_key import write_job_known_hosts
from sandbox.deployments._pipeline import execute as execute_dashboard
from sandbox.docs_deploy import execute_docs_deploy
from sandbox.resources_deploy import execute_resources_deploy
from sandbox.staging_deploy import execute_staging_deploy
from ._locks import remote_target_lock, target_lock


@contextmanager
def bound_environment(values: dict[str, str], deploy_id: str = "job"):
    prior = dict(os.environ)
    with tempfile.TemporaryDirectory(prefix=f"deployment-{deploy_id}-") as directory:
        known_hosts = write_job_known_hosts(values, Path(directory) / "known_hosts")
        os.environ.update(values)
        os.environ["FACTORY_DEPLOYMENT_HOST"] = "1"
        os.environ["FACTORY_DEPLOYMENT_KNOWN_HOSTS_FILE"] = str(known_hosts)
        os.environ[CONFIG_KEY] = __import__("json").dumps(values, sort_keys=True)
        try:
            yield
        finally:
            os.environ.clear()
            os.environ.update(prior)


def execute_job(store, kind: str, deploy_id: str, *, config_loader=load_snapshot):
    """Runs under the shared target lock and never adopts a previous claim."""
    record = store.get(kind, deploy_id)
    if record is None:
        raise KeyError(f"Deployment {kind}/{deploy_id} not found")
    values = config_loader(record.config_id)
    with target_lock(kind), bound_environment(values, deploy_id):
        if not record.commit:
            from sandbox.deployments._source import resolve_main
            commit = resolve_main(values)
            record = store.update(kind, deploy_id, commit=commit, commit_short=commit[:7])
        with remote_target_lock(kind, values):
            if kind == "dashboard":
                result = execute_dashboard(deploy_id, store)
                if result and "operator intervention" in (result.error or "").lower():
                    return store.update(
                        kind, deploy_id, recovery_required=True,
                        recovery_command=f"modal-sandbox deployment recover dashboard {deploy_id} --outcome <verified-outcome>",
                    )
                return result
            if kind == "resources":
                return execute_resources_deploy(deploy_id, store, config_fn=lambda: values)
            if kind == "staging":
                return execute_staging_deploy(deploy_id, store, config_fn=lambda: values)
            if kind == "docs":
                if not store.claim(kind, deploy_id, f"pid-{os.getpid()}"):
                    return store.get(kind, deploy_id)
                commit = record.commit
                def clone_pinned(destination, **_kwargs):
                    from sandbox.deployments._source import checkout
                    checkout(Path(destination), commit, values)
                    return commit[:7]
                return execute_docs_deploy(deploy_id, store=store, clone_fn=clone_pinned)
            raise ValueError(f"Unknown deployment kind: {kind}")
