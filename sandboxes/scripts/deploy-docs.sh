#!/usr/bin/env bash
# ==============================================================================
# Temporary rollback: Build & Deploy Factory Docs to Cloudflare Pages
# Factory Docs is hosted on Vercel; this script is retained only for rollback.
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"

PROJECT_NAME="${CLOUDFLARE_PAGES_PROJECT:-modal-sandboxes-docs}"
BRANCH="${CLOUDFLARE_PAGES_BRANCH:-main}"

# 1. Load environment variables from .env if present
if [[ -f "${ROOT_DIR}/.env" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "${ROOT_DIR}/.env"
    set +a
fi

# 2. Validate credentials
if [[ -z "${CLOUDFLARE_ACCOUNT_ID:-}" ]]; then
    echo "❌ Error: CLOUDFLARE_ACCOUNT_ID is not set in environment or .env" >&2
    exit 1
fi

if [[ -z "${CLOUDFLARE_API_TOKEN:-}" ]]; then
    echo "❌ Error: CLOUDFLARE_API_TOKEN is not set in environment or .env" >&2
    exit 1
fi

echo "==> Building documentation..."
cd "${ROOT_DIR}"

# Locate docs runner binary (prefer zensical, fallback to mkdocs)
DOCS_BUILDER=""
if [[ -f "${ROOT_DIR}/.venv/bin/zensical" ]]; then
    DOCS_BUILDER="${ROOT_DIR}/.venv/bin/zensical"
elif [[ -f "/root/software-factory/.venv/bin/zensical" ]]; then
    DOCS_BUILDER="/root/software-factory/.venv/bin/zensical"
elif command -v zensical >/dev/null 2>&1; then
    DOCS_BUILDER="$(command -v zensical)"
elif [[ -f "${ROOT_DIR}/.venv/bin/mkdocs" ]]; then
    DOCS_BUILDER="${ROOT_DIR}/.venv/bin/mkdocs"
elif [[ -f "/root/software-factory/.venv/bin/mkdocs" ]]; then
    DOCS_BUILDER="/root/software-factory/.venv/bin/mkdocs"
elif command -v mkdocs >/dev/null 2>&1; then
    DOCS_BUILDER="$(command -v mkdocs)"
else
    echo "❌ Error: Neither zensical nor mkdocs found. Please install docs dependencies with: pip install '.[docs]' or, in a uv-created .venv without pip, uv pip install --python .venv/bin/python -r requirements.txt" >&2
    exit 1
fi

echo "==> Using docs engine: ${DOCS_BUILDER}"
"${DOCS_BUILDER}" build --strict

if [[ ! -d "${ROOT_DIR}/site" ]]; then
    echo "❌ Error: Output directory 'site' was not generated." >&2
    exit 1
fi

COMMIT_FULL="$(git -C "${ROOT_DIR}" rev-parse HEAD 2>/dev/null || echo "unknown")"
COMMIT_SHORT="$(git -C "${ROOT_DIR}" rev-parse --short HEAD 2>/dev/null || echo "unknown")"
DEPLOYED_AT="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

cat > "${ROOT_DIR}/site/deploy-info.json" <<EOF
{
  "commit": "${COMMIT_FULL}",
  "commit_short": "${COMMIT_SHORT}",
  "deployed_at": "${DEPLOYED_AT}"
}
EOF

echo "==> Deploying to Cloudflare Pages project: ${PROJECT_NAME}..."

# Locate wrangler CLI
if command -v wrangler >/dev/null 2>&1; then
    WRANGLER="wrangler"
else
    WRANGLER="npx wrangler"
fi

CI=1 ${WRANGLER} pages deploy "${ROOT_DIR}/site" \
    --project-name="${PROJECT_NAME}" \
    --branch="${BRANCH}" \
    --commit-dirty=true

echo ""
echo "✅ Factory Docs successfully built and deployed to Cloudflare Pages!"
if [[ -n "${APPS_BASE_DOMAIN:-}" ]]; then
    DOCS_DOMAIN="${APPS_BASE_DOMAIN#*://}"
    DOCS_DOMAIN="${DOCS_DOMAIN%%/*}"
    DOCS_DOMAIN="${DOCS_DOMAIN%%:*}"
    DOCS_DOMAIN="${DOCS_DOMAIN#\*.}"
    DOCS_DOMAIN="${DOCS_DOMAIN%.}"
    echo "   Live URL: https://docs.${DOCS_DOMAIN}"
else
    echo "   Configure APPS_BASE_DOMAIN and Cloudflare Pages custom domain for https://docs.<APPS_BASE_DOMAIN>."
fi
