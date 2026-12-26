"""Unit tests for Modal multi-profile discovery and client resolution."""

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from sandbox.profiles import (
    _CLIENT_CACHE,
    _CLIENT_PAIR_DIGESTS,
    clear_client_cache,
    get_active_profile_name,
    get_all_clients,
    get_available_profiles,
    get_client_for_profile,
    load_profiles_config,
    parse_modal_tokens_data,
    parse_modal_tokens_env,
)


class TestProfiles(unittest.TestCase):
    def setUp(self):
        # Every test supplies its own identity; never inherit the operator's active profile or credentials.
        env = {k: v for k, v in os.environ.items() if k not in {
            "MODAL_PROFILE", "MODAL_TOKENS", "MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "MODAL_ENVIRONMENT",
        }}
        isolated = patch.dict(os.environ, env, clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)
        clear_client_cache()

    def tearDown(self):
        clear_client_cache()

    def test_load_profiles_config(self):
        with tempfile.TemporaryDirectory() as td:
            toml_path = Path(td) / ".modal.toml"
            toml_path.write_text(
                """
[prof1]
token_id = "ak-111"
token_secret = "as-111"
environment = "main"

[prof2]
token_id = "ak-222"
token_secret = "as-222"
active = true
environment = "dev"

[empty_prof]
foo = "bar"
""",
                encoding="utf-8",
            )

            profiles = load_profiles_config(toml_path)
            self.assertIn("prof1", profiles)
            self.assertIn("prof2", profiles)
            self.assertNotIn("empty_prof", profiles)
            self.assertEqual(profiles["prof1"]["token_id"], "ak-111")
            self.assertEqual(profiles["prof2"]["active"], True)

    def test_get_active_profile_name(self):
        with tempfile.TemporaryDirectory() as td:
            toml_path = Path(td) / ".modal.toml"
            toml_path.write_text(
                """
[alpha]
token_id = "ak-1"
token_secret = "as-1"

[beta]
token_id = "ak-2"
token_secret = "as-2"
active = true
""",
                encoding="utf-8",
            )
            # Should detect active = true
            self.assertEqual(get_active_profile_name(toml_path), "beta")

            # Environment override should take precedence
            with patch.dict(os.environ, {"MODAL_PROFILE": "alpha"}):
                self.assertEqual(get_active_profile_name(toml_path), "alpha")

    def test_get_available_profiles_does_not_leak_secrets(self):
        with tempfile.TemporaryDirectory() as td:
            toml_path = Path(td) / ".modal.toml"
            toml_path.write_text(
                """
[prof_secret]
token_id = "ak-secret"
token_secret = "as-super-secret"
environment = "prod"
active = true
""",
                encoding="utf-8",
            )
            profiles = get_available_profiles(toml_path)
            self.assertEqual(len(profiles), 1)
            prof = profiles[0]
            self.assertEqual(prof["name"], "prof_secret")
            self.assertTrue(prof["active"])
            self.assertEqual(prof["environment"], "prod")
            self.assertNotIn("token_id", prof)
            self.assertNotIn("token_secret", prof)

    @patch("modal.Client.from_credentials")
    def test_get_client_for_profile_with_credentials(self, mock_from_credentials):
        mock_client = MagicMock()
        mock_from_credentials.return_value = mock_client

        with tempfile.TemporaryDirectory() as td:
            toml_path = Path(td) / ".modal.toml"
            toml_path.write_text(
                """
[team_a]
token_id = "ak-team"
token_secret = "as-team"
active = true
""",
                encoding="utf-8",
            )
            client = get_client_for_profile("team_a", toml_path)
            self.assertEqual(client, mock_client)
            mock_from_credentials.assert_called_once_with("ak-team", "as-team")

            # Cache check - should not call from_credentials a second time
            client2 = get_client_for_profile("team_a", toml_path)
            self.assertEqual(client2, mock_client)
            self.assertEqual(mock_from_credentials.call_count, 1)

    @patch("modal.Client.from_credentials")
    def test_get_all_clients(self, mock_from_credentials):
        mock_from_credentials.side_effect = lambda tid, tsec: MagicMock(id=tid)

        with tempfile.TemporaryDirectory() as td:
            toml_path = Path(td) / ".modal.toml"
            toml_path.write_text(
                """
[p1]
token_id = "ak-1"
token_secret = "as-1"

[p2]
token_id = "ak-2"
token_secret = "as-2"
""",
                encoding="utf-8",
            )
            all_clients = get_all_clients(toml_path, use_cache=False)
            self.assertIn("p1", all_clients)
            self.assertIn("p2", all_clients)
            self.assertEqual(mock_from_credentials.call_count, 2)

    def test_parse_modal_tokens_data(self):
        raw = json.dumps([
            {"name": "Work Account", "token_id": "ak-work", "token_secret": "as-work", "environment": "main"},
            {"name": "Personal", "token_id": "ak-pers", "token_secret": "as-pers", "active": True},
            {"name": "Invalid", "token_id": "ak-inv"},  # missing token_secret
            "not a dict",
        ])
        profiles = parse_modal_tokens_data(raw)
        self.assertIn("work-account", profiles)
        self.assertEqual(profiles["work-account"]["token_id"], "ak-work")
        self.assertEqual(profiles["work-account"]["token_secret"], "as-work")
        self.assertEqual(profiles["work-account"]["environment"], "main")

        self.assertIn("personal", profiles)
        self.assertEqual(profiles["personal"]["token_id"], "ak-pers")
        self.assertEqual(profiles["personal"]["active"], True)

        self.assertNotIn("invalid", profiles)
        self.assertEqual(parse_modal_tokens_data(""), {})
        self.assertEqual(parse_modal_tokens_data("invalid json {"), {})
        self.assertEqual(parse_modal_tokens_data({"not": "a list"}), {})

        # Test single-quoted JSON string (e.g. from .env file with shell quotes)
        quoted_raw = f"'{raw}'"
        quoted_profiles = parse_modal_tokens_data(quoted_raw)
        self.assertIn("work-account", quoted_profiles)

        # Test single dict structure
        single_dict_profiles = parse_modal_tokens_data({"name": "solo", "token_id": "ak-solo", "token_secret": "as-solo"})
        self.assertIn("solo", single_dict_profiles)

    def test_load_profiles_config_with_modal_tokens(self):
        tokens_json = json.dumps([
            {"name": "prod", "token_id": "ak-prod", "token_secret": "as-prod"},
            {"name": "dev", "token_id": "ak-dev", "token_secret": "as-dev", "active": True},
        ])
        with patch.dict(os.environ, {"MODAL_TOKENS": tokens_json}):
            profiles = load_profiles_config()
            self.assertIn("prod", profiles)
            self.assertIn("dev", profiles)
            self.assertEqual(profiles["dev"]["active"], True)
            self.assertEqual(get_active_profile_name(), "dev")

            available = get_available_profiles()
            self.assertEqual(len(available), 2)
            names = [p["name"] for p in available]
            self.assertIn("prod", names)
            self.assertIn("dev", names)
            dev_prof = next(p for p in available if p["name"] == "dev")
            self.assertTrue(dev_prof["active"])
            self.assertNotIn("token_id", dev_prof)

    @staticmethod
    def _write_team_file(path, token):
        path.write_text(f'[team]\ntoken_id = "ak-{token}"\ntoken_secret = "as-{token}"\n', encoding="utf-8")

    @patch("modal.Client.from_credentials")
    @patch("modal.Client.from_env")
    def test_a_name_that_later_gains_credentials_gets_its_client(self, mock_from_env, mock_from_credentials):
        environment_client = MagicMock(name="environment")
        credentialed_client = MagicMock(name="credentialed")
        mock_from_env.return_value = environment_client
        mock_from_credentials.return_value = credentialed_client
        with tempfile.TemporaryDirectory() as td:
            toml_path = Path(td) / ".modal.toml"
            toml_path.write_text('[other]\ntoken_id = "ak-other"\ntoken_secret = "as-other"\n', encoding="utf-8")
            self.assertIs(get_client_for_profile("late", toml_path), environment_client)

            toml_path.write_text(
                '[other]\ntoken_id = "ak-other"\ntoken_secret = "as-other"\n\n'
                '[late]\ntoken_id = "ak-late"\ntoken_secret = "as-late"\n',
                encoding="utf-8",
            )
            self.assertIs(get_client_for_profile("late", toml_path), credentialed_client)
        mock_from_credentials.assert_called_once_with("ak-late", "as-late")

    @patch("modal.Client.from_env")
    def test_a_name_without_credentials_falls_back_uncached_on_every_call(self, mock_from_env):
        with tempfile.TemporaryDirectory() as td:
            toml_path = Path(td) / ".modal.toml"
            toml_path.write_text(
                '[team]\ntoken_id = "ak-team"\ntoken_secret = "as-team"\n\n[legacy]\ntoken_id = "ak-legacy"\n',
                encoding="utf-8",
            )
            for name in ("legacy", "ghost"):
                with self.subTest(name=name):
                    first, second = MagicMock(name="first"), MagicMock(name="second")
                    mock_from_env.side_effect = [first, second]
                    self.assertIs(get_client_for_profile(name, toml_path), first)
                    self.assertIs(get_client_for_profile(name, toml_path), second)
                    self.assertEqual(_CLIENT_CACHE, {})

    @patch("modal.Client.from_credentials")
    def test_one_profile_name_in_two_config_files_yields_each_files_client(self, mock_from_credentials):
        mock_from_credentials.side_effect = lambda token_id, token_secret: SimpleNamespace(token_id=token_id)
        with tempfile.TemporaryDirectory() as td:
            first, second = Path(td) / "first.toml", Path(td) / "second.toml"
            self._write_team_file(first, "first")
            self._write_team_file(second, "second")
            self.assertEqual(get_client_for_profile("team", first).token_id, "ak-first")
            self.assertEqual(get_client_for_profile("team", second).token_id, "ak-second")
            self.assertEqual(get_client_for_profile("team", first).token_id, "ak-first")

    @patch("modal.Client.from_env")
    @patch("modal.Client.from_credentials")
    def test_a_name_absent_from_a_config_file_gets_the_environment_client(self, mock_from_credentials, mock_from_env):
        environment_client = MagicMock(name="environment")
        mock_from_env.return_value = environment_client
        mock_from_credentials.return_value = MagicMock(name="first-file")
        with tempfile.TemporaryDirectory() as td:
            first, other = Path(td) / "first.toml", Path(td) / "other.toml"
            self._write_team_file(first, "first")
            other.write_text('[other]\ntoken_id = "ak-other"\ntoken_secret = "as-other"\n', encoding="utf-8")
            get_client_for_profile("team", first)
            self.assertIs(get_client_for_profile("team", other), environment_client)

    @patch("modal.Client.from_credentials")
    def test_the_default_config_file_is_keyed_by_its_path(self, mock_from_credentials):
        mock_from_credentials.side_effect = lambda token_id, token_secret: SimpleNamespace(token_id=token_id)
        with tempfile.TemporaryDirectory() as td:
            first, second = Path(td) / "first.toml", Path(td) / "second.toml"
            self._write_team_file(first, "first")
            self._write_team_file(second, "second")
            # FACTORY_BACKEND_LOCAL=0 keeps the default source a file, whatever the operator's host environment.
            with patch.dict(os.environ, {"MODAL_CONFIG_PATH": str(first), "FACTORY_BACKEND_LOCAL": "0"}):
                self.assertEqual(get_client_for_profile("team").token_id, "ak-first")
            with patch.dict(os.environ, {"MODAL_CONFIG_PATH": str(second), "FACTORY_BACKEND_LOCAL": "0"}):
                self.assertEqual(get_client_for_profile("team").token_id, "ak-second")

    @patch("modal.Client.from_env")
    def test_the_default_target_keeps_the_environment_client_cached(self, mock_from_env):
        environment_client = MagicMock(name="environment")
        mock_from_env.return_value = environment_client
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "absent.toml"
            self.assertIs(get_client_for_profile(None, missing), environment_client)
            self.assertIs(get_client_for_profile(None, missing), environment_client)
        mock_from_env.assert_called_once()

    @patch("modal.Client.from_env")
    @patch("modal.Client.from_credentials")
    def test_a_profile_removed_from_its_source_falls_back_uncached(self, mock_from_credentials, mock_from_env):
        environment_client = MagicMock(name="environment")
        mock_from_env.return_value = environment_client
        mock_from_credentials.return_value = MagicMock(name="credentialed")
        removals = {
            "entry removed": lambda path: path.write_text(
                '[other]\ntoken_id = "ak-other"\ntoken_secret = "as-other"\n', encoding="utf-8"
            ),
            "file deleted": lambda path: path.unlink(),
        }
        for label, remove in removals.items():
            with self.subTest(removal=label), tempfile.TemporaryDirectory() as td:
                toml_path = Path(td) / ".modal.toml"
                self._write_team_file(toml_path, "first")
                get_client_for_profile("team", toml_path)
                remove(toml_path)
                mock_from_env.reset_mock()
                self.assertIs(get_client_for_profile("team", toml_path), environment_client)
                self.assertIs(get_client_for_profile("team", toml_path), environment_client)
                self.assertEqual(mock_from_env.call_count, 2)  # uncached: the environment client is built on each call
                self.assertEqual(_CLIENT_CACHE, {})

    @patch("modal.Client.from_credentials")
    def test_a_rotated_secret_builds_a_new_client_even_when_size_and_mtime_are_unchanged(self, mock_from_credentials):
        mock_from_credentials.side_effect = lambda token_id, token_secret: SimpleNamespace(token_secret=token_secret)
        with tempfile.TemporaryDirectory() as td:
            toml_path = Path(td) / ".modal.toml"
            toml_path.write_text('[team]\ntoken_id = "ak-team"\ntoken_secret = "as-first"\n', encoding="utf-8")
            before = toml_path.stat()
            first = get_client_for_profile("team", toml_path)
            stored = list(_CLIENT_PAIR_DIGESTS.values())
            self.assertEqual(len(stored), 1)  # the named client's pair is recorded as a digest,
            self.assertNotIn("as-first", stored[0])  # never as the secret itself
            # Same length and same mtime: only a check of the token pair itself can see this rotation.
            toml_path.write_text('[team]\ntoken_id = "ak-team"\ntoken_secret = "as-other"\n', encoding="utf-8")
            os.utime(toml_path, ns=(before.st_atime_ns, before.st_mtime_ns))
            second = get_client_for_profile("team", toml_path)
        self.assertIsNot(second, first)
        self.assertEqual(second.token_secret, "as-other")
        self.assertEqual(mock_from_credentials.call_count, 2)

    @patch("modal.Client.from_env")
    @patch("modal.Client.from_credentials")
    def test_a_source_that_becomes_malformed_or_unreadable_keeps_serving_the_cached_client(
        self, mock_from_credentials, mock_from_env
    ):
        cached = MagicMock(name="credentialed")
        mock_from_credentials.return_value = cached
        mock_from_env.return_value = MagicMock(name="environment")

        def turn_into_directory(path):
            # Reading a directory fails, and the lenient loader would read that failure as "no profiles".
            path.unlink()
            path.mkdir()

        damages = {
            "malformed": lambda path: path.write_text('[team\ntoken_id = "ak-first"\n', encoding="utf-8"),
            "unreadable": turn_into_directory,
        }
        for label, damage in damages.items():
            with self.subTest(damage=label), tempfile.TemporaryDirectory() as td:
                toml_path = Path(td) / ".modal.toml"
                self._write_team_file(toml_path, "first")
                self.assertIs(get_client_for_profile("team", toml_path), cached)
                damage(toml_path)
                self.assertIs(get_client_for_profile("team", toml_path), cached)
        mock_from_env.assert_not_called()
