#!/usr/bin/env bash
# Pinned Linux x64 build. Keep downloaded runtimes out of the Factory checkout.
set -euo pipefail
resources=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
output=${1:?Usage: build.sh OUTPUT_DIRECTORY}
mkdir -p "$output"
output=$(cd -- "$output" && pwd)
input_digest=$(cat "$resources/manifest.json" "$resources/runtime.patch" "$resources/settings.py" "$resources/build.sh" | sha256sum | cut -d' ' -f1)
if [ -f "$output/factory-build.json" ] && python3 - "$output" "$input_digest" <<'PY'
import hashlib, json, pathlib, sys
base = pathlib.Path(sys.argv[1])
try:
    manifest = json.loads((base / "factory-build.json").read_text())
    assert manifest["input_sha256"] == sys.argv[2]
    assert set(manifest["files"]) == {"t3", "t3.bin", "factory-settings.py"}
    for name, checksum in manifest["files"].items():
        with (base / name).open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == checksum
except (OSError, ValueError, KeyError, AssertionError):
    sys.exit(1)
PY
then
    exit 0
fi
[ "$(uname -sm)" = "Linux x86_64" ] || { echo 'Factory T3 build supports Linux x64 only' >&2; exit 1; }
readarray -t config < <(python3 - "$resources/manifest.json" <<'PY'
import json, sys
config = json.load(open(sys.argv[1]))
for key in ("version", "commit", "release_sha256", "node_version", "node_sha256", "pnpm_version"):
    print(config[key])
PY
)
version=${config[0]}
commit=${config[1]}
release_sha=${config[2]}
node_version=${config[3]}
node_sha=${config[4]}
pnpm_version=${config[5]}
build_dir=$(mktemp -d /tmp/factory-t3-build.XXXXXX)
trap 'rm -rf -- "$build_dir"' EXIT
curl -fsSL --retry 3 "https://nodejs.org/dist/v$node_version/node-v$node_version-linux-x64.tar.xz" -o "$build_dir/node.tar.xz"
printf '%s  %s\n' "$node_sha" "$build_dir/node.tar.xz" | sha256sum -c -
mkdir "$build_dir/node"
tar -xJf "$build_dir/node.tar.xz" -C "$build_dir/node" --strip-components=1
export PATH="$build_dir/node/bin:$PATH"
npm install --prefix "$build_dir/pnpm" --ignore-scripts "pnpm@$pnpm_version"
export PATH="$build_dir/pnpm/node_modules/.bin:$PATH"
git init -q "$build_dir/source"
git -C "$build_dir/source" remote add origin https://github.com/pingdotgg/t3code.git
git -C "$build_dir/source" fetch -q --depth=1 origin "$commit"
git -C "$build_dir/source" checkout -q --detach FETCH_HEAD
[ "$(git -C "$build_dir/source" rev-parse HEAD)" = "$commit" ]
git -C "$build_dir/source" apply --check "$resources/runtime.patch"
git -C "$build_dir/source" apply "$resources/runtime.patch"
(
    cd "$build_dir/source"
    pnpm install --frozen-lockfile --ignore-scripts
    pnpm --filter t3 typecheck
    # These tests exercise the real delegate service, receipt replay and route failures.
    env -u SANDBOX_NAME -u T3_SSH_HOST pnpm exec vp test run \
        apps/server/src/mcp/OrchestratorMcpService.test.ts \
        apps/server/src/mcp/delegationModelSelection.test.ts \
        apps/server/src/environment/RemoteOpenTargets.test.ts \
        apps/server/src/provider/providerStatusCache.test.ts
    APP_VERSION="$version" pnpm --filter t3 run build:exe
)
curl -fsSL --retry 3 "https://github.com/pingdotgg/t3code/releases/download/v$version/t3-$version-linux-x64.tar.gz" -o "$build_dir/release.tar.gz"
printf '%s  %s\n' "$release_sha" "$build_dir/release.tar.gz" | sha256sum -c -
# Retain the release's matching web client, native packages and browser assets.
tar -xzf "$build_dir/release.tar.gz" -C "$output" --strip-components=1
install -m 0755 "$build_dir/source/apps/server/dist-exe/t3" "$output/t3.bin"
install -m 0644 "$resources/settings.py" "$output/factory-settings.py"
cat > "$output/t3" <<'WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
base=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
exec python3 "$base/factory-settings.py" "$base/t3.bin" "$@"
WRAPPER
chmod 0755 "$output/t3"
python3 - "$output" "$input_digest" "$commit" <<'PY'
import hashlib, json, pathlib, sys
base = pathlib.Path(sys.argv[1])
files = {}
for name in ("t3", "t3.bin", "factory-settings.py"):
    with (base / name).open("rb") as stream:
        files[name] = hashlib.file_digest(stream, "sha256").hexdigest()
manifest = {"upstream_commit": sys.argv[3], "input_sha256": sys.argv[2], "files": files}
(base / "factory-build.json").write_text(json.dumps(manifest, indent=2) + "\n")
PY
