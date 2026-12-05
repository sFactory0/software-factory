"""Registry checks for the declared deploy kinds (ADR 0151, with ADR 0148 decisions 2 and 3)."""

from __future__ import annotations

import dataclasses

import pytest

from sandbox.deployment_host._models import MODELS as HOST_MODELS
from sandbox.deployment_host._server import RECORD_MODELS
from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._kinds import DEPLOY_KINDS, DISPATCH_FAILURE, RPC_OPERATIONS, _validate, kind
from sandbox.deployments._state import DeploymentState, dispatch

# The Modal operation names the deployed state function served before the table existed. Clients still send them.
HISTORICAL_OPERATIONS = {
    "claim_deployment", "create_dashboard_deploy", "get_dashboard_deploy", "get_latest_dashboard_deploy",
    "update_dashboard_deploy", "fail_dispatch",
    "create_docs_deploy", "get_docs_deploy", "get_latest_docs_deploy", "update_docs_deploy", "claim_docs_deployment",
    "create_resources_deploy", "get_resources_deploy", "get_latest_resources_deploy", "update_resources_deploy",
    "claim_resources_deployment", "fail_resources_dispatch",
}


def test_table_names_each_kind_once_and_keeps_the_stored_prefixes():
    assert [k.name for k in DEPLOY_KINDS] == ["dashboard", "docs", "resources"]
    assert {k.name: k.prefix for k in DEPLOY_KINDS} == {"dashboard": "dash", "docs": "docs", "resources": "res"}
    assert {k.name: k.subdir for k in DEPLOY_KINDS} == {
        "dashboard": "dashboard-deploys", "docs": "docs-deploys", "resources": "resources-deploys",
    }


def test_registry_rejects_duplicate_names_prefixes_and_subdirectories():
    dashboard = DEPLOY_KINDS[0]
    with pytest.raises(ValueError, match="unique name"):
        _validate((dashboard, dataclasses.replace(DEPLOY_KINDS[1], name=dashboard.name)))
    with pytest.raises(ValueError, match="unique prefix"):
        _validate((dashboard, dataclasses.replace(DEPLOY_KINDS[1], prefix=dashboard.prefix)))
    with pytest.raises(ValueError, match="unique subdir"):
        _validate((dashboard, dataclasses.replace(DEPLOY_KINDS[1], subdir=dashboard.subdir)))
    with pytest.raises(ValueError, match="operation names collide"):
        _validate((dashboard, dataclasses.replace(DEPLOY_KINDS[1], claim_op=dashboard.claim_op, fail_op=dashboard.fail_op)))


def test_unknown_kind_is_rejected():
    with pytest.raises(ValueError, match="Unknown deploy kind: nope"):
        kind("nope")


def test_wire_operation_names_are_the_historical_names_plus_docs_dispatch_failure():
    assert HISTORICAL_OPERATIONS <= set(RPC_OPERATIONS)
    assert set(RPC_OPERATIONS) - HISTORICAL_OPERATIONS == {"fail_docs_dispatch"}
    assert RPC_OPERATIONS["claim_deployment"] == ("dashboard", "claim")
    assert RPC_OPERATIONS["get_latest_resources_deploy"] == ("resources", "latest")


def test_no_store_keeps_the_per_kind_method_names():
    """ADR 0151 decision 2: no one-line aliases for the old per-kind methods, on either store."""
    removed = HISTORICAL_OPERATIONS | {"fail_docs_dispatch"}
    for store_class in (DeploymentState, DeploymentStore):
        for name in removed:
            assert not hasattr(store_class, name), f"{store_class.__name__}.{name}"


def test_host_store_derives_its_kinds_from_the_table():
    assert set(RECORD_MODELS) == {k.name for k in DEPLOY_KINDS}
    for declared in DEPLOY_KINDS:
        assert RECORD_MODELS[declared.name] is declared.record


@pytest.mark.parametrize("declared", DEPLOY_KINDS, ids=lambda k: k.name)
def test_host_persisted_model_agrees_with_the_record_fields(declared):
    """The host keeps its own pydantic copy of each record so it imports without Modal (ADR 0148 decision 2)."""
    record_fields = set(declared.record.model_fields)
    host_fields = set(HOST_MODELS[declared.name].model_fields)
    assert record_fields <= host_fields, sorted(record_fields - host_fields)


@pytest.mark.parametrize("declared", DEPLOY_KINDS, ids=lambda k: k.name)
def test_every_kind_fails_only_a_queued_unclaimed_record(tmp_path, declared):
    jobs = DeploymentState(root_dir=tmp_path / "state").jobs(declared.name)
    queued = jobs.create()
    assert queued.deploy_id.startswith(declared.prefix + "-")
    failed = jobs.fail_dispatch(queued.deploy_id)
    assert failed.status == "failed"
    assert failed.error == DISPATCH_FAILURE

    claimed = jobs.create()
    assert jobs.claim(claimed.deploy_id, "owner") is True
    unchanged = jobs.fail_dispatch(claimed.deploy_id)
    assert unchanged.status == "queued"
    assert unchanged.error is None


def test_rpc_dispatch_routes_wire_names_through_the_table(tmp_path):
    store = DeploymentState(root_dir=tmp_path / "state")
    record = dispatch(store, "create_docs_deploy", (), {})
    assert record.deploy_id.startswith("docs-")
    assert dispatch(store, "get_docs_deploy", (record.deploy_id,), {}).deploy_id == record.deploy_id
    assert dispatch(store, "update_docs_deploy", (record.deploy_id,), {"status": "ready"}).status == "ready"
    with pytest.raises(ValueError, match="Unsupported deployment operation: create_nothing"):
        dispatch(store, "create_nothing", (), {})


def test_admission_names_still_dispatch(tmp_path):
    store = DeploymentState(root_dir=tmp_path / "state")
    assert dispatch(store, "admission_status", (), {}) == {"owner": None, "active": {}, "claims": {}}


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
