"""create-app resolves a bare repository owner only from GH_ORG_NAME, never the retired GH_ORG alias."""

from unittest.mock import MagicMock, patch

import pytest

from scripts.create_app import _resolve_options, create_parser


def _resolve(env: dict[str, str], gh_org_name: str | None):
    parser = create_parser()
    raw = ["my-cloud-app", "--github"]
    credentials = MagicMock(gh_token="synthetic-token", gh_org_name=gh_org_name)
    with (
        patch("sys.stdin.isatty", return_value=False),
        patch("sandbox.config.resolve_factory_credentials", return_value=credentials),
        patch("scripts.create_app._has_git_authorship", return_value=True),
        patch.dict("os.environ", env, clear=False),
    ):
        return _resolve_options(parser.parse_args(raw), raw)


def test_bare_repository_owner_rejects_the_retired_gh_org_alias():
    with pytest.raises(ValueError, match="GitHub repository owner is required"):
        _resolve({"GH_ORG": "legacy-org", "GH_ORG_NAME": "", "GH_TOKEN": "synthetic-token"}, None)


@pytest.mark.parametrize(("env", "credentials_org"), [
    ({"GH_ORG": "legacy-org", "GH_ORG_NAME": "acme", "GH_TOKEN": "synthetic-token"}, None),
    ({"GH_ORG": "legacy-org", "GH_ORG_NAME": "", "GH_TOKEN": "synthetic-token"}, "acme"),
])
def test_bare_repository_owner_accepts_gh_org_name_or_saved_credentials(env, credentials_org):
    req, cloud = _resolve(env, credentials_org)
    assert req.project_name == "my-cloud-app"
    assert cloud.github is True
