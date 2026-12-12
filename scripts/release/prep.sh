#!/usr/bin/env bash
set -Eeuo pipefail

REGION="${REGION:-${AWS_REGION:-${AWS_DEFAULT_REGION:-}}}"
SUBMITTER_FUNCTION="${SUBMITTER_FUNCTION:-generate-spa}"
DEV_FORCE_DEPLOY="${DEV_FORCE_DEPLOY:-false}"
ALLOW_LOCAL_DEV_DEPLOY="${ALLOW_LOCAL_DEV_DEPLOY:-false}"

usage() {
  cat <<'USAGE'
Usage:
  VERSION=1.2.3 scripts/release/prep.sh

What it automates:
  1) Pre-release dev freshness check + dev deploy when needed.
  2) Version/changelog/docs prep for release:
     - Sync app/main.py APP_VERSION to VERSION (if needed).
     - Ensure CHANGELOG.md release header is dated: ## [VERSION] - YYYY-MM-DD
     - Regenerate docs/openapi.json.
     - Regenerate docs/postman/* from OpenAPI.

Optional env vars:
  REGION             AWS region for Lambda checks (defaults to AWS_REGION/AWS_DEFAULT_REGION/profile region)
  SUBMITTER_FUNCTION Lambda function name for dev freshness check (default: generate-spa)
  DEV_FORCE_DEPLOY   true/false to force dev deploy (default: false)
  ALLOW_LOCAL_DEV_DEPLOY
                     true/false to allow dev deploy with unpushed/uncommitted local
                     changes in non-interactive mode (default: false)
USAGE
}

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

require_command() {
  local command_name="$1"
  command -v "${command_name}" >/dev/null 2>&1 || fail "Missing required command: ${command_name}"
}

confirm_local_dev_deploy() {
  local reason="$1"

  if [[ "${ALLOW_LOCAL_DEV_DEPLOY}" == "true" ]]; then
    echo "ALLOW_LOCAL_DEV_DEPLOY=true, continuing despite: ${reason}"
    return 0
  fi

  echo "WARNING: ${reason}"
  if [[ -t 0 ]]; then
    local answer=""
    read -r -p "Continue with dev deploy anyway? [y/N]: " answer
    if [[ "${answer}" =~ ^[Yy]$ ]]; then
      return 0
    fi
  fi
  fail "Aborted dev deploy due to local git state. Push/clean your changes or set ALLOW_LOCAL_DEV_DEPLOY=true."
}

prompt_required_var() {
  local var_name="$1"
  local prompt_text="$2"
  local current_value="${!var_name:-}"

  if [[ -n "${current_value//[[:space:]]/}" ]]; then
    return 0
  fi

  if [[ ! -t 0 ]]; then
    fail "${var_name} is required in non-interactive mode. Export ${var_name} and retry."
  fi

  read -r -p "${prompt_text}" current_value
  printf -v "${var_name}" "%s" "${current_value}"

  if [[ -z "${!var_name//[[:space:]]/}" ]]; then
    fail "${var_name} is required."
  fi
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

prompt_required_var "VERSION" "Release version (e.g. 1.2.3): "
if [[ ! "${VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  fail "VERSION must be plain semantic version (e.g. 1.2.3)."
fi

require_command "git"
require_command "rg"
require_command "aws"

is_non_release_dirty() {
  local changed_files
  changed_files="$(
    {
      git diff --name-only
      git diff --cached --name-only
      git ls-files --others --exclude-standard
    } | sort -u
  )"

  if [[ -z "${changed_files}" ]]; then
    return 1
  fi

  local non_release_files
  non_release_files="$(
    printf '%s\n' "${changed_files}" \
      | rg -v '^(app/main.py|docs/openapi.json|CHANGELOG.md)$' \
      || true
  )"
  [[ -n "${non_release_files}" ]]
}

initial_dirty_tree="false"
if is_non_release_dirty; then
  initial_dirty_tree="true"
fi

if [[ -z "${REGION}" ]]; then
  REGION="$(aws configure get region 2>/dev/null || true)"
fi
if [[ -z "${REGION}" ]]; then
  fail "AWS region is not configured. Set REGION, AWS_REGION, or AWS_DEFAULT_REGION."
fi

echo "Preparing release ${VERSION}..."

app_version="$(
  sed -nE 's/^[[:space:]]*APP_VERSION[[:space:]]*=[[:space:]]*"([0-9]+\.[0-9]+\.[0-9]+)".*$/\1/p' app/main.py | head -n1
)"
if [[ -z "${app_version}" ]]; then
  app_version="$(
    sed -nE 's/^[[:space:]]*version="([0-9]+\.[0-9]+\.[0-9]+)",[[:space:]]*$/\1/p' app/main.py | head -n1
  )"
fi
if [[ -z "${app_version}" ]]; then
  fail "Could not read app version from app/main.py (APP_VERSION or FastAPI version field)."
fi

if [[ "${app_version}" != "${VERSION}" ]]; then
  echo "Updating app/main.py version: ${app_version} -> ${VERSION}"
  if rg -q '^[[:space:]]*APP_VERSION[[:space:]]*=' app/main.py; then
    perl -i -pe 's/^(\s*APP_VERSION\s*=\s*)"\d+\.\d+\.\d+"/$1"'"${VERSION}"'"/' app/main.py
  else
    perl -i -pe 's/version="\d+\.\d+\.\d+"/version="'"${VERSION}"'"/ if !$done++' app/main.py
  fi
else
  echo "app/main.py version already set to ${VERSION}."
fi

escaped_version="${VERSION//./\\.}"
release_date="$(date +%F)"
if rg -q "^## \\[${escaped_version}\\][[:space:]]*-[[:space:]]*[0-9]{4}-[0-9]{2}-[0-9]{2}[[:space:]]*$" CHANGELOG.md; then
  echo "CHANGELOG.md contains release header for ${VERSION} with date."
elif rg -q "^## \\[${escaped_version}\\][[:space:]]*$" CHANGELOG.md; then
  echo "Adding release date to CHANGELOG.md header for ${VERSION}: ${release_date}"
  perl -i -pe 's/^## \['"${escaped_version}"'\][[:space:]]*$/## ['"${VERSION}"'] - '"${release_date}"'/' CHANGELOG.md
else
  echo "Creating release header in CHANGELOG.md for ${VERSION}: ${release_date}"
  changelog_tmp="$(mktemp)"
  awk -v header="## [${VERSION}] - ${release_date}" '
    BEGIN { inserted = 0 }
    !inserted && $0 ~ /^## \[[0-9]+\.[0-9]+\.[0-9]+\]([[:space:]]*-[[:space:]]*[0-9]{4}-[0-9]{2}-[0-9]{2})?[[:space:]]*$/ {
      print header
      print ""
      inserted = 1
    }
    { print }
    END {
      if (!inserted) {
        print ""
        print header
      }
    }
  ' CHANGELOG.md > "${changelog_tmp}"
  mv "${changelog_tmp}" CHANGELOG.md
fi

echo "Refreshing OpenAPI docs..."
scripts/export_openapi.sh
echo "OpenAPI docs refreshed: docs/openapi.json"

echo "Refreshing Postman assets..."
scripts/export_postman.sh
echo "Postman assets refreshed: docs/postman/"

if ! aws sts get-caller-identity --no-cli-pager >/dev/null 2>&1; then
  if [[ -t 0 ]]; then
    echo "No active AWS session. Trying aws login..."
    aws login
  else
    fail "No active AWS session. Run aws login (or configure credentials) and retry."
  fi
fi

current_sha="$(git rev-parse --short=8 HEAD)"
branch_name="$(git rev-parse --abbrev-ref HEAD)"
upstream_ref=""
ahead_count=""
behind_count=""
dirty_tree="${initial_dirty_tree}"
has_upstream="false"

if upstream_ref="$(git rev-parse --abbrev-ref --symbolic-full-name "@{u}" 2>/dev/null)"; then
  has_upstream="true"
  read -r behind_count ahead_count < <(git rev-list --left-right --count "${upstream_ref}...HEAD")
  echo "Git status for ${branch_name} vs ${upstream_ref}: ahead=${ahead_count}, behind=${behind_count}, dirty_before_prep=${dirty_tree}"
else
  echo "Git status for ${branch_name}: no upstream configured, dirty_before_prep=${dirty_tree}"
fi

current_image_uri="$(
  aws lambda get-function \
    --no-cli-pager \
    --function-name "${SUBMITTER_FUNCTION}" \
    --region "${REGION}" \
    --query 'Code.ImageUri' \
    --output text
)"

if [[ "${DEV_FORCE_DEPLOY}" == "true" ]]; then
  if [[ "${dirty_tree}" == "true" ]]; then
    confirm_local_dev_deploy "working tree has uncommitted changes"
  fi
  if [[ "${has_upstream}" != "true" ]]; then
    confirm_local_dev_deploy "${branch_name} has no upstream configured"
  fi
  if [[ -n "${ahead_count}" && "${ahead_count}" -gt 0 ]]; then
    confirm_local_dev_deploy "${branch_name} has ${ahead_count} unpushed commit(s)"
  fi
  if [[ -n "${behind_count}" && "${behind_count}" -gt 0 ]]; then
    confirm_local_dev_deploy "${branch_name} is ${behind_count} commit(s) behind ${upstream_ref}"
  fi
  echo "DEV_FORCE_DEPLOY=true, running dev deploy."
  scripts/dev_deploy.sh
elif [[ "${current_image_uri}" == *"${current_sha}"* ]]; then
  echo "Dev deploy check passed: ${SUBMITTER_FUNCTION} image tag already includes commit ${current_sha}."
else
  if [[ "${dirty_tree}" == "true" ]]; then
    confirm_local_dev_deploy "working tree has uncommitted changes"
  fi
  if [[ "${has_upstream}" != "true" ]]; then
    confirm_local_dev_deploy "${branch_name} has no upstream configured"
  fi
  if [[ -n "${ahead_count}" && "${ahead_count}" -gt 0 ]]; then
    confirm_local_dev_deploy "${branch_name} has ${ahead_count} unpushed commit(s)"
  fi
  if [[ -n "${behind_count}" && "${behind_count}" -gt 0 ]]; then
    confirm_local_dev_deploy "${branch_name} is ${behind_count} commit(s) behind ${upstream_ref}"
  fi
  echo "Dev deploy required: ${SUBMITTER_FUNCTION} image tag does not include commit ${current_sha}."
  scripts/dev_deploy.sh
fi

echo "Release prep complete."
echo "Next steps:"
echo "1) Review generated/updated files and push to GitHub"
echo "2) Create/publish GitHub release"
echo "3) Run production deploy: REGION=<region> API_ID=<api-id> VERSION=${VERSION} IMAGE_TAG=<staging-tag> RELEASE_SUMMARY=\"...\" scripts/release/deploy.sh"
