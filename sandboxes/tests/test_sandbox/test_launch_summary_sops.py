"""The launch summary states where the SOPS age key is delivered, not that a key file exists (ADR 0208 decision 1)."""

import io
from contextlib import redirect_stdout

from sandbox.formatting import print_access_info


def test_the_sops_line_says_the_key_is_delivered_only_to_factory_repository_sandboxes():
    captured = io.StringIO()
    with redirect_stdout(captured):
        print_access_info(app_name="sops-test", sandbox_name="sops-test-sandbox", sops_enabled=True)

    output = captured.getvalue()
    assert "SOPS:     Enabled (the age key is delivered only to factory-repository sandboxes)" in output
    assert "keys.txt" not in output
