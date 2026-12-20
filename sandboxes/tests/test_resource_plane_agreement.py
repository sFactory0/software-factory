"""Agreement tests for Resource Plane and App Template copies (ADR 0148 decision 2).

The Resource Plane runtime constants live in TypeScript, while its Compose files and deploy script run in
YAML and bash and cannot import them. The App Template db package and the Python scaffolder/clean-room
defaults cannot share a module either. These tests fail when the copies drift.
"""

from __future__ import annotations

import json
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
RP_INIT_SETUP = REPO / "resource-plane" / "scripts" / "init-setup.sh"
RP_CERTS = REPO / "resource-plane" / "apps" / "web" / "services" / "certs.ts"
RP_BOOTSTRAP = REPO / "resource-plane" / "apps" / "web" / "services" / "bootstrap.ts"
RP_MASTER_CREDENTIALS = (
    REPO / "resource-plane" / "apps" / "web" / "services" / "master-credentials.ts"
)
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


def _require(pattern: str, source: str, label: str, flags: int = 0) -> re.Match[str]:
    match = re.search(pattern, source, flags)
    assert match, f"{label} not found"
    return match


def _group(pattern: str, source: str, label: str, flags: int = 0) -> str:
    return _require(pattern, source, label, flags).group(1)


def _shell_continuations(source: str) -> str:
    return re.sub(r"\\\s*\n\s*", " ", source)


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
    assert "SYSTEM_DATABASE_NAME" in drizzle
    assert "localhost:${DEFAULT_POSTGRES_PORT}/${SYSTEM_DATABASE_NAME}" in drizzle
    assert "template_db" not in drizzle


def test_app_template_local_database_url_agrees_with_scaffolder_and_clean_room_defaults():
    config = DB_PACKAGE_CONFIG.read_text(encoding="utf-8")
    default_url = _ts_string_constant(config, "DEFAULT_LOCAL_DATABASE_URL")
    assert LOCAL_DATABASE_URL == default_url
    assert DOCKER_DATABASE_URL == default_url.replace("@localhost:", "@database:")
    assert THROWAWAY_DATABASE_URL == DOCKER_DATABASE_URL
    port = urlsplit(default_url).port
    assert f'"127.0.0.1:${{DATABASE_LOCAL_PORT:-{port}}}:{port}"' in DB_COMPOSE.read_text(encoding="utf-8")


def test_init_setup_and_node_bootstrap_agree_on_data_paths():
    shell = RP_INIT_SETUP.read_text(encoding="utf-8")
    variables = dict(re.findall(r'^([A-Z][A-Z0-9_]*)="([^"]*)"$', shell, re.M))

    def resolve(name: str) -> str:
        value = variables[name]
        for _ in range(5):
            value = value.replace("${ROOT_DIR}/", "")
            expanded = re.sub(r"\$\{([A-Z][A-Z0-9_]*)\}", lambda m: variables[m.group(1)], value)
            if expanded == value:
                break
            value = expanded
        return value

    shell_paths = {
        "data_dir": resolve("DATA_DIR"),
        "certs_dir": resolve("CERTS_DIR"),
        "ca_key": resolve("CA_KEY"),
        "ca_cert": resolve("CA_CERT"),
        "server_key": resolve("SERVER_KEY"),
        "server_cert": resolve("SERVER_CERT"),
        "cert_host": resolve("CERT_HOST_META"),
        "seaweedfs_dir": resolve("SEAWEEDFS_DATA_DIR"),
        "s3_config": resolve("S3_CONFIG"),
    }
    expected = {
        "data_dir": ".data",
        "certs_dir": ".data/certs",
        "ca_key": ".data/certs/ca.key",
        "ca_cert": ".data/certs/ca.crt",
        "server_key": ".data/certs/server.key",
        "server_cert": ".data/certs/server.crt",
        "cert_host": ".data/certs/.cert-host",
        "seaweedfs_dir": ".data/seaweedfs",
        "s3_config": ".data/seaweedfs/s3.json",
    }
    assert shell_paths == expected

    certs = RP_CERTS.read_text(encoding="utf-8")
    bootstrap = RP_BOOTSTRAP.read_text(encoding="utf-8")
    ts_data_dir = _group(r'const dataDir = baseDataDir \|\| process\.env\.DATA_DIR \|\| path\.resolve\(rootDir,\s*"([^"]+)"\)', certs, "certs.ts dataDir")
    ts_certs_dir = _group(r'const certsDir = path\.resolve\(dataDir,\s*"([^"]+)"\)', certs, "certs.ts certsDir")
    ts_ca_key = _group(r'POSTGRES_CA_KEY_PATH \|\| path\.resolve\(certsDir,\s*"([^"]+)"\)', certs, "certs.ts CA key")
    ts_ca_cert = _group(r'POSTGRES_CA_CERT_PATH \|\| path\.resolve\(certsDir,\s*"([^"]+)"\)', certs, "certs.ts CA cert")
    ts_server_key = _group(r'POSTGRES_SERVER_KEY_PATH \|\|\s*path\.resolve\(certsDir,\s*"([^"]+)"\)', certs, "certs.ts server key")
    ts_server_cert = _group(r'POSTGRES_SERVER_CERT_PATH \|\|\s*path\.resolve\(certsDir,\s*"([^"]+)"\)', certs, "certs.ts server cert")
    ts_cert_host = _group(r'const hostMetaPath = path\.resolve\(certsDir,\s*"([^"]+)"\)', certs, "certs.ts cert host")
    ts_bootstrap_data_dir = _group(r'const dataDir = process\.env\.DATA_DIR \|\| path\.resolve\(rootDir,\s*"([^"]+)"\)', bootstrap, "bootstrap.ts dataDir")
    ts_seaweedfs_dir = _group(r'const seaweedfsDataDir = path\.resolve\(dataDir,\s*"([^"]+)"\)', bootstrap, "bootstrap.ts seaweedfsDir")
    ts_s3_config = _group(r'const s3ConfigPath = path\.resolve\(seaweedfsDataDir,\s*"([^"]+)"\)', bootstrap, "bootstrap.ts s3Config")

    assert ts_data_dir == ts_bootstrap_data_dir == expected["data_dir"]
    assert f"{ts_data_dir}/{ts_certs_dir}" == expected["certs_dir"]
    assert f"{ts_data_dir}/{ts_certs_dir}/{ts_ca_key}" == expected["ca_key"]
    assert f"{ts_data_dir}/{ts_certs_dir}/{ts_ca_cert}" == expected["ca_cert"]
    assert f"{ts_data_dir}/{ts_certs_dir}/{ts_server_key}" == expected["server_key"]
    assert f"{ts_data_dir}/{ts_certs_dir}/{ts_server_cert}" == expected["server_cert"]
    assert f"{ts_data_dir}/{ts_certs_dir}/{ts_cert_host}" == expected["cert_host"]
    assert f"{ts_bootstrap_data_dir}/{ts_seaweedfs_dir}" == expected["seaweedfs_dir"]
    assert f"{ts_bootstrap_data_dir}/{ts_seaweedfs_dir}/{ts_s3_config}" == expected["s3_config"]


def test_init_setup_and_node_agree_on_public_postgres_host_precedence():
    shell = RP_INIT_SETUP.read_text(encoding="utf-8")
    constants = RUNTIME_CONSTANTS.read_text(encoding="utf-8")
    certs = RP_CERTS.read_text(encoding="utf-8")

    public_host_expr = _group(r'^PUBLIC_HOST="([^"]+)"$', shell, "init-setup PUBLIC_HOST", re.M)
    shell_match = re.fullmatch(r"\$\{([A-Z_]+):-\$\{([A-Z_]+):-([^}]+)\}\}", public_host_expr)
    assert shell_match, f"Unexpected PUBLIC_HOST expression: {public_host_expr}"
    shell_order = [shell_match.group(1), shell_match.group(2)]
    shell_fallback = shell_match.group(3)

    signature = _group(r"export function resolvePublicPostgresHost\(([^)]*)\)", constants, "resolvePublicPostgresHost signature")
    ts_fallback = _group(r'fallback\s*=\s*"([^"]+)"', signature, "resolvePublicPostgresHost fallback")
    body = _group(r"export function resolvePublicPostgresHost\([^)]*\)[^{]*\{\s*return\s+([^;]+);", constants, "resolvePublicPostgresHost body")
    ts_order = re.findall(r"env\.([A-Z_][A-Z0-9_]*)", body)

    assert shell_order == ts_order == ["PUBLIC_POSTGRES_HOST", "PUBLIC_HOST"]
    assert shell_fallback == ts_fallback == "localhost"
    _require(r"getPublicPostgresHost\(\)[^{]*\{\s*return resolvePublicPostgresHost\(process\.env\);", certs, "certs.ts public host resolution")


def test_init_setup_and_certs_agree_on_root_ca():
    shell = _shell_continuations(RP_INIT_SETUP.read_text(encoding="utf-8"))
    certs = RP_CERTS.read_text(encoding="utf-8")

    ca_block = _require(r'if \[ ! -f "\$\{CA_KEY\}" \].*?fi', shell, "root CA block", re.S).group(0)
    shell_cmd = _require(r"run_openssl req -x509[^\n]*", ca_block, "shell root CA command").group(0)
    shell_cn = _group(r'-subj "/CN=([^"]+)"', shell_cmd, "shell CA subject")
    shell_rsa = _group(r"-newkey rsa:(\d+)", shell_cmd, "shell CA key size")
    shell_days = _group(r"-days (\d+)", shell_cmd, "shell CA validity")
    shell_key_mode = _group(r'chmod (\d+) "\$\{CA_KEY\}"', ca_block, "shell CA key mode")
    shell_cert_mode = _group(r'chmod (\d+) "\$\{CA_CERT\}"', ca_block, "shell CA cert mode")

    ts_block = certs[certs.index("export function ensureCaCertificate") : certs.index("export function getCaCertificate")]
    ts_cn = _group(r'"-subj",\s*"/CN=([^"]+)"', ts_block, "certs.ts CA subject")
    ts_rsa = _group(r'"rsa:(\d+)"', ts_block, "certs.ts CA key size")
    ts_days = _group(r'"-days",\s*"(\d+)"', ts_block, "certs.ts CA validity")
    ts_key_mode = _group(r"fs\.chmodSync\(paths\.caKeyPath,\s*0o(\d+)\)", ts_block, "certs.ts CA key mode")
    ts_cert_mode = _group(r"fs\.chmodSync\(paths\.caCertPath,\s*0o(\d+)\)", ts_block, "certs.ts CA cert mode")

    assert "-x509" in shell_cmd and '"-x509"' in ts_block
    assert "-sha256" in shell_cmd and '"-sha256"' in ts_block
    assert "-nodes" in shell_cmd and '"-nodes"' in ts_block
    assert shell_cn == ts_cn == "Neon Local Root CA"
    assert shell_rsa == ts_rsa == "4096"
    assert shell_days == ts_days == "3650"
    assert shell_key_mode == ts_key_mode == "600"
    assert shell_cert_mode == ts_cert_mode == "644"


def test_init_setup_and_certs_agree_on_server_certificate():
    shell = _shell_continuations(RP_INIT_SETUP.read_text(encoding="utf-8"))
    certs = RP_CERTS.read_text(encoding="utf-8")

    server_block = shell[
        shell.index('if [ "${NEEDS_CERT}" = true ]; then') : shell.index("# Ensure PostgreSQL container user")
    ]
    shell_req = _require(r"run_openssl req -newkey rsa:(\d+)[^\n]*", server_block, "shell server cert request")
    shell_rsa = shell_req.group(1)
    shell_req_cmd = shell_req.group(0)
    shell_subj = _group(r'-subj "/CN=([^"]+)"', shell_req_cmd, "shell server cert subject")
    assert "-nodes" in shell_req_cmd
    assert shell_subj == "${PUBLIC_HOST}"

    assert r"=~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$" in server_block
    assert 'SAN_ENTRIES="IP:${PUBLIC_HOST}"' in server_block
    assert 'SAN_ENTRIES="DNS:${PUBLIC_HOST}"' in server_block
    shell_suffix = _group(r'SAN_ENTRIES="\$\{SAN_ENTRIES\}, ([^"]+)"', server_block, "shell server cert SAN suffix")
    shell_san_tail = [part.strip() for part in shell_suffix.split(",")]

    ts_server = certs[certs.index("export async function ensureTlsCertificates") :]
    ts_rsa = _group(r'"-newkey",\s*"rsa:(\d+)"', ts_server, "certs.ts server cert key size")
    assert '"-nodes"' in ts_server
    _require(r'"-subj",\s*`/CN=\$\{publicHost\}`', ts_server, "certs.ts server cert subject")
    _require(
        r"if \(net\.isIP\(publicHost\) !== 0\)\s*\{\s*sanList\.push\(`IP:\$\{publicHost\}`\);\s*\}\s*else\s*\{\s*sanList\.push\(`DNS:\$\{publicHost\}`\);",
        ts_server,
        "certs.ts server cert SAN host branch",
    )
    ts_san_tail = re.findall(r'sanList\.push\("([^"]+)"\)', ts_server)
    expected_sans = [
        "DNS:localhost",
        "IP:127.0.0.1",
        "IP:::1",
        "DNS:postgres",
        "DNS:resources-postgres",
        "DNS:neon-postgres",
    ]
    assert shell_san_tail == ts_san_tail == expected_sans

    shell_x509 = _require(r"run_openssl x509 -req[^\n]*", server_block, "shell server cert signing").group(0)
    ts_x509 = _group(r'"x509",(.*?)\],\s*\{\s*stdio:\s*"pipe"\s*\}', ts_server, "certs.ts server cert signing", re.S)
    assert "-req" in shell_x509 and '"-req"' in ts_x509
    assert '-CA "${CA_CERT}"' in shell_x509
    assert '-CAkey "${CA_KEY}"' in shell_x509
    assert '"-CA"' in ts_x509 and "paths.caCertPath" in ts_x509
    assert '"-CAkey"' in ts_x509 and "paths.caKeyPath" in ts_x509
    assert "-CAcreateserial" in shell_x509 and '"-CAcreateserial"' in ts_x509
    assert "-days 365" in shell_x509
    assert _group(r'"-days",\s*"(\d+)"', ts_x509, "certs.ts server cert validity") == "365"
    assert "-sha256" in shell_x509 and '"-sha256"' in ts_x509
    assert '-extfile "${TEMP_EXT}"' in shell_x509
    assert '"-extfile"' in ts_x509 and "tempExt" in ts_x509
    assert shell_rsa == ts_rsa == "2048"

    shell_key_mode = _group(r'chmod (\d+) "\$\{SERVER_KEY\}"', server_block, "shell server key mode")
    shell_cert_mode = _group(r'chmod (\d+) "\$\{SERVER_CERT\}"', server_block, "shell server cert mode")
    ts_key_mode = _group(r"fs\.chmodSync\(paths\.serverKeyPath,\s*0o(\d+)\)", ts_server, "certs.ts server key mode")
    ts_cert_mode = _group(r"fs\.chmodSync\(paths\.serverCertPath,\s*0o(\d+)\)", ts_server, "certs.ts server cert mode")
    assert shell_key_mode == ts_key_mode == "600"
    assert shell_cert_mode == ts_cert_mode == "644"

    _require(
        r'if \[ ! -f "\$\{SERVER_KEY\}" \] \|\| \[ ! -f "\$\{SERVER_CERT\}" \]; then\s*NEEDS_CERT=true',
        shell,
        "shell missing server cert trigger",
    )
    _require(
        r'if \[ -f "\$\{CERT_HOST_META\}" \]; then\s*RECORDED_HOST="\$\(cat "\$\{CERT_HOST_META\}"\)"\s*if \[ "\$\{RECORDED_HOST\}" != "\$\{PUBLIC_HOST\}" \]; then\s*NEEDS_CERT=true',
        shell,
        "shell cert-host rewrite trigger",
    )
    _require(r'echo "\$\{PUBLIC_HOST\}" > "\$\{CERT_HOST_META\}"', shell, "shell cert-host write")
    _require(
        r"if \(\s*!fs\.existsSync\(paths\.serverKeyPath\) \|\|\s*!fs\.existsSync\(paths\.serverCertPath\)\s*\)\s*\{\s*needsRegeneration = true;",
        ts_server,
        "certs.ts missing server cert trigger",
    )
    _require(
        r'const recordedHost = fs\.existsSync\(paths\.hostMetaPath\)\s*\?\s*fs\.readFileSync\(paths\.hostMetaPath,\s*"utf8"\)\.trim\(\)\s*:\s*"";',
        ts_server,
        "certs.ts recorded host read",
    )
    _require(r"if \(recordedHost !== publicHost\)\s*\{\s*needsRegeneration = true;", ts_server, "certs.ts cert-host rewrite trigger")
    _require(r'fs\.writeFileSync\(paths\.hostMetaPath,\s*publicHost,\s*"utf8"\)', ts_server, "certs.ts cert-host write")


def test_init_setup_and_node_agree_on_s3_admin_setup():
    shell = RP_INIT_SETUP.read_text(encoding="utf-8")
    bootstrap = RP_BOOTSTRAP.read_text(encoding="utf-8")
    master_credentials = RP_MASTER_CREDENTIALS.read_text(encoding="utf-8")

    access_env = _require(r'^[ \t]*ACCESS_KEY="\$\{([A-Z0-9_]+):-([^}]+)\}"$', shell, "shell S3 access env", re.M)
    secret_env = _require(r'^[ \t]*SECRET_KEY="\$\{([A-Z0-9_]+):-([^}]+)\}"$', shell, "shell S3 secret env", re.M)
    assert access_env.group(1) == "SEAWEEDFS_ADMIN_ACCESS_KEY"
    assert access_env.group(2) == "admin_access_key"
    assert secret_env.group(1) == "SEAWEEDFS_ADMIN_SECRET_KEY"
    assert secret_env.group(2) == "admin_secret_key"

    heredoc = _group(r'cat <<EOF > "\$\{S3_CONFIG\}"\n(.*?)\nEOF\n', shell, "shell S3 config heredoc", re.S)
    rendered = heredoc.replace("${ACCESS_KEY}", access_env.group(2)).replace("${SECRET_KEY}", secret_env.group(2))
    shell_config = json.loads(rendered)
    assert len(shell_config["identities"]) == 1
    shell_admin = shell_config["identities"][0]
    assert shell_admin["name"] == "admin"
    assert shell_admin["actions"] == ["Admin", "Read", "List", "Tagging", "Write"]
    assert len(shell_admin["credentials"]) == 1
    assert set(shell_admin["credentials"][0]) == {"accessKey", "secretKey"}

    _require(r"const storageAdmin = getStorageAdminCredentials\(\);", bootstrap, "bootstrap.ts storage admin")
    s3_block = bootstrap[bootstrap.index("const s3ConfigPath") : bootstrap.index("// 1. PostgreSQL container")]
    ts_name = _group(r'name:\s*"([^"]+)"', s3_block, "bootstrap.ts S3 identity name")
    ts_actions_source = _group(r"actions:\s*\[([^\]]*)\]", s3_block, "bootstrap.ts S3 actions")
    ts_actions = re.findall(r'"([^"]+)"', ts_actions_source)
    _require(r"accessKey:\s*storageAdmin\.accessKeyId", s3_block, "bootstrap.ts S3 accessKey")
    _require(r"secretKey:\s*storageAdmin\.secretAccessKey", s3_block, "bootstrap.ts S3 secretKey")
    assert ts_name == shell_admin["name"] == "admin"
    assert ts_actions == shell_admin["actions"]

    cred_block = master_credentials[master_credentials.index("export function ensureStorageAdminCredentials") :]
    ts_env_names = set(re.findall(r"\bSEAWEEDFS_ADMIN_[A-Z0-9_]+\b", cred_block))
    assert ts_env_names == {access_env.group(1), secret_env.group(1)}
    assert "crypto.randomBytes" in cred_block
