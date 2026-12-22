"""The Factory Database browser's credential policy: names, text shapes, JSON and credential records (ADR 0229, ADR 0130)."""

from __future__ import annotations

import unittest

from sandbox.drive_backup._state import DriveBackupRecord
from sandbox.factory_database import is_credential_name, mask_json, mask_singleton, mask_text
from sandbox.factory_database._policy import MASK, SECRET_RECORDS
from sandbox.host_config._registry import REGISTRY
from sandbox.host_config._state import CREDENTIALS_RECORD, SETTINGS_RECORD, record_name


class CredentialNameTests(unittest.TestCase):
    def test_credential_names_are_masked(self):
        names = (
            "token", "gh_token", "access_token", "refresh_token", "tunnel_token", "token_id", "lease_token",
            "client_secret", "webhook_secret", "credentials", "password", "WEB_UI_PASSWORD", "api_key",
            "OPENCODE_GO_API_KEY", "app_private_key", "age_private_key", "AGE_KEY", "digest", "token_hash",
            "cookie", "authorization", "session", "device_code", "approval_code", "oauth_state",
            "refresh_token_encrypted", "accessToken", "apiKey",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertTrue(is_credential_name(name))

    def test_ordinary_names_and_display_hints_are_not_masked(self):
        names = (
            "tokens_used", "input_tokens", "total_tokens", "token_expires_at", "account_hint", "key_hint",
            "status_code", "name", "app_id", "installation_id", "client_id", "public_key", "updated_at",
            "refreshed_at", "key", "timezone", "private",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertFalse(is_credential_name(name))


class TextShapeTests(unittest.TestCase):
    def test_credential_shaped_substrings_are_replaced_and_their_context_kept(self):
        self.assertEqual(
            mask_text("clone with ghp_abcdefghijklmnopqrstuvwxyz0123 then retry"),
            f"clone with {MASK} then retry",
        )
        self.assertEqual(mask_text("key sk-ant-api03-abcdefghijklmnopqrstu"), f"key {MASK}")
        self.assertEqual(mask_text("aws AKIAIOSFODNN7EXAMPLE"), f"aws {MASK}")
        self.assertEqual(mask_text("slack xoxb-1234567890-abcdefghij"), f"slack {MASK}")
        self.assertEqual(mask_text("Authorization: Bearer abcdef1234567890xyz"), f"Authorization: {MASK}")

    def test_private_key_blocks_and_modal_tokens_are_replaced(self):
        pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(mask_text(pem), MASK)
        self.assertEqual(mask_text("token ak-abcdefghijklmnopqrstuvwx"), f"token {MASK}")

    def test_ordinary_text_is_unchanged(self):
        text = "Launch task-description for ask-about-desk, as-soon-as-possible, sha 9f2c41a"
        self.assertEqual(mask_text(text), text)


class JsonMaskTests(unittest.TestCase):
    def test_credential_keys_mask_their_whole_subtree(self):
        value = {
            "name": "release",
            "credentials": {"access_token": "plain", "scope": ["read"]},
            "launch": {"env": {"GH_TOKEN": "plain-token"}, "note": "uses ghp_abcdefghijklmnopqrstuvwxyz0123"},
            "usage": {"input_tokens": 120},
            "items": [{"api_key": "abc"}, None],
            "account_hint": "...abcd",
        }
        self.assertEqual(
            mask_json(value),
            {
                "name": "release",
                "credentials": MASK,
                "launch": {"env": {"GH_TOKEN": MASK}, "note": f"uses {MASK}"},
                "usage": {"input_tokens": 120},
                "items": [{"api_key": MASK}, None],
                "account_hint": "...abcd",
            },
        )


class CredentialRecordTests(unittest.TestCase):
    def test_a_credential_record_keeps_its_structure_and_masks_every_leaf(self):
        record = {"seeded": ["gh_token"], "entries": {"timezone": {"value": "UTC"}, "x": {"value": None}}}
        self.assertEqual(
            mask_singleton("host_credentials", record),
            {"seeded": [MASK], "entries": {"timezone": {"value": MASK}, "x": {"value": None}}},
        )

    def test_an_ordinary_record_keeps_its_values_and_masks_only_credential_entries(self):
        record = {"entries": {"timezone": {"value": "UTC"}, "gh_token": {"value": "plain"}}}
        self.assertEqual(
            mask_singleton("host_settings", record),
            {"entries": {"timezone": {"value": "UTC"}, "gh_token": MASK}},
        )


class RegistryCoverageTests(unittest.TestCase):
    def test_every_secret_host_configuration_key_is_stored_in_the_masked_credential_record(self):
        self.assertIn(CREDENTIALS_RECORD, SECRET_RECORDS)
        for key in REGISTRY.credentials():
            with self.subTest(key=key.name):
                self.assertEqual(record_name(key), CREDENTIALS_RECORD)

    def test_settings_are_never_stored_in_the_credential_record(self):
        for key in REGISTRY.settings():
            with self.subTest(key=key.name):
                self.assertEqual(record_name(key), SETTINGS_RECORD)

    def test_drive_backup_secret_fields_are_masked_and_public_fields_are_not(self):
        secret_fields = {
            "client_secret_encrypted",
            "refresh_token_encrypted",
            "passphrase_encrypted",
            "oauth_state",
            "oauth_verifier_encrypted",
        }
        for field in DriveBackupRecord.model_fields:
            with self.subTest(field=field):
                self.assertEqual(is_credential_name(field), field in secret_fields)


if __name__ == "__main__":
    unittest.main()
