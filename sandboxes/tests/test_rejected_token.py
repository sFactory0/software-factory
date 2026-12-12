"""A 401 from the Resource Plane names the setting, where it was read, and how to refresh it; no value."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

import httpx

from sandbox import db_host_client as dh
from sandbox.db_host_client import ResourcePlaneAuthError, call_mcp_tool, resolve_db_host_config

SECRET = "super-secret-token-value"


def _client(status: int, body: dict | None = None) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(status, json=body or {})))


class RejectedTokenTests(unittest.TestCase):
    def resolve(self, env: dict[str, str], **kw):
        with patch.dict("os.environ", env, clear=True):
            return resolve_db_host_config(domain="rp.example.com", **kw)

    def call(self, cfg, status=401):
        return call_mcp_tool(cfg.base_url, cfg.admin_token, "list_projects", {}, client=_client(status))

    def test_environment_primary_name(self):
        cfg = self.resolve({"RESOURCE_PLANE_ADMIN_TOKEN": SECRET})
        with self.assertRaises(ResourcePlaneAuthError) as ctx:
            self.call(cfg)
        msg = str(ctx.exception)
        self.assertIn("RESOURCE_PLANE_ADMIN_TOKEN", msg)
        self.assertIn("process environment", msg)
        self.assertIn("https://rp.example.com/api/mcp", msg)
        self.assertIn("ADMIN_TOKEN in the Resource Plane .env on the Factory Host", msg)
        self.assertIn("modal-sandbox infra deploy", msg)
        self.assertIn("keeps an existing value", msg)
        self.assertNotIn(SECRET, msg)

    def test_fallback_names_are_named_as_used(self):
        for name in ("RESOURCE_PLANE_TOKEN", "DB_HOST_TOKEN"):
            cfg = self.resolve({name: SECRET})
            with self.assertRaises(ResourcePlaneAuthError) as ctx:
                self.call(cfg)
            self.assertIn(f"read from {name} in the process environment", str(ctx.exception))
            self.assertIn("fallback name", str(ctx.exception))
            self.assertNotIn(SECRET, str(ctx.exception))

    def test_primary_wins_over_fallbacks(self):
        cfg = self.resolve({"RESOURCE_PLANE_ADMIN_TOKEN": SECRET, "DB_HOST_TOKEN": "other"})
        with self.assertRaises(ResourcePlaneAuthError) as ctx:
            self.call(cfg)
        self.assertIn("read from RESOURCE_PLANE_ADMIN_TOKEN", str(ctx.exception))

    def test_a_dashboard_launch_copy_points_back_to_factory_settings(self):
        cfg = self.resolve({
            "RESOURCE_PLANE_ADMIN_TOKEN": SECRET,
            "FACTORY_CREDENTIAL_SOURCES": json.dumps({"RESOURCE_PLANE_ADMIN_TOKEN": "dashboard"}),
        })
        with self.assertRaises(ResourcePlaneAuthError) as ctx:
            self.call(cfg)
        msg = str(ctx.exception)
        self.assertIn("started with a copy of the Resource Plane admin token", msg)
        self.assertIn("Factory Settings > Connections", msg)
        self.assertIn("relaunch this sandbox", msg)
        self.assertNotIn("process environment", msg)
        self.assertNotIn(SECRET, msg)

    def test_saved_settings_on_a_factory_host(self):
        with patch.object(dh.host_config, "on_factory_host", return_value=True), \
             patch.object(dh.host_config, "resource_plane_token", side_effect=lambda fb: SECRET):
            cfg = self.resolve({"RESOURCE_PLANE_ADMIN_TOKEN": "ignored-env"})
        with self.assertRaises(ResourcePlaneAuthError) as ctx:
            self.call(cfg)
        msg = str(ctx.exception)
        self.assertIn("Factory Settings > Connections", msg)
        self.assertNotIn("process environment", msg)
        self.assertNotIn(SECRET, msg)

    def test_explicit_token_argument(self):
        cfg = self.resolve({}, token=SECRET)
        with self.assertRaises(ResourcePlaneAuthError) as ctx:
            self.call(cfg)
        self.assertIn("--token", str(ctx.exception))
        self.assertNotIn(SECRET, str(ctx.exception))

    def test_a_plain_string_token_still_gets_a_useful_message(self):
        with self.assertRaises(ResourcePlaneAuthError) as ctx:
            call_mcp_tool("https://rp.example.com", SECRET, "t", {}, client=_client(401))
        self.assertIn("RESOURCE_PLANE_ADMIN_TOKEN", str(ctx.exception))
        self.assertNotIn(SECRET, str(ctx.exception))

    def test_token_still_works_as_a_string(self):
        cfg = self.resolve({"RESOURCE_PLANE_ADMIN_TOKEN": f"  {SECRET}  "})
        self.assertEqual(cfg.admin_token, SECRET)
        self.assertEqual(f"Bearer {cfg.admin_token}", f"Bearer {SECRET}")

    def test_other_http_errors_are_unchanged(self):
        cfg = self.resolve({"RESOURCE_PLANE_ADMIN_TOKEN": SECRET})
        for status in (403, 404, 500):
            with self.assertRaises(httpx.HTTPStatusError):
                self.call(cfg, status)

    def test_success_is_unchanged(self):
        cfg = self.resolve({"RESOURCE_PLANE_ADMIN_TOKEN": SECRET})
        body = {"result": {"content": [{"text": '{"ok": true}'}]}}
        out = call_mcp_tool(cfg.base_url, cfg.admin_token, "t", {}, client=_client(200, body))
        self.assertEqual(out, {"ok": True})


if __name__ == "__main__":
    unittest.main()
