"""``deployment status`` prints the control block and recent jobs; ``--all`` keeps the full history (issue #840)."""

import json
import subprocess

from sandbox.deployment_cli._cli import main
from sandbox.deployment_cli._operator import STATUS_RECENT_JOBS, _status_report


class _Record:
    def __init__(self, deploy_id, *, logs, recovery=False):
        self._data = {"deploy_id": deploy_id, "logs": list(logs), "recovery_required": recovery}

    def model_dump(self):
        return dict(self._data)


def _records(count, *, recovery_ids=()):
    return [
        _Record(f"job-{i}", logs=[f"line {i}-{n}" for n in range(3)], recovery=f"job-{i}" in recovery_ids)
        for i in range(count)
    ]


def test_summary_keeps_control_and_recent_jobs_without_their_logs():
    report = _status_report({"active_config": "c1"}, _records(12, recovery_ids={"job-2"}), full=False)
    assert report["control"] == {"active_config": "c1"}
    assert report["jobs_total"] == 12
    assert [job["deploy_id"] for job in report["jobs"]] == [f"job-{i}" for i in range(12 - STATUS_RECENT_JOBS, 12)]
    assert all("logs" not in job and job["log_lines"] == 3 for job in report["jobs"])
    assert [job["deploy_id"] for job in report["recovery_required"]] == ["job-2"]
    assert "logs" not in report["recovery_required"][0]
    assert report["full_history"] == "modal-sandbox deployment status --all"


def test_full_report_keeps_every_job_with_its_logs():
    report = _status_report({}, _records(12), full=True)
    assert len(report["jobs"]) == 12
    assert report["jobs"][0]["logs"] == ["line 0-0", "line 0-1", "line 0-2"]
    assert "jobs_total" not in report


def test_summary_is_far_smaller_than_the_full_history():
    records = _records(109)
    summary = json.dumps(_status_report({}, records, full=False))
    full = json.dumps(_status_report({}, records, full=True))
    assert len(summary) * 10 < len(full)


def _pinned_ssh(monkeypatch, tmp_path, pinned_factory_host):
    key = tmp_path / "vps_key"
    key.write_text("not-a-real-key\n")
    key.chmod(0o600)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_HOST", "0")
    monkeypatch.setenv("FACTORY_DEPLOYMENT_REMOTE_LOCK", "")
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    return key, seen


def test_remote_status_asks_for_the_summary_by_default(monkeypatch, tmp_path, pinned_factory_host):
    key, seen = _pinned_ssh(monkeypatch, tmp_path, pinned_factory_host)
    assert main(["--host", "factory.example", "--key", str(key), "status"]) == 0
    assert " status" in " ".join(seen[0]) and " --all" not in " ".join(seen[0])


def test_remote_status_passes_all_through(monkeypatch, tmp_path, pinned_factory_host):
    key, seen = _pinned_ssh(monkeypatch, tmp_path, pinned_factory_host)
    assert main(["--host", "factory.example", "--key", str(key), "status", "--all"]) == 0
    assert "status --all" in " ".join(seen[0])
