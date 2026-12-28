"""Resource Plane values cannot be pushed to a non-staging vault file."""

from pathlib import Path
import tempfile
from unittest.mock import patch

from scripts.push_repo_env import push_repo_env
import pytest

pytestmark = pytest.mark.slow_sandbox


def run_push(text: str, destination: str = "default.env"):
    temp = tempfile.TemporaryDirectory()
    root = Path(temp.name)
    source = root / ".env"
    source.write_text(text)
    with patch("scripts.push_repo_env.read_project_record", return_value=None) as fetch, \
         patch("scripts.push_repo_env.write_project_record") as commit, \
         patch("scripts.push_repo_env.run_sops_encrypt") as encrypt, \
         patch.dict("os.environ", {"RESOURCE_PLANE_DOMAIN": "resources.example.test"}):
        result = push_repo_env(
            repo_dir=root, env_file=source, dest_name=destination,
            repo_name="my-app", org_name="sFactory0", gh_token="fake-token", recipient="age1test",
        )
    return result, fetch, commit, encrypt, temp


def test_resource_plane_database_value_is_refused_without_leaking_value_or_writing():
    secret_url = "postgresql://user:private@resources.example.test:54320/app"
    result, fetch, commit, encrypt, temp = run_push(f"DATABASE_URL={secret_url}\n")
    try:
        assert not result.success
        assert "DATABASE_URL" in result.message
        assert "default.env" in result.message
        assert secret_url not in result.message
        assert not fetch.called or fetch.call_count == 1
        commit.assert_not_called()
        encrypt.assert_not_called()
    finally:
        temp.cleanup()


def test_unmapped_root_dotenv_is_guarded_before_its_default_env_push():
    temp = tempfile.TemporaryDirectory()
    root = Path(temp.name)
    (root / ".env").write_text("DATABASE_URL=postgresql://u:p@resources.example.test:54320/app\n")
    with patch("scripts.push_repo_env.read_project_record", return_value=None), \
         patch("scripts.push_repo_env.write_project_record") as commit, \
         patch("scripts.push_repo_env.run_sops_encrypt") as encrypt, \
         patch.dict("os.environ", {"RESOURCE_PLANE_DOMAIN": "resources.example.test"}):
        result = push_repo_env(repo_dir=root, repo_name="my-app", org_name="sFactory0", gh_token="fake-token", recipient="age1test")
    try:
        assert not result.success
        assert "DATABASE_URL" in result.message and "default.env" in result.message
        commit.assert_not_called()
        encrypt.assert_not_called()
    finally:
        temp.cleanup()


def test_external_database_value_is_accepted():
    result, fetch, commit, encrypt, temp = run_push("DATABASE_URL=postgresql://user:private@external.example.test:5432/app\n")
    try:
        assert result.success
        encrypt.assert_called_once()
        assert commit.called
    finally:
        temp.cleanup()


def test_database_url_marker_is_refused_even_when_host_differs():
    secret_url = "postgresql://user:private@db.example.net:5432/app?sslmode=verify-full&sslrootcert=ca.crt"
    result, _, commit, encrypt, temp = run_push(f"DATABASE_URL={secret_url}\n")
    try:
        assert not result.success
        assert "DATABASE_URL" in result.message
        assert "default.env" in result.message
        assert secret_url not in result.message
        commit.assert_not_called()
        encrypt.assert_not_called()
    finally:
        temp.cleanup()


def test_database_url_query_marker_is_parsed_as_a_parameter():
    from sandbox.staging_env import has_resource_plane_database_url_marker

    assert has_resource_plane_database_url_marker(
        "postgresql://db.example.net/app?sslmode=verify-full&sslrootcert=ca.crt"
    )
    assert not has_resource_plane_database_url_marker(
        "postgresql://db.example.net/app?note=sslrootcert=ca.crt"
    )
    assert not has_resource_plane_database_url_marker(
        "postgresql://db.example.net/app?sslrootcert=ca.crt.pem"
    )


def test_resource_plane_s3_endpoint_is_refused():
    endpoint = "https://resources.example.test:8333"
    result, _, commit, encrypt, temp = run_push(f"AWS_ENDPOINT_URL_S3={endpoint}\n")
    try:
        assert not result.success
        assert "AWS_ENDPOINT_URL_S3" in result.message
        assert "default.env" in result.message
        assert endpoint not in result.message
        commit.assert_not_called()
        encrypt.assert_not_called()
    finally:
        temp.cleanup()
