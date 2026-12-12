#!/usr/bin/env bash
set -euo pipefail

REGION="${REGION:-${AWS_REGION:-${AWS_DEFAULT_REGION:-}}}"
SUBMITTER_FUNCTION="${SUBMITTER_FUNCTION:-generate-spa}"
WORKER_FUNCTION="${WORKER_FUNCTION:-generate-spa-worker}"
DEV_ALIAS_NAME="${DEV_ALIAS_NAME:-dev}"
DEV_S3_KEY_PREFIX="${DEV_S3_KEY_PREFIX:-${DEV_ALIAS_NAME}}"
RELEASE_SUMMARY="${RELEASE_SUMMARY:-dev deploy}"
AWS_PROFILE_NAME="${AWS_PROFILE:-deploy}"

aws_cli() {
  aws --profile "${AWS_PROFILE_NAME}" "$@"
}

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

require_command() {
  local command_name="$1"
  command -v "${command_name}" >/dev/null 2>&1 || fail "Missing required command: ${command_name}"
}

upsert_s3_key_prefix() {
  local function_name="$1"
  local prefix="$2"
  local current_env_json=""
  local merged_vars_json=""
  local environment_payload=""

  current_env_json="$(
    aws_cli lambda get-function-configuration \
      --no-cli-pager \
      --function-name "${function_name}" \
      --region "${REGION}" \
      --query 'Environment.Variables' \
      --output json
  )"
  if [[ -z "${current_env_json}" || "${current_env_json}" == "null" ]]; then
    current_env_json='{}'
  fi

  merged_vars_json="$(jq -c --arg s3_prefix "${prefix}" '. + {S3_KEY_PREFIX: $s3_prefix}' <<<"${current_env_json}")"
  environment_payload="$(jq -cn --argjson variables "${merged_vars_json}" '{Variables: $variables}')"

  aws_cli lambda update-function-configuration \
    --no-cli-pager \
    --function-name "${function_name}" \
    --region "${REGION}" \
    --environment "${environment_payload}" >/dev/null
}

resolve_region() {
  if [[ -n "${REGION}" ]]; then
    echo "${REGION}"
    return 0
  fi
  local configured_region
  configured_region="$(aws_cli configure get region 2>/dev/null || true)"
  if [[ -n "${configured_region}" ]]; then
    echo "${configured_region}"
    return 0
  fi

  echo "ERROR: AWS region is not configured. Set REGION, AWS_REGION, or AWS_DEFAULT_REGION." >&2
  exit 1
}

upsert_alias() {
  local function_name="$1"
  local alias_name="$2"
  local function_version="$3"
  local alias_description="$4"

  if aws_cli lambda get-alias \
    --no-cli-pager \
    --function-name "${function_name}" \
    --name "${alias_name}" \
    --region "${REGION}" >/dev/null 2>&1; then
    aws_cli lambda update-alias \
      --no-cli-pager \
      --function-name "${function_name}" \
      --name "${alias_name}" \
      --function-version "${function_version}" \
      --description "${alias_description}" \
      --region "${REGION}" >/dev/null
  else
    aws_cli lambda create-alias \
      --no-cli-pager \
      --function-name "${function_name}" \
      --name "${alias_name}" \
      --function-version "${function_version}" \
      --description "${alias_description}" \
      --region "${REGION}" >/dev/null
  fi
}

REGION="$(resolve_region)"
require_command "jq"

commit_sha="$(git rev-parse --short=8 HEAD)"
TAG="dev-$(date +%Y%m%d-%H%M)-${commit_sha}"
echo "Deploying tag: ${TAG}"
TAG="${TAG}" REGION="${REGION}" scripts/deploy.sh

echo "Waiting for Lambda code updates to finish..."
aws_cli lambda wait function-updated \
  --no-cli-pager \
  --function-name "${SUBMITTER_FUNCTION}" \
  --region "${REGION}"
aws_cli lambda wait function-updated \
  --no-cli-pager \
  --function-name "${WORKER_FUNCTION}" \
  --region "${REGION}"

echo "Setting S3_KEY_PREFIX=${DEV_S3_KEY_PREFIX} on ${DEV_ALIAS_NAME} target version..."
upsert_s3_key_prefix "${SUBMITTER_FUNCTION}" "${DEV_S3_KEY_PREFIX}"
upsert_s3_key_prefix "${WORKER_FUNCTION}" "${DEV_S3_KEY_PREFIX}"
aws_cli lambda wait function-updated \
  --no-cli-pager \
  --function-name "${SUBMITTER_FUNCTION}" \
  --region "${REGION}"
aws_cli lambda wait function-updated \
  --no-cli-pager \
  --function-name "${WORKER_FUNCTION}" \
  --region "${REGION}"

release_description="${TAG} - ${RELEASE_SUMMARY}"

echo "Publishing Lambda versions for dev alias..."
submitter_version="$(
  aws_cli lambda publish-version \
    --no-cli-pager \
    --function-name "${SUBMITTER_FUNCTION}" \
    --description "${release_description}" \
    --region "${REGION}" \
    --query 'Version' \
    --output text
)"
worker_version="$(
  aws_cli lambda publish-version \
    --no-cli-pager \
    --function-name "${WORKER_FUNCTION}" \
    --description "${release_description}" \
    --region "${REGION}" \
    --query 'Version' \
    --output text
)"

echo "Updating dev aliases..."
upsert_alias "${SUBMITTER_FUNCTION}" "${DEV_ALIAS_NAME}" "${submitter_version}" "${release_description}"
upsert_alias "${WORKER_FUNCTION}" "${DEV_ALIAS_NAME}" "${worker_version}" "${release_description}"
echo "Dev aliases updated: ${SUBMITTER_FUNCTION}:${DEV_ALIAS_NAME} -> ${submitter_version}, ${WORKER_FUNCTION}:${DEV_ALIAS_NAME} -> ${worker_version}"
