"""``projects provision``: idempotent, conditional, conservative, and silent about values."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sandbox.config_store import CentralConfigStore
from sandbox.projects import ProjectManifestStore
from sandbox.projects import _provision
from sandbox.projects._cli import main as projects_main
from sandbox.projects._provision import (
    ProvisionError,
    bucket_name_for,
    database_name_for,
    provision_project,
)
from sandbox.staging_env import StagingEnvError, staging_env_path

from .conftest import OWNER, REPO, fake_decrypt

DB_PASSWORD = "SENTINEL-db-password-aaaa1111"
S3_SECRET = "SENTINEL-s3-secret-bbbb2222"
ADMIN_TOKEN = "SENTINEL-admin-token-cccc3333"
GH_TOKEN = "SENTINEL-gh-token-dddd4444"
SECRETS = (DB_PASSWORD, S3_SECRET, ADMIN_TOKEN, GH_TOKEN)
PATH = staging_env_path(REPO)


class FakeResourcePlane:
    """Stands in for the Resource Plane: remembers what exists, so a second call reports it as existing."""

    admin_token = ADMIN_TOKEN

    def __init__(self):
        self.calls: list[tuple] = []
        self.databases: set[str] = set()
        self.buckets: set[str] = set()
        self.db_password = DB_PASSWORD
        self.fail_with: Exception | None = None

    def ensure_project(self, name):
        self.calls.append(("project", name))
        return {"id": "p-1", "name": name}

    def create_db(self, *, database_name, project_name, db_host_client):
        self.calls.append(("database", database_name, project_name))
        if self.fail_with:
            raise self.fail_with
        existed = database_name in self.databases
        self.databases.add(database_name)
        return SimpleNamespace(
            name=database_name,
            password=self.db_password,
            already_existed=existed,
            connection_string=f"postgresql://app:{self.db_password}@db.example.test:54320/{database_name}"
            "?sslmode=verify-full&sslrootcert=/home/operator/.config/resource-plane/ca.crt",
        )

    def create_s3(self, *, bucket_name, project_name, db_host_client):
        self.calls.append(("bucket", bucket_name, project_name))
        existed = bucket_name in self.buckets
        self.buckets.add(bucket_name)
        return SimpleNamespace(
            bucket_name=bucket_name,
            already_existed=existed,
            access_key_id="AKIAFAKE",
            secret_access_key=S3_SECRET,
            endpoint="https://s3.example.test",
            region="us-east-1",
        )

    @property
    def resource_calls(self):
        return [c for c in self.calls if c[0] != "project"]


@pytest.fixture
def plane():
    return FakeResourcePlane()


@pytest.fixture
def connected(github):
    ProjectManifestStore(CentralConfigStore(OWNER, "token")).register(REPO)
    github.writes.clear()
    return github


def run(plane, features, **kw):
    kw.setdefault("signup_emails", ())
    return provision_project(
        REPO,
        features,
        owner=OWNER,
        token=GH_TOKEN,
        client=plane,
        create_db=plane.create_db,
        create_s3=plane.create_s3,
        **kw,
    )


def staged(github):
    return {k: v for k, v in (line.split("=", 1) for line in github.plaintext(PATH).splitlines())}


def test_database_and_object_storage_write_adr_0139_variables_with_one_create_only_write(connected, plane):
    report = run(plane, ["object-storage", "database"])
    assert [(r.kind, r.name, r.created) for r in report.resources] == [
        ("database", "my_app", True),
        ("bucket", "my-app", True),
    ]
    assert plane.calls[0] == ("project", REPO)
    assert plane.resource_calls == [
        ("database", "my_app", REPO),
        ("bucket", "my-app", REPO),
    ]
    values = staged(connected)
    assert sorted(values) == sorted(
        [
            "DATABASE_URL",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AWS_ENDPOINT_URL_S3",
            "AWS_REGION",
            "S3_BUCKET_NAME",
        ]
    )
    assert values["S3_BUCKET_NAME"] == "my-app" and values["AWS_REGION"] == "us-east-1"
    # The operator's machine path is not recorded; the Resource Plane's own relative form is.
    assert values["DATABASE_URL"].endswith("/my_app?sslmode=verify-full&sslrootcert=ca.crt")
    assert connected.writes == [(PATH, connected.files[PATH][0], None)]


def test_missing_staging_key_stops_provision_before_resource_creation(connected, plane, monkeypatch):
    monkeypatch.delenv("STAGING_AGE_PRIVATE_KEY", raising=False)
    with pytest.raises(StagingEnvError, match="staging_age_private_key.*STAGING_AGE_PRIVATE_KEY"):
        run(plane, ["database"])
    assert plane.calls == [] and connected.writes == []


def test_credentials_are_encrypted_at_rest_and_never_printed(connected, plane, capsys):
    assert projects_main_provision(plane) == 0
    out = capsys.readouterr()
    for secret in SECRETS:
        assert secret not in out.out + out.err and secret not in connected.text(PATH)
    assert "DATABASE_URL" in out.out and "postgresql://" not in out.out


def projects_main_provision(plane, *extra, features=("database", "object-storage")):
    from sandbox.projects import _adopt_cli, _cli as projects_cli

    parser = projects_cli.create_parser()
    preview_argv = ["preview", REPO]
    for feature in features:
        preview_argv.extend(["--feature", feature])
    preview_args = parser.parse_args([*preview_argv, *extra])
    _, _, sha, _ = _adopt_cli._local_preview(REPO, _adopt_cli._payload(preview_args), OWNER)
    return projects_main(["provision", REPO, *features, *extra, "--confirm", sha])


@pytest.fixture(autouse=True)
def host_project_records(monkeypatch, tmp_path):
    from sandbox.factory_db import FactoryDatabase
    from sandbox.projects._record_store import ProjectRecordStore

    records = ProjectRecordStore(FactoryDatabase(tmp_path.parent / f"{tmp_path.name}-project-records.db"))
    ProjectManifestStore(records).register(REPO)
    monkeypatch.setattr("sandbox.projects._provision_cli.open_project_record_store", lambda: records)
    monkeypatch.setattr("sandbox.projects._adopt_cli.open_project_record_store", lambda: records)
    return records


@pytest.fixture(autouse=True)
def cli_environment(monkeypatch, plane):
    monkeypatch.setenv("GH_TOKEN", GH_TOKEN)
    monkeypatch.setenv("GH_ORG_NAME", OWNER)
    monkeypatch.setattr(
        "sandbox.projects._cli.resolve_factory_credentials",
        lambda **kw: SimpleNamespace(gh_token=GH_TOKEN, gh_org_name=OWNER),
    )
    monkeypatch.setattr(_provision, "DbHostClient", lambda: plane)
    monkeypatch.setattr(_provision, "create_database_connection", plane.create_db)
    monkeypatch.setattr(_provision, "create_s3_bucket", plane.create_s3)


def test_second_run_reports_existing_resources_and_writes_nothing(connected, plane, capsys):
    run(plane, ["database", "object-storage"])
    before, writes = dict(connected.files), len(connected.writes)
    report = run(plane, ["database", "object-storage"])
    assert [r.created for r in report.resources] == [False, False]
    assert not report.merge.changed and not report.wrote_staging_env
    assert connected.files == before and len(connected.writes) == writes


def test_second_run_through_the_command_line_says_so(connected, plane, capsys):
    assert projects_main_provision(plane) == 0
    capsys.readouterr()
    assert projects_main_provision(plane) == 0
    out = capsys.readouterr().out
    assert "already existed" in out and "nothing written" in out


def test_existing_values_are_unchanged_even_when_the_resource_plane_returns_different_ones(connected, plane):
    run(plane, ["database"])
    original = staged(connected)["DATABASE_URL"]
    plane.db_password = "SENTINEL-rotated-password-9999"
    report = run(plane, ["database"])
    assert report.merge.kept == ("DATABASE_URL",) and not report.wrote_staging_env
    assert staged(connected)["DATABASE_URL"] == original


def test_overwrite_replaces_with_a_write_conditional_on_the_version_read(connected, plane):
    run(plane, ["database"])
    version = connected.files[PATH][1]
    plane.db_password = "SENTINEL-rotated-password-9999"
    report = run(plane, ["database"], overwrite=True)
    assert report.merge.replaced == ("DATABASE_URL",)
    assert connected.writes[-1][2] == version and "rotated-password" in staged(connected)["DATABASE_URL"]


def test_values_the_operator_added_survive_every_run(connected, plane):
    connected.seed(PATH, "OPERATOR_KEY=keep-me\n")
    run(plane, ["database"], overwrite=True)
    assert staged(connected)["OPERATOR_KEY"] == "keep-me" and "DATABASE_URL" in staged(connected)


def test_a_competing_writer_is_never_overwritten(connected, plane):
    connected.on_write = lambda gh: gh.seed(PATH, "THEIRS=1\n")
    with pytest.raises(ProvisionError, match="changed while"):
        run(plane, ["database"])
    assert connected.plaintext(PATH) == "THEIRS=1\n"


def test_everything_provisioned_is_visible_after_a_failed_write_is_retried(connected, plane):
    connected.on_write = lambda gh: gh.seed(PATH, "THEIRS=1\n")
    with pytest.raises(ProvisionError, match="safe"):
        run(plane, ["database"])
    run(plane, ["database"])
    assert staged(connected)["THEIRS"] == "1" and "DATABASE_URL" in staged(connected)


def test_auth_is_open_by_default_without_a_signup_email(connected, plane):
    run(plane, ["database", "auth"])
    values = staged(connected)
    assert values["SIGNUP_OPEN"] == "true"
    assert values["SIGNUP_ALLOWLIST"] == ""
    assert len(values["BETTER_AUTH_SECRET"]) >= 32


def test_no_signup_open_writes_false_and_keeps_the_allowlist(connected, plane):
    run(plane, ["database", "auth"], signup_emails=["a@b.test"], signup_open=False)
    values = staged(connected)
    assert values["SIGNUP_OPEN"] == "false"
    assert values["SIGNUP_ALLOWLIST"] == "a@b.test"


def test_existing_signup_mode_is_preserved_unless_explicitly_changed(connected, plane):
    run(plane, ["database", "auth"], signup_emails=["a@b.test"], signup_open=False)
    run(plane, ["auth"], signup_emails=["a@b.test"])
    assert staged(connected)["SIGNUP_OPEN"] == "false"
    run(plane, ["auth"], signup_emails=["a@b.test"], signup_open=True)
    assert staged(connected)["SIGNUP_OPEN"] == "true"


def test_cli_no_signup_open_writes_false(connected, plane):
    assert (
        projects_main_provision(
            plane,
            "--no-signup-open",
            "--signup-email",
            "a@b.test",
            features=("database", "auth"),
        )
        == 0
    )
    assert staged(connected)["SIGNUP_OPEN"] == "false"


@pytest.mark.parametrize(
    "emails",
    [
        ["not-an-email"],
        ["a@b.test,c@d.test"],
        ["a@b.test", "bad address@x.test"],
        ["", "a@b.test"],
        ["a@b"],
    ],
)
def test_invalid_signup_emails_refuse_the_whole_run(connected, plane, emails):
    with pytest.raises(ProvisionError, match="plain email"):
        run(plane, ["database", "auth"], signup_emails=emails)
    assert plane.calls == [] and connected.writes == []


def test_signup_email_without_auth_is_refused(connected, plane):
    with pytest.raises(ProvisionError, match="only to the auth"):
        run(plane, ["database"], signup_emails=["a@b.test"])
    assert plane.calls == []


def test_auth_writes_a_generated_secret_and_a_normalized_allowlist(connected, plane):
    run(
        plane,
        ["database", "auth"],
        signup_emails=[
            " Owner@Example.test ",
            "second@example.test",
            "owner@example.test",
        ],
    )
    values = staged(connected)
    assert values["SIGNUP_OPEN"] == "true"
    assert values["SIGNUP_ALLOWLIST"] == "owner@example.test,second@example.test"
    assert len(values["BETTER_AUTH_SECRET"]) >= 32 and values["BETTER_AUTH_SECRET"] != "owner@example.test"


def test_auth_secret_is_generated_once_and_survives_reruns(connected, plane):
    run(plane, ["database", "auth"], signup_emails=["a@b.test"])
    first = staged(connected)["BETTER_AUTH_SECRET"]
    report = run(plane, ["database", "auth"], signup_emails=["a@b.test"], overwrite=True)
    assert staged(connected)["BETTER_AUTH_SECRET"] == first and not report.wrote_staging_env


def test_changing_the_allowlist_needs_overwrite_and_never_rotates_the_secret(connected, plane):
    run(plane, ["database", "auth"], signup_emails=["a@b.test"])
    secret = staged(connected)["BETTER_AUTH_SECRET"]
    kept = run(plane, ["auth"], signup_emails=["new@b.test"])
    assert kept.merge.kept == ("SIGNUP_ALLOWLIST",) and staged(connected)["SIGNUP_ALLOWLIST"] == "a@b.test"
    run(plane, ["auth"], signup_emails=["new@b.test"], overwrite=True)
    assert staged(connected)["SIGNUP_ALLOWLIST"] == "new@b.test" and staged(connected)["BETTER_AUTH_SECRET"] == secret


def test_rotating_the_auth_secret_is_its_own_explicit_flag(connected, plane):
    run(plane, ["database", "auth"], signup_emails=["a@b.test"])
    secret = staged(connected)["BETTER_AUTH_SECRET"]
    run(plane, ["auth"], signup_emails=["a@b.test"], rotate_auth_secret=True)
    assert staged(connected)["BETTER_AUTH_SECRET"] != secret


def test_rotate_flag_without_auth_is_refused(connected, plane):
    with pytest.raises(ProvisionError, match="only to the auth"):
        run(plane, ["database"], rotate_auth_secret=True)


def test_auth_needs_a_database_either_now_or_already_staged(connected, plane):
    with pytest.raises(ProvisionError, match="database"):
        run(plane, ["auth"], signup_emails=["a@b.test"])
    assert plane.calls == []
    connected.seed(PATH, "DATABASE_URL=postgresql://existing\n")
    run(plane, ["auth"], signup_emails=["a@b.test"])
    assert plane.resource_calls == [] and staged(connected)["DATABASE_URL"] == "postgresql://existing"


@pytest.mark.parametrize("features", [["styling"], ["web"], ["database", "mobile"], ["nonsense"], []])
def test_features_without_resources_or_unknown_ones_are_refused(connected, plane, features):
    with pytest.raises(ProvisionError, match="provision supports"):
        run(plane, features)
    assert plane.calls == [] and connected.writes == []


def test_a_repository_that_is_not_connected_gets_no_resources(github, plane):
    with pytest.raises(ProvisionError, match="not connected"):
        run(plane, ["database"])
    assert plane.calls == [] and github.writes == []


def test_a_staging_file_that_cannot_be_decrypted_stops_before_any_resource_is_created(connected, plane):
    connected.seed(PATH, f"A=1\n", encrypted=False)
    with pytest.raises(RuntimeError):
        run(plane, ["database"])
    assert plane.calls == []


@pytest.mark.parametrize("repo", ["My-App", "9-app", "my.app", "my app"])
def test_repository_names_that_cannot_be_resources_are_refused(connected, plane, repo):
    with pytest.raises((ProvisionError, ValueError)):
        provision_project(
            repo,
            ["database", "object-storage"],
            owner=OWNER,
            token=GH_TOKEN,
            client=plane,
            create_db=plane.create_db,
            create_s3=plane.create_s3,
        )
    assert plane.calls == []


def test_derived_names():
    assert database_name_for("my-app") == "my_app" and bucket_name_for("my-app") == "my-app"
    with pytest.raises(ProvisionError):
        bucket_name_for("ab")


@pytest.mark.parametrize(
    "leaky",
    [
        RuntimeError(
            f"MCP tool 'create_database' failed: cannot reach postgresql://app:{DB_PASSWORD}@db.example.test, bearer {ADMIN_TOKEN}"
        ),
        RuntimeError(f"push to https://x:{GH_TOKEN}@github.test failed"),
    ],
)
def test_errors_from_the_resource_plane_never_carry_secrets(connected, plane, leaky, capsys):
    plane.fail_with = leaky
    assert projects_main_provision(plane) == 1
    out = capsys.readouterr()
    for secret in SECRETS:
        assert secret not in out.out + out.err
    assert "again" in out.err and connected.writes == []


def test_no_local_env_file_is_ever_created_or_edited(connected, plane, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("OPERATOR=1\n")
    run(plane, ["database", "object-storage"])
    assert [p.name for p in tmp_path.iterdir()] == [".env"] and (tmp_path / ".env").read_text() == "OPERATOR=1\n"


def test_provisioning_never_touches_other_files_in_the_config_store(connected, plane):
    connected.seed(f"env/{REPO}/default.env", "A=1\n")
    snapshot = {k: v for k, v in connected.files.items()}
    run(plane, ["database"])
    assert {k: v for k, v in connected.files.items() if k != PATH} == snapshot


def test_command_line_requires_a_feature_and_reports_usage_errors_without_values(connected, plane, capsys):
    with pytest.raises(SystemExit):
        projects_main(["provision", REPO])
    assert projects_main_provision(plane, features=("database", "auth")) == 0
    output = capsys.readouterr()
    assert "SIGNUP_OPEN" in output.out and "at least one --signup-email" not in output.err
