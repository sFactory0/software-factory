"""Registry checks for the declared deploy kinds (ADR 0151, with ADR 0148 decisions 2 and 3)."""

from __future__ import annotations

import dataclasses

import pytest

from sandbox.deployment_host._models import MODELS as HOST_MODELS
from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._kinds import DEPLOY_KINDS, DISPATCH_FAILURE, _validate, kind


def test_table_names_each_kind_once_and_keeps_the_stored_prefixes():
    assert [k.name for k in DEPLOY_KINDS] == ["dashboard", "docs", "resources", "staging"]
    assert {k.name: k.prefix for k in DEPLOY_KINDS} == {
        "dashboard": "dash", "docs": "docs", "resources": "res", "staging": "stg",
    }


def test_registry_rejects_duplicate_names_and_prefixes():
    dashboard = DEPLOY_KINDS[0]
    with pytest.raises(ValueError, match="unique name"):
        _validate((dashboard, dataclasses.replace(DEPLOY_KINDS[1], name=dashboard.name)))
    with pytest.raises(ValueError, match="unique prefix"):
        _validate((dashboard, dataclasses.replace(DEPLOY_KINDS[1], prefix=dashboard.prefix)))


def test_unknown_kind_is_rejected():
    with pytest.raises(ValueError, match="Unknown deploy kind: nope"):
        kind("nope")


@pytest.mark.parametrize("declared", DEPLOY_KINDS, ids=lambda k: k.name)
def test_host_persisted_model_agrees_with_the_record_fields(declared):
    """The host keeps its own pydantic copy of each record so it imports without Modal (ADR 0148 decision 2)."""
    record_fields = set(declared.record.model_fields)
    host_fields = set(HOST_MODELS[declared.name].model_fields)
    assert record_fields <= host_fields, sorted(record_fields - host_fields)


def test_host_store_jobs_fail_dispatch_only_fails_unclaimed_queued_jobs(tmp_path):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    store.set_enabled(True)
    jobs = store.jobs("docs")
    queued = jobs.create()
    failed = jobs.fail_dispatch(queued.deploy_id)
    assert failed.status == "failed"
    assert failed.error == DISPATCH_FAILURE

    resources = store.jobs("resources")
    claimed = store.enqueue("resources")
    assert resources.claim(claimed.deploy_id, "worker") is True
    assert resources.fail_dispatch(claimed.deploy_id).status == "cloning"
