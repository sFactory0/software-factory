"""The credentials map, `.env.example` and docs/reference/credentials.md cannot drift from the code (ADR 0143, ADR 0148)."""

from pathlib import Path
import re

import pytest

from sandbox.bootstrap_config import DEPLOYMENT_KEYS
from sandbox.credentials_map import (
    CREDENTIALS,
    GROUPS,
    NON_CREDENTIAL_DEPLOYMENT_KEYS,
    credential_names,
    render_credentials_map,
)
from sandbox.host_config import REGISTRY
from sandbox.host_key import PinStatus, _doctor

ROOT = Path(__file__).resolve().parents[3]
ENV_EXAMPLE = ROOT / ".env.example"
CREDENTIALS_PAGE = ROOT / "docs" / "reference" / "credentials.md"
START = "<!-- generated:factory-host-credentials - edit the registry, then run python -m sandbox.docgen -->"
END = "<!-- /generated:factory-host-credentials -->"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in credential_names() | DEPLOYMENT_KEYS:
        monkeypatch.delenv(name, raising=False)


def _env_example_names() -> set[str]:
    return set(re.findall(r"(?m)^\s*#?\s*([A-Z][A-Z0-9_]*)=", ENV_EXAMPLE.read_text()))


def _credentials_block() -> str:
    return CREDENTIALS_PAGE.read_text().split(START, 1)[1].split(END, 1)[0]


def test_the_map_has_one_row_per_credential_and_every_group():
    labels = [credential.label for credential in CREDENTIALS]
    assert len(labels) == len(set(labels))
    assert {credential.group for credential in CREDENTIALS} == set(GROUPS)


def test_env_example_lists_every_name_the_map_mentions():
    missing = sorted(credential_names() - _env_example_names())
    assert not missing, f"Add these names to .env.example: {missing}"


def test_env_example_mentions_no_name_outside_the_map():
    extra = sorted(_env_example_names() - credential_names())
    assert not extra, f"Add these names to sandbox/credentials_map.py: {extra}"


def test_credentials_page_mentions_every_credential():
    block = _credentials_block()
    missing = [
        credential.label for credential in CREDENTIALS if credential.label not in block
    ]
    assert not missing, f"docs/reference/credentials.md is missing: {missing}"


def test_credentials_page_is_the_rendered_registry():
    assert render_credentials_map() in CREDENTIALS_PAGE.read_text(), (
        "run: python -m sandbox.docgen"
    )


def test_every_host_configuration_credential_is_mapped():
    names = credential_names()
    for key in REGISTRY.keys:
        if not (key.secret or key.connection):
            continue
        if key.generated:
            continue
        missing = set(key.seed_env) - names
        if key.launch_env:
            missing |= {key.launch_env} - names
        assert not missing, (
            f"Host Configuration key {key.name!r} reads undocumented names: {sorted(missing)}"
        )


def test_every_deployment_key_is_mapped_or_classified_non_credential():
    unclassified = sorted(
        DEPLOYMENT_KEYS - credential_names() - NON_CREDENTIAL_DEPLOYMENT_KEYS
    )
    assert not unclassified, (
        f"Classify these deployment keys in sandbox/credentials_map.py: {unclassified}"
    )


def test_doctor_reports_every_credential_name_without_a_value(capsys):
    code = _doctor.main(
        ["credentials"],
        dotenv={},
        client=None,
        call=lambda *args, **kwargs: None,
        status_fn=lambda host, port: PinStatus("unpinned"),
    )
    text = capsys.readouterr().out
    missing = [
        credential.label for credential in CREDENTIALS if credential.label not in text
    ]
    assert not missing, f"doctor credentials does not report: {missing}"
    assert code == 1  # the required host credentials are unset in a clean environment
    assert "set" in text and "unset" in text


def test_the_status_report_has_one_item_per_credential_in_the_map():
    """The panel and the CLI render one report, so it must name every credential the map declares (ADR 0227)."""
    report = _doctor.build_report(
        0.0,
        dotenv={},
        status_fn=lambda host, port: PinStatus("unpinned"),
        probe=False,
    )
    labels = [row.label for row in report.rows if row.label]
    assert labels == [credential.label for credential in CREDENTIALS]
