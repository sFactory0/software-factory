"""Restart reconstruction and execution-time resume verification."""
from __future__ import annotations

from sandbox.automations._bundle import BundleError, load_artifact
from sandbox.automations._recovery import (
    inspect_host_recovery,
    recorded_base,
    resume_unavailable_message,
)


def verify_resume_source(runner, run):
    source = runner.store.get_run(run.resume_of)
    if source is None:
        source = run
    return inspect_host_recovery(
        runner.factory_store.root_dir,
        source,
        sandbox_checker=getattr(runner, "sandbox_verifier", None),
    )


def restart_checkout(runner, task, github, container, run):
    """Rebuild from the validated host bundle if present, otherwise the recorded base."""
    candidates: list[str] = []
    for value in (getattr(run, "restart_of", None), getattr(run, "publication_id", None)):
        if value and value != run.id and value not in candidates:
            candidates.append(value)
    artifact = None
    original = None
    for candidate in candidates:
        target = runner.store.get_run(candidate)
        if target is None:
            continue
        if original is None:
            original = target
        found = load_artifact(
            runner.factory_store.root_dir,
            candidate,
            target,
            target.base_commit or run.base_commit,
        )
        if found is not None:
            artifact, original = found, target
            break
    base = (
        run.base_commit
        or (original.base_commit if original is not None else None)
        or (artifact.base_commit if artifact is not None else None)
        or recorded_base(
            runner.factory_store.root_dir,
            getattr(run, "restart_of", None) or run.id,
        )
    )
    if not base:
        raise BundleError(
            "Restart cannot rebuild the checkout: the recorded base commit is unavailable"
        )
    if (getattr(run, "execution_location", "host") or "host") != "host":
        restorer = getattr(runner, "sandbox_checkout_restorer", None)
        if not callable(restorer):
            raise BundleError(
                "Sandbox execution location cannot rebuild a checkout on this host; "
                "use a configured sandbox runtime or select Factory Host"
            )
        return restorer(task, container, run, base, artifact)
    head, source = github.restart_checkout(
        task,
        container.workspace,
        base_commit=base,
        branch=runner._branch(run),
        artifact=artifact,
    )
    updates = {
        "base_commit": base,
        "checkout_survived": True,
        "conversation_survived": False,
        "artifact_path": str(artifact.path) if artifact is not None else run.artifact_path,
        "artifact_head": artifact.head_commit if artifact is not None else run.artifact_head,
    }
    return base, updates, source, head


__all__ = ["verify_resume_source", "restart_checkout", "resume_unavailable_message"]
