"""The launch summary states where the SOPS age key is delivered, not that a key file exists (ADR 0208 decision 1)."""

import io
from contextlib import redirect_stdout

from sandbox.formatting import print_access_info


def test_the_sops_line_says_the_key_is_delivered_only_to_admin_sandboxes():
    captured = io.StringIO()
    with redirect_stdout(captured):
        print_access_info(app_name="sops-test", sandbox_name="sops-test-sandbox", sops_enabled=True)

    output = captured.getvalue()
    assert "SOPS:     Enabled (the age key is delivered only to Admin Sandboxes)" in output
    assert "keys.txt" not in output


def test_launch_summary_reports_attached_sign_ins_and_staging_without_retired_slots():
    captured = io.StringIO()
    with redirect_stdout(captured):
        print_access_info(
            app_name="app", sandbox_name="app-1", t3_port=3775, cloudflare_enabled=False,
            sign_ins=[
                {"provider": "codex", "sign_in_id": "si-1", "name": "Sign-in 1", "reason": None,
                 "account_id": "a-1", "account_name": "Work", "primary": True, "instance_id": "codex"},
                {"provider": "claude", "sign_in_id": None, "name": None, "reason": "none_configured",
                 "account_id": None, "account_name": None, "primary": False, "instance_id": None},
            ],
        )

    output = captured.getvalue()
    assert "Codex Sign-in: Work · Sign-in 1 (staged)" in output
    assert "Claude Sign-in: none (none_configured)" in output
    assert "profile:" not in output.lower()
    assert "manual sign-in" not in output


def test_launch_summary_names_an_unattached_sign_in_without_claiming_manual_sign_in():
    captured = io.StringIO()
    with redirect_stdout(captured):
        print_access_info(
            app_name="app", sandbox_name="app-1", t3_port=3775, cloudflare_enabled=False,
            sign_ins=[{"provider": "claude", "sign_in_id": None, "name": None, "reason": None,
                       "account_id": None, "account_name": None, "primary": False, "instance_id": None}],
        )

    output = captured.getvalue()
    assert "Claude Sign-in: none (not attached)" in output
    assert "manual sign-in" not in output
