#!/usr/bin/env bash
set -Eeuo pipefail

REGION="${REGION:-${AWS_REGION:-${AWS_DEFAULT_REGION:-}}}"
API_ID="${API_ID:-}"
SUBMITTER_FUNCTION="${SUBMITTER_FUNCTION:-generate-spa}"
WORKER_FUNCTION="${WORKER_FUNCTION:-generate-spa-worker}"
PROD_ALIAS_NAME="${PROD_ALIAS_NAME:-prod}"
RUN_RELEASE_PREP="${RUN_RELEASE_PREP:-true}"
ALLOW_LOCAL_RELEASE_DEPLOY="${ALLOW_LOCAL_RELEASE_DEPLOY:-false}"

usage() {
  cat <<'USAGE'
Usage:
  VERSION=1.2.3 IMAGE_TAG=staging-20260323-1143-0628188f RELEASE_SUMMARY="templates CRUD" scripts/release/deploy.sh

Required:
  VERSION          Release version (plain semver, e.g. 1.2.3)
  IMAGE_TAG        Existing ECR image tag to promote to prod
  RELEASE_SUMMARY  Short release summary for AWS descriptions
  API_ID           API Gateway REST API id

Optional:
  REGION              AWS region (defaults to AWS_REGION/AWS_DEFAULT_REGION/profile region)
  IMAGE_NAME          ECR image repo name (default: arabic-spa-generator)
  ACCOUNT_ID          AWS account id for ECR registry derivation
  ECR_REGISTRY        Full ECR registry host (default: <account>.dkr.ecr.<region>.amazonaws.com)
  SUBMITTER_FUNCTION  Submitter Lambda name (default: generate-spa)
  WORKER_FUNCTION     Worker Lambda name (default: generate-spa-worker)
  PROD_ALIAS_NAME     Production alias/stage name (default: prod)
  PROD_S3_KEY_PREFIX  S3 key namespace for prod deploys (default: PROD_ALIAS_NAME)
  RUN_RELEASE_PREP    Run scripts/release/prep.sh first (default: true)
  DEV_FORCE_DEPLOY    Passed to prep to force dev deploy (default: false)
  ALLOW_LOCAL_DEV_DEPLOY
                     Passed to prep for non-interactive local dev deploy override
                     (default: false)
  ALLOW_LOCAL_RELEASE_DEPLOY
                     true/false to allow production deploy when branch has local
                     uncommitted/unpushed changes, is behind upstream, or has no
                     upstream in non-interactive mode (default: false)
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

is_blank() {
  [[ -z "${1//[[:space:]]/}" ]]
}

prompt_required_var() {
  local var_name="$1"
  local prompt_text="$2"
  local current_value="${!var_name:-}"

  if ! is_blank "${current_value}"; then
    return 0
  fi

  if [[ ! -t 0 ]]; then
    fail "${var_name} is required in non-interactive mode. Export ${var_name} and retry."
  fi

  read -r -p "${prompt_text}" current_value
  printf -v "${var_name}" "%s" "${current_value}"

  if is_blank "${!var_name}"; then
    fail "${var_name} is required."
  fi
}

validate_api_id() {
  local api_id="$1"

  if [[ "${api_id}" == *:* ]]; then
    local suggested_id="${api_id##*:}"
    fail "API_ID must be only the API Gateway id (for example: ${suggested_id}), not account_id:api_id."
  fi

  if [[ ! "${api_id}" =~ ^[A-Za-z0-9]+$ ]]; then
    fail "API_ID has an invalid format. Provide only the API Gateway id (letters/numbers), for example: a1b2c3d4e5."
  fi
}

confirm_release_deploy() {
  local reason="$1"

  if [[ "${ALLOW_LOCAL_RELEASE_DEPLOY}" == "true" ]]; then
    echo "ALLOW_LOCAL_RELEASE_DEPLOY=true, continuing despite: ${reason}"
    return 0
  fi

  echo "WARNING: ${reason}"
  if [[ -t 0 ]]; then
    local answer=""
    read -r -p "Continue with production deploy anyway? [y/N]: " answer
    if [[ "${answer}" =~ ^[Yy]$ ]]; then
      return 0
    fi
  fi

  fail "Aborted production deploy due to git state. Push/clean/sync your branch or set ALLOW_LOCAL_RELEASE_DEPLOY=true."
}

enforce_release_git_state() {
  local branch_name
  local upstream_ref=""
  local ahead_count=""
  local behind_count=""
  local dirty_tree="false"

  branch_name="$(git rev-parse --abbrev-ref HEAD)"
  if [[ -n "$(git status --porcelain)" ]]; then
    dirty_tree="true"
  fi
  if [[ "${dirty_tree}" == "true" ]]; then
    confirm_release_deploy "working tree has uncommitted changes"
  fi

  if upstream_ref="$(git rev-parse --abbrev-ref --symbolic-full-name "@{u}" 2>/dev/null)"; then
    read -r behind_count ahead_count < <(git rev-list --left-right --count "${upstream_ref}...HEAD")
    echo "Release git status for ${branch_name} vs ${upstream_ref}: ahead=${ahead_count}, behind=${behind_count}, dirty=${dirty_tree}"
    if [[ "${ahead_count}" -gt 0 ]]; then
      confirm_release_deploy "${branch_name} has ${ahead_count} unpushed commit(s)"
    fi
    if [[ "${behind_count}" -gt 0 ]]; then
      confirm_release_deploy "${branch_name} is ${behind_count} commit(s) behind ${upstream_ref}"
    fi
  else
    echo "Release git status for ${branch_name}: no upstream configured, dirty=${dirty_tree}"
    confirm_release_deploy "${branch_name} has no upstream configured"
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
prompt_required_var "IMAGE_TAG" "Image tag to promote to prod (e.g. staging-YYYYMMDD-HHMM-<sha>): "
prompt_required_var "RELEASE_SUMMARY" "Release summary for AWS descriptions (e.g. templates CRUD): "
prompt_required_var "API_ID" "API Gateway REST API id: "
validate_api_id "${API_ID}"
RELEASE_DESCRIPTION="${VERSION} - ${RELEASE_SUMMARY}"

require_command "aws"
require_command "git"

if [[ -z "${REGION}" ]]; then
  REGION="$(aws configure get region 2>/dev/null || true)"
fi
if [[ -z "${REGION}" ]]; then
  fail "AWS region is not configured. Set REGION, AWS_REGION, or AWS_DEFAULT_REGION."
fi

enforce_release_git_state

if [[ "${RUN_RELEASE_PREP}" == "true" ]]; then
  VERSION="${VERSION}" \
  REGION="${REGION}" \
  SUBMITTER_FUNCTION="${SUBMITTER_FUNCTION}" \
  DEV_FORCE_DEPLOY="${DEV_FORCE_DEPLOY:-false}" \
  ALLOW_LOCAL_DEV_DEPLOY="${ALLOW_LOCAL_DEV_DEPLOY:-false}" \
  scripts/release/prep.sh
  enforce_release_git_state
fi

REGION="${REGION}" \
API_ID="${API_ID}" \
IMAGE_TAG="${IMAGE_TAG}" \
IMAGE_NAME="${IMAGE_NAME:-arabic-spa-generator}" \
ACCOUNT_ID="${ACCOUNT_ID:-}" \
ECR_REGISTRY="${ECR_REGISTRY:-}" \
SUBMITTER_FUNCTION="${SUBMITTER_FUNCTION}" \
WORKER_FUNCTION="${WORKER_FUNCTION}" \
PROD_ALIAS_NAME="${PROD_ALIAS_NAME}" \
scripts/release/aws_preflight.sh

REGION="${REGION}" \
API_ID="${API_ID}" \
IMAGE_TAG="${IMAGE_TAG}" \
IMAGE_NAME="${IMAGE_NAME:-arabic-spa-generator}" \
ACCOUNT_ID="${ACCOUNT_ID:-}" \
ECR_REGISTRY="${ECR_REGISTRY:-}" \
SUBMITTER_FUNCTION="${SUBMITTER_FUNCTION}" \
WORKER_FUNCTION="${WORKER_FUNCTION}" \
PROD_ALIAS_NAME="${PROD_ALIAS_NAME}" \
PROD_S3_KEY_PREFIX="${PROD_S3_KEY_PREFIX:-${PROD_ALIAS_NAME}}" \
VERSION="${VERSION}" \
RELEASE_DESCRIPTION="${RELEASE_DESCRIPTION}" \
scripts/release/aws_apply.sh
