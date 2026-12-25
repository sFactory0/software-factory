"""HTTP behavior of the Secrets Store API: auth, names-only listing, reveal and key handling (ADR 0241)."""

from __future__ import annotations

import base64
import time

from fastapi.testclient import TestClient

from secrets_store_api._app import create_app
from secrets_store_api._settings import Settings

REPO_PATH = "/api/repositories/acme/app"


def _activate_key(client: TestClient, headers: dict[str, str]) -> dict:
    generated = client.post("/api/keys/pending", headers=headers)
    assert generated.status_code == 200
    activated = client.post("/api/keys/activate", json={"recipient": generated.json()["recipient"]}, headers=headers)
    assert activated.status_code == 200, activated.text
    return generated.json()


def test_operator_routes_refuse_missing_and_wrong_credentials(client: TestClient, operator_headers) -> None:
    wrong = {"Authorization": "Basic " + base64.b64encode(b"admin:nope").decode("ascii")}
    malformed = {"Authorization": "Basic !!!not-base64!!!"}

    assert client.get("/api/repositories").status_code == 401
    assert client.get("/api/repositories", headers=wrong).status_code == 401
    assert client.get("/api/repositories", headers=malformed).status_code == 401
    assert client.get("/api/repositories", headers=operator_headers).status_code == 200


def test_operator_routes_fail_closed_when_the_login_is_not_configured(tmp_path) -> None:
    settings = Settings(
        database_path=tmp_path / "secrets.db",
        key_path=tmp_path / "age.key",
        operator_username=None,
        operator_password=None,
        bundle_token="token",
    )
    client = TestClient(create_app(settings))

    assert client.get("/api/repositories").status_code == 500


def test_launch_bundle_refuses_wrong_or_missing_token_and_fails_closed_without_one(tmp_path, bundle_headers) -> None:
    unconfigured = Settings(
        database_path=tmp_path / "secrets.db",
        key_path=tmp_path / "age.key",
        operator_username="admin",
        operator_password="pw",
        bundle_token=None,
    )
    client = TestClient(create_app(unconfigured))
    assert client.get("/internal/repositories/acme/app/bundle", headers=bundle_headers).status_code == 500

    configured = TestClient(
        create_app(
            Settings(
                database_path=tmp_path / "other.db",
                key_path=tmp_path / "other.key",
                operator_username="admin",
                operator_password="pw",
                bundle_token="right-token",
            )
        )
    )
    assert configured.get("/internal/repositories/acme/app/bundle").status_code == 401
    assert (
        configured.get("/internal/repositories/acme/app/bundle", headers={"Authorization": "Bearer wrong"}).status_code
        == 401
    )


def test_listing_names_variables_and_reveal_returns_one_value_without_storing_it(client, operator_headers) -> None:
    _activate_key(client, operator_headers)
    put = client.put(
        f"{REPO_PATH}/records/env/default.env",
        json={"content": "TOKEN=very-secret-value\nREGION=eu\n", "expected_revision": None},
        headers=operator_headers,
    )
    assert put.status_code == 200 and put.json() == {"revision": 1}

    listing = client.get(f"{REPO_PATH}/records", headers=operator_headers)
    assert listing.json()["records"][0]["variables"] == ["REGION", "TOKEN"]
    assert "very-secret-value" not in listing.text

    reveal = client.post(
        f"{REPO_PATH}/env/default.env/reveal", json={"name": "TOKEN"}, headers=operator_headers
    )
    assert reveal.status_code == 200
    assert reveal.json() == {"name": "TOKEN", "value": "very-secret-value"}
    assert reveal.headers["cache-control"] == "no-store"

    changes = client.get("/api/changes", headers=operator_headers).text
    assert "reveal" in changes
    assert "very-secret-value" not in changes


def test_stale_write_is_refused_with_the_current_revision(client, operator_headers) -> None:
    _activate_key(client, operator_headers)
    url = f"{REPO_PATH}/records/prompt/review"
    client.put(url, json={"content": "v1", "expected_revision": None}, headers=operator_headers)
    client.put(url, json={"content": "v2", "expected_revision": 1}, headers=operator_headers)

    stale = client.put(url, json={"content": "v3", "expected_revision": 1}, headers=operator_headers)

    assert stale.status_code == 409
    assert stale.json()["current_revision"] == 2


def test_env_records_are_not_shown_whole_but_prompts_and_scripts_are(client, operator_headers) -> None:
    _activate_key(client, operator_headers)
    client.put(f"{REPO_PATH}/records/env/default.env", json={"content": "A=1\n"}, headers=operator_headers)
    client.put(f"{REPO_PATH}/records/prompt/review", json={"content": "Be terse."}, headers=operator_headers)

    assert client.get(f"{REPO_PATH}/records/env/default.env", headers=operator_headers).status_code == 400
    prompt = client.get(f"{REPO_PATH}/records/prompt/review", headers=operator_headers)
    assert prompt.json()["content"] == "Be terse."


def test_generated_key_is_never_cached_and_never_appears_in_later_responses(client, operator_headers) -> None:
    generated = client.post("/api/keys/pending", headers=operator_headers)
    private_key = generated.json()["private_key"]
    assert generated.headers["cache-control"] == "no-store"
    assert private_key.startswith("AGE-SECRET-KEY-")

    responses = [
        client.get("/api/repositories", headers=operator_headers).text,
        client.get("/api/changes", headers=operator_headers).text,
        client.get("/health").text,
    ]
    assert all(private_key not in text for text in responses)


def test_rotation_through_the_api_keeps_every_value_readable(client, operator_headers) -> None:
    _activate_key(client, operator_headers)
    client.put(
        f"{REPO_PATH}/records/env/default.env",
        json={"content": "TOKEN=before-rotation\n"},
        headers=operator_headers,
    )
    fresh = client.post("/api/keys/pending", headers=operator_headers).json()
    assert client.get("/api/backup", headers=operator_headers).status_code == 200

    rotated = client.post("/api/keys/rotate", json={"recipient": fresh["recipient"]}, headers=operator_headers)

    assert rotated.status_code == 200
    assert rotated.json() == {"rotated_records": 1, "recipient": fresh["recipient"]}
    reveal = client.post(f"{REPO_PATH}/env/default.env/reveal", json={"name": "TOKEN"}, headers=operator_headers)
    assert reveal.json()["value"] == "before-rotation"
    reused = client.post("/api/keys/rotate", json={"recipient": fresh["recipient"]}, headers=operator_headers)
    assert reused.status_code == 409, "a confirmed key is consumed by one rotation"


def test_rotation_through_the_api_without_a_backup_is_refused(client, operator_headers) -> None:
    _activate_key(client, operator_headers)
    fresh = client.post("/api/keys/pending", headers=operator_headers).json()

    refused = client.post("/api/keys/rotate", json={"recipient": fresh["recipient"]}, headers=operator_headers)

    assert refused.status_code == 409
    assert "backup" in refused.json()["detail"]


def test_variables_are_set_and_removed_in_place_without_showing_others(client, operator_headers) -> None:
    _activate_key(client, operator_headers)
    url = f"{REPO_PATH}/records/env/default.env"
    client.put(url, json={"content": "# keep me\nTOKEN=old\nREGION=eu\n"}, headers=operator_headers)
    variables = f"{REPO_PATH}/env/default.env/variables"

    set_once = client.put(f"{variables}/TOKEN", json={"value": "new value", "expected_revision": 1}, headers=operator_headers)
    assert set_once.json() == {"revision": 2}
    reveal = client.post(f"{REPO_PATH}/env/default.env/reveal", json={"name": "TOKEN"}, headers=operator_headers)
    assert reveal.json()["value"] == "new value"

    removed = client.delete(f"{variables}/REGION?expected_revision=2", headers=operator_headers)
    assert removed.json() == {"revision": 3}
    names = client.get(f"{REPO_PATH}/records", headers=operator_headers).json()["records"][0]["variables"]
    assert names == ["TOKEN"]
    assert client.delete(f"{variables}/REGION?expected_revision=3", headers=operator_headers).status_code == 404


def test_variable_edit_with_a_stale_revision_is_refused(client, operator_headers) -> None:
    _activate_key(client, operator_headers)
    client.put(f"{REPO_PATH}/records/env/default.env", json={"content": "A=1\n"}, headers=operator_headers)

    stale = client.put(
        f"{REPO_PATH}/env/default.env/variables/A", json={"value": "2", "expected_revision": 9}, headers=operator_headers
    )

    assert stale.status_code == 409 and stale.json()["current_revision"] == 1


def test_backup_grant_downloads_without_the_login_and_only_for_its_path(client, operator_headers, settings) -> None:
    _activate_key(client, operator_headers)
    client.put(f"{REPO_PATH}/records/env/default.env", json={"content": "A=1\n"}, headers=operator_headers)
    grant = client.post("/api/backup-grant", headers=operator_headers).json()["grant"]

    downloaded = client.get(f"/api/backup?grant={grant}")
    assert downloaded.status_code == 200 and "A=1" in downloaded.text
    assert client.get("/api/backup?grant=forged.token").status_code == 401
    assert client.get("/api/backup").status_code == 401

    from secrets_store_api import _grants
    expired = _grants.mint(settings.grant_secret, method="GET", path="/api/backup", now=0)
    assert client.get(f"/api/backup?grant={expired}").status_code == 401
    other_path = _grants.mint(settings.grant_secret, method="GET", path="/api/changes", now=time.time())
    assert client.get(f"/api/backup?grant={other_path}").status_code == 401


def test_backup_is_plain_text_and_not_cached(client, operator_headers) -> None:
    _activate_key(client, operator_headers)
    client.put(f"{REPO_PATH}/records/env/default.env", json={"content": "A=1\n"}, headers=operator_headers)

    backup = client.get("/api/backup", headers=operator_headers)

    assert backup.status_code == 200
    assert backup.headers["content-type"].startswith("text/plain")
    assert backup.headers["cache-control"] == "no-store"
    assert "A=1" in backup.text


def test_health_reports_whether_a_key_is_active_and_its_public_recipient(client, operator_headers) -> None:
    assert client.get("/health").json() == {"status": "ok", "active_key": False, "recipient": None}
    activated = _activate_key(client, operator_headers)
    body = client.get("/health").json()
    assert body == {"status": "ok", "active_key": True, "recipient": activated["recipient"]}
    assert "AGE-SECRET-KEY" not in client.get("/health").text


def test_sandbox_ciphertext_is_stored_as_is_when_it_opens_with_the_active_key(client, operator_headers, bundle_headers) -> None:
    from pyrage import x25519
    from secrets_store_api import _crypto

    activated = _activate_key(client, operator_headers)
    ciphertext = _crypto.encrypt(b"TOKEN=from-a-sandbox\n", activated["recipient"])
    intake = f"/internal/repositories/acme/app/records/env/default.env"

    stored = client.put(
        intake,
        json={"ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"), "expected_revision": None},
        headers=bundle_headers,
    )
    assert stored.status_code == 200 and stored.json() == {"revision": 1}
    reveal = client.post(f"{REPO_PATH}/env/default.env/reveal", json={"name": "TOKEN"}, headers=operator_headers)
    assert reveal.json()["value"] == "from-a-sandbox"
    actions = [entry["action"] for entry in client.get("/api/changes", headers=operator_headers).json()["changes"]]
    assert "sandbox write" in actions

    other = x25519.Identity.generate()
    foreign = _crypto.encrypt(b"X=1\n", str(other.to_public()))
    refused = client.put(
        intake,
        json={"ciphertext_b64": base64.b64encode(foreign).decode("ascii"), "expected_revision": 1},
        headers=bundle_headers,
    )
    assert refused.status_code == 422


def test_sandbox_ciphertext_intake_needs_the_bearer_token_a_revision_and_base64(client, operator_headers, bundle_headers) -> None:
    from secrets_store_api import _crypto

    activated = _activate_key(client, operator_headers)
    ciphertext = base64.b64encode(_crypto.encrypt(b"A=1\n", activated["recipient"])).decode("ascii")
    intake = "/internal/repositories/acme/app/records/env/default.env"

    assert client.put(intake, json={"ciphertext_b64": ciphertext}).status_code == 401
    assert client.put(intake, json={"ciphertext_b64": "not base64!!"}, headers=bundle_headers).status_code == 400
    assert client.put(intake, json={"ciphertext_b64": ciphertext, "expected_revision": None}, headers=bundle_headers).status_code == 200
    stale = client.put(intake, json={"ciphertext_b64": ciphertext, "expected_revision": 5}, headers=bundle_headers)
    assert stale.status_code == 409 and stale.json()["current_revision"] == 1


def test_record_metadata_lists_kinds_names_and_revisions_for_the_factory_backend(client, operator_headers, bundle_headers) -> None:
    activated = _activate_key(client, operator_headers)
    from secrets_store_api import _crypto

    client.put(
        "/internal/repositories/acme/app/records/env/default.env",
        json={"ciphertext_b64": base64.b64encode(_crypto.encrypt(b"A=1\n", activated["recipient"])).decode("ascii")},
        headers=bundle_headers,
    )

    listing = client.get("/internal/repositories/acme/app/records", headers=bundle_headers).json()

    assert listing == {"repository": "acme/app", "records": [{"kind": "env", "name": "default.env", "revision": 1}]}
    assert "A=1" not in client.get("/internal/repositories/acme/app/records", headers=bundle_headers).text
    assert client.get("/internal/repositories/acme/app/records").status_code == 401
