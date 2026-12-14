#!/usr/bin/env bash
# ==============================================================================
# Deploy the Software Factory landing page to Cloudflare Pages
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
LANDING_DIR="${ROOT_DIR}/landing"

DRY_RUN=0

usage() {
	cat <<'EOF'
Usage: scripts/deploy-landing.sh [--dry-run]

Upload landing/ to Cloudflare Pages.

Options:
  --dry-run   Print the Wrangler command and exit without uploading
  -h, --help  Show this help

Environment:
  CLOUDFLARE_LANDING_PAGES_PROJECT  Pages project (default: software-factory-landing)
  CLOUDFLARE_LANDING_PAGES_BRANCH   Pages branch (default: main)
  CLOUDFLARE_ACCOUNT_ID             Cloudflare account ID (required without --dry-run)
  CLOUDFLARE_API_TOKEN              Cloudflare Pages edit token (required without --dry-run)
EOF
}

for arg in "$@"; do
	case "${arg}" in
	--dry-run) DRY_RUN=1 ;;
	-h | --help)
		usage
		exit 0
		;;
	*)
		echo "❌ Error: unknown option '${arg}'." >&2
		usage >&2
		exit 2
		;;
	esac
done

if [[ ! -f "${LANDING_DIR}/index.html" ]]; then
	echo "❌ Error: ${LANDING_DIR}/index.html was not found." >&2
	exit 1
fi

# Exported values win over .env, which wins over the defaults. Factory Docs owns
# CLOUDFLARE_PAGES_PROJECT; landing has its own key so a docs deploy value can
# never redirect this upload into the documentation project.
PROJECT_NAME="${CLOUDFLARE_LANDING_PAGES_PROJECT:-}"
BRANCH="${CLOUDFLARE_LANDING_PAGES_BRANCH:-}"

if [[ -f "${ROOT_DIR}/.env" ]]; then
	set -a
	# shellcheck disable=SC1091
	source "${ROOT_DIR}/.env"
	set +a
fi

if [[ -z "${PROJECT_NAME}" && -z "${CLOUDFLARE_LANDING_PAGES_PROJECT:-}" && -n "${CLOUDFLARE_PAGES_PROJECT:-}" ]]; then
	echo "⚠️  CLOUDFLARE_PAGES_PROJECT configures Factory Docs. Landing uses CLOUDFLARE_LANDING_PAGES_PROJECT; ignoring CLOUDFLARE_PAGES_PROJECT." >&2
fi

PROJECT_NAME="${PROJECT_NAME:-${CLOUDFLARE_LANDING_PAGES_PROJECT:-software-factory-landing}}"
BRANCH="${BRANCH:-${CLOUDFLARE_LANDING_PAGES_BRANCH:-main}}"

# Locate Wrangler, falling back to npx when it is not installed globally.
if command -v wrangler >/dev/null 2>&1; then
	WRANGLER_CMD=(wrangler)
else
	WRANGLER_CMD=(npx --yes wrangler)
fi

DEPLOY_CMD=(
	"${WRANGLER_CMD[@]}"
	pages deploy "${LANDING_DIR}"
	--project-name="${PROJECT_NAME}"
	--branch="${BRANCH}"
	--commit-dirty=true
)

if [[ "${DRY_RUN}" == "1" ]]; then
	echo "==> Dry run: no upload, no credential check"
	printf '    CI=1'
	printf ' %q' "${DEPLOY_CMD[@]}"
	printf '\n'
	exit 0
fi

if [[ -z "${CLOUDFLARE_ACCOUNT_ID:-}" ]]; then
	echo "❌ Error: CLOUDFLARE_ACCOUNT_ID is not set in the environment or .env" >&2
	exit 1
fi

if [[ -z "${CLOUDFLARE_API_TOKEN:-}" ]]; then
	echo "❌ Error: CLOUDFLARE_API_TOKEN is not set in the environment or .env" >&2
	exit 1
fi

DEPLOY_LOG="$(mktemp "${TMPDIR:-/tmp}/software-factory-landing.XXXXXX")"
trap 'rm -f "${DEPLOY_LOG}"' EXIT

echo "==> Deploying landing/ to Cloudflare Pages project: ${PROJECT_NAME} (branch: ${BRANCH})"

set +e
CI=1 "${DEPLOY_CMD[@]}" 2>&1 | tee "${DEPLOY_LOG}"
STATUS="${PIPESTATUS[0]}"
set -e

if [[ "${STATUS}" -ne 0 ]]; then
	echo "❌ Error: Cloudflare Pages deployment failed (exit ${STATUS})." >&2
	exit "${STATUS}"
fi

DEPLOYMENT_URL="$(grep -Eo 'https://[A-Za-z0-9.-]+\.pages\.dev' "${DEPLOY_LOG}" | tail -n 1 || true)"

echo ""
echo "✅ Landing page deployed to Cloudflare Pages."
if [[ -n "${DEPLOYMENT_URL}" ]]; then
	echo "   Deployment URL: ${DEPLOYMENT_URL}"
fi
echo "   Project URL: https://${PROJECT_NAME}.pages.dev"
echo "   A custom domain is not configured; the public domain is not yet decided."
