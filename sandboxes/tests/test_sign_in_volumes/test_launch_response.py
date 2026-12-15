"""The launch response reports one sign_ins entry per Provider, in launch order (spec section 15)."""

from sandbox.core import LaunchResponse

ROW = {"provider": "codex", "sign_in_id": "sign-in-1", "name": "Sign-in 1", "reason": None}


def test_the_response_serialises_sign_ins_and_not_provider_leases():
    response = LaunchResponse(sandbox_id="sb-1", app_name="repo", sandbox_name="box", sign_ins=[ROW])
    body = response.model_dump()
    assert body["sign_ins"] == [ROW]
    assert "provider_leases" not in body


def test_a_response_without_a_launch_has_no_sign_ins():
    assert LaunchResponse(sandbox_id="sb-1", app_name="repo", sandbox_name="box").sign_ins == []


def test_a_launch_reports_one_entry_per_provider_in_launch_order_with_nullable_fields(h, launching):
    sign_in_id = h.sign_in("codex", "a@example.test")
    with launching("sb-1", sign_ins={"codex": "automatic"}) as launch:
        rows = launch.copies.report()
    assert rows == [
        {"provider": "codex", "sign_in_id": sign_in_id, "name": "Sign-in 1", "reason": None},
        {"provider": "claude", "sign_in_id": None, "name": None, "reason": "none_configured"},
        {"provider": "antigravity", "sign_in_id": None, "name": None, "reason": "none_configured"},
        {"provider": "opencode", "sign_in_id": None, "name": None, "reason": "none_configured"},
    ]
    assert all(list(row) == ["provider", "sign_in_id", "name", "reason"] for row in rows)
