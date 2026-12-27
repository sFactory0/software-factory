from sandbox.environment_records import inside_sandbox


def test_inside_sandbox_reads_only_sandbox_name(monkeypatch):
    monkeypatch.delenv("SANDBOX_NAME", raising=False)
    assert inside_sandbox() is False
    assert inside_sandbox({"SANDBOX_NAME": "sb"}) is True
