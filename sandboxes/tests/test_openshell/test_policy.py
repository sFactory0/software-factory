"""The OpenShell policy carries every model, OAuth, and provider executable the sandbox uses."""

from __future__ import annotations

import yaml

from sandbox.openshell._image import policy_text


def _model_group() -> dict:
    policy = yaml.safe_load(policy_text())
    return policy["network_policies"]["model_providers"]


def test_policy_allows_codex_claude_and_antigravity_oauth_hosts():
    hosts = {endpoint["host"] for endpoint in _model_group()["endpoints"]}
    for host in (
        "api.openai.com",
        "chatgpt.com",
        "auth.openai.com",
        "api.anthropic.com",
        "claude.com",
        "platform.claude.com",
        "oauth2.googleapis.com",
        "accounts.google.com",
        "generativelanguage.googleapis.com",
        "api.opencode.ai",
        "api.exa.ai",
        "mcp.context7.com",
    ):
        assert host in hosts


def test_policy_allows_the_official_node_distribution_without_nodesource():
    policy = yaml.safe_load(policy_text())
    endpoints = policy["network_policies"]["package_registries"]["endpoints"]
    hosts = {endpoint["host"] for endpoint in endpoints}
    assert "nodejs.org" in hosts
    assert "deb.nodesource.com" not in hosts


def test_policy_allows_the_real_provider_executables():
    binaries = {entry["path"] for entry in _model_group()["binaries"]}
    for path in (
        "/usr/lib/node_modules/@openai/codex/**",
        "/usr/bin/codex",
        "/usr/lib/node_modules/@anthropic-ai/claude-code/**",
        "/usr/bin/claude",
        "/sandbox/.t3/tools/antigravity-acp/**",
        "/sandbox/.opencode/bin/opencode",
        "/usr/bin/node",
    ):
        assert path in binaries


def test_policy_keeps_the_factory_host_capability_tail():
    text = policy_text(factory_host="https://factory.example.com")
    policy = yaml.safe_load(text)
    factory = policy["network_policies"]["factory_host"]
    assert factory["endpoints"][0]["host"] == "factory.example.com"
    assert {entry["path"] for entry in factory["binaries"]} >= {
        "/usr/local/bin/git-credential-factory",
        "/usr/local/bin/gh",
        "/usr/bin/python3",
        "/usr/bin/python3.12",
    }


def test_policy_allows_ssh_to_the_factory_host_for_a_factory_repository_launch():
    policy = yaml.safe_load(policy_text(
        factory_host="https://factory.example.com", ssh_host="factory.example.com", ssh_port=2222,
    ))
    ssh = policy["network_policies"]["factory_host_ssh"]
    assert ssh["endpoints"] == [{"host": "factory.example.com", "port": 2222, "protocol": "tcp"}]
    assert {entry["path"] for entry in ssh["binaries"]} == {"/usr/bin/ssh", "/usr/bin/scp"}


def test_policy_adds_no_ssh_rule_when_the_connection_is_absent_or_invalid():
    assert "factory_host_ssh" not in yaml.safe_load(policy_text())
    assert "factory_host_ssh" not in yaml.safe_load(policy_text(ssh_host="factory.example.com", ssh_port=0))
    assert "factory_host_ssh" not in yaml.safe_load(policy_text(ssh_host="factory.example.com", ssh_port=None))
