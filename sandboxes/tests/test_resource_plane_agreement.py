"""Agreement tests for Resource Plane and App Template copies (ADR 0148 decision 2).

The Resource Plane runtime constants live in TypeScript, while its Compose files and deploy script run in
YAML and bash and cannot import them. The App Template db package and the Python scaffolder/clean-room
defaults cannot share a module either. These tests fail when the copies drift.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from sandbox.app_deploy._config import RESERVED_APP_SUBDOMAINS
from sandbox.app_scaffolder._web import DOCKER_DATABASE_URL, LOCAL_DATABASE_URL
from sandbox.projects._clean_room_env import THROWAWAY_DATABASE_URL

REPO = Path(__file__).resolve().parents[2]
INGRESS_PARSER = REPO / "resource-plane" / "apps" / "web" / "services" / "ingress" / "_parser.ts"
RUNTIME_CONSTANTS = REPO / "resource-plane" / "apps" / "web" / "lib" / "runtime-constants.ts"
RP_COMPOSE = REPO / "resource-plane" / "docker-compose.yml"
RP_PROD_COMPOSE = REPO / "resource-plane" / "docker-compose.prod.yml"
RP_DEPLOY = REPO / "resource-plane" / "deploy.sh"
RP_DRIZZLE_CONFIG = REPO / "resource-plane" / "apps" / "web" / "drizzle.config.ts"
DB_PACKAGE_CONFIG = REPO / "app-template" / "packages" / "db" / "src" / "config.ts"
DB_COMPOSE = REPO / "app-template" / "packages" / "db" / "payload" / "docker-compose.db.yml"


def _ts_string_constant(source: str, name: str) -> str:
    match = re.search(rf'export const {name}\s*=\s*"([^"]+)"', source)
    assert match, f"{name} not found in TypeScript source"
    return match.group(1)


def _ts_int_constant(source: str, name: str) -> int:
    match = re.search(rf"export const {name}\s*=\s*(\d+)", source)
    assert match, f"{name} not found in TypeScript source"
    return int(match.group(1))


def test_reserved_app_subdomains_agree_between_app_deploy_and_resource_plane_parser():
    parser = INGRESS_PARSER.read_text(encoding="utf-8")
    match = re.search(r"RESERVED_APP_SUBDOMAINS\s*=\s*new Set\(\[([^\]]*)\]\)", parser)
    assert match, "RESERVED_APP_SUBDOMAINS assignment not found in _parser.ts"
    parser_values = set(re.findall(r'"([^"]+)"', match.group(1)))
    assert parser_values == set(RESERVED_APP_SUBDOMAINS)
    assert RESERVED_APP_SUBDOMAINS == frozenset({"deploy", "docs", "resources"})


def test_resource_plane_compose_and_deploy_defaults_agree_with_runtime_constants():
    constants = RUNTIME_CONSTANTS.read_text(encoding="utf-8")
    pg = _ts_int_constant(constants, "DEFAULT_POSTGRES_PORT")
    fallback = _ts_int_constant(constants, "FALLBACK_POSTGRES_PORT")
    s3 = _ts_int_constant(constants, "SEAWEEDFS_S3_PORT")
    db = _ts_string_constant(constants, "SYSTEM_DATABASE_NAME")
    caddy = _ts_string_constant(constants, "DEFAULT_CADDY_DIR")

    dev = yaml.safe_load(RP_COMPOSE.read_text(encoding="utf-8"))["services"]
    assert dev["postgres"]["ports"] == [f"${{HOST_BIND_IP:-127.0.0.1}}:{pg}:{pg}"]
    assert dev["seaweedfs"]["ports"] == [f"${{HOST_BIND_IP:-127.0.0.1}}:{s3}:{s3}"]

    prod = yaml.safe_load(RP_PROD_COMPOSE.read_text(encoding="utf-8"))["services"]
    assert prod["postgres"]["ports"] == [f"${{HOST_BIND_IP:-0.0.0.0}}:${{POSTGRES_PORT:-{pg}}}:{pg}"]
    assert prod["s3-proxy"]["ports"] == [f"${{HOST_BIND_IP:-0.0.0.0}}:${{S3_PORT:-{s3}}}:{s3}"]
    web_env = prod["web"]["environment"]
    assert f"POSTGRES_PORT={pg}" in web_env
    assert f"PUBLIC_POSTGRES_PORT=${{POSTGRES_PORT:-{fallback}}}" in web_env
    assert (
        f"DATABASE_URL=postgresql://${{POSTGRES_USER:-postgres}}:${{POSTGRES_PASSWORD}}@postgres:{pg}/{db}?sslmode=require"
        in web_env
    )
    assert f"CADDY_DIR={caddy}" in web_env
    assert f"${{CADDY_DIR:-{caddy}}}:{caddy}" in prod["web"]["volumes"]

    deploy = RP_DEPLOY.read_text(encoding="utf-8")
    assert f"\nPOSTGRES_PORT={pg}\n" in deploy
    assert f"\nS3_PORT={s3}\n" in deploy
    assert f"${{POSTGRES_PORT:-{pg}}}" in deploy
    assert f"${{S3_PORT:-{s3}}}" in deploy

    drizzle = RP_DRIZZLE_CONFIG.read_text(encoding="utf-8")
    assert 'from "./lib/runtime-constants"' in drizzle
    assert "DEFAULT_POSTGRES_PORT" in drizzle
    assert "localhost:${DEFAULT_POSTGRES_PORT}/template_db" in drizzle


def test_app_template_local_database_url_agrees_with_scaffolder_and_clean_room_defaults():
    config = DB_PACKAGE_CONFIG.read_text(encoding="utf-8")
    default_url = _ts_string_constant(config, "DEFAULT_LOCAL_DATABASE_URL")
    assert LOCAL_DATABASE_URL == default_url
    assert DOCKER_DATABASE_URL == default_url.replace("@localhost:", "@database:")
    assert THROWAWAY_DATABASE_URL == DOCKER_DATABASE_URL
    port = urlsplit(default_url).port
    assert f'"127.0.0.1:${{DATABASE_LOCAL_PORT:-{port}}}:{port}"' in DB_COMPOSE.read_text(encoding="utf-8")
