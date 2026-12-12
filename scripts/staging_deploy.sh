#!/usr/bin/env bash
set -Eeuo pipefail

REGION="${REGION:-${AWS_REGION:-${AWS_DEFAULT_REGION:-}}}"
API_ID="${API_ID:-}"
SUBMITTER_FUNCTION="${SUBMITTER_FUNCTION:-generate-spa}"
WORKER_FUNCTION="${WORKER_FUNCTION:-generate-spa-worker}"
STAGING_ALIAS_NAME="${STAGING_ALIAS_NAME:-staging}"
STAGING_S3_KEY_PREFIX="${STAGING_S3_KEY_PREFIX:-${STAGING_ALIAS_NAME}}"
RELEASE_SUMMARY="${RELEASE_SUMMARY:-staging deploy}"
AWS_PROFILE_NAME="${AWS_PROFILE:-deploy}"
DEV_ALIAS_NAME="${DEV_ALIAS_NAME:-dev}"
ALLOW_SKIP_DEV_CHECK="${ALLOW_SKIP_DEV_CHECK:-false}"
FORCE_STAGING_DEPLOY="${FORCE_STAGING_DEPLOY:-false}"
ALLOW_LOCAL_STAGING_DEPLOY="${ALLOW_LOCAL_STAGING_DEPLOY:-false}"

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

require_command() {
  local command_name="$1"
  command -v "${command_name}" >/dev/null 2>&1 || fail "Missing required command: ${command_name}"
}

aws_cli() {
  aws --profile "${AWS_PROFILE_NAME}" "$@"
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

usage() {
  cat <<'USAGE'
Usage:
  REGION=me-south-1 scripts/staging_deploy.sh

Required:
  (none in interactive mode; API_ID can be auto-detected)

Optional:
  API_ID              API Gateway REST API id (auto-detected when omitted)
  REGION              AWS region (defaults to AWS_REGION/AWS_DEFAULT_REGION/profile region)
  SUBMITTER_FUNCTION  Submitter Lambda name (default: generate-spa)
  WORKER_FUNCTION     Worker Lambda name (default: generate-spa-worker)
  STAGING_ALIAS_NAME  Staging alias/stage name (default: staging)
  STAGING_S3_KEY_PREFIX
                     S3 key namespace for staging deploys (default: STAGING_ALIAS_NAME)
  DEV_ALIAS_NAME      Dev alias name used for freshness check (default: dev)
  RELEASE_SUMMARY     Description suffix for AWS publish/deploy metadata
  ALLOW_SKIP_DEV_CHECK
                     true/false allow staging deploy when dev alias image does
                     not include current commit in non-interactive mode
                     (default: false)
  FORCE_STAGING_DEPLOY
                     true/false skip dev freshness check entirely
                     (default: false)
  ALLOW_LOCAL_STAGING_DEPLOY
                     true/false allow staging deploy when branch has local
                     uncommitted/unpushed changes, is behind upstream, or has
                     no upstream in non-interactive mode (default: false)
USAGE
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

resolve_api_id_from_current_staging_integration() {
  local rest_api_ids=""
  local rest_api_id=""
  local proxy_resource_id=""
  local integration_uri=""
  local matches=()
  local expected_fragment=":function:${SUBMITTER_FUNCTION}:${STAGING_ALIAS_NAME}/invocations"

  rest_api_ids="$(
    aws_cli apigateway get-rest-apis \
      --no-cli-pager \
      --region "${REGION}" \
      --query 'items[].id' \
      --output text 2>/dev/null || true
  )"
  if [[ -z "${rest_api_ids}" || "${rest_api_ids}" == "None" ]]; then
    return 1
  fi

  for rest_api_id in ${rest_api_ids}; do
    if ! aws_cli apigateway get-stage \
      --no-cli-pager \
      --rest-api-id "${rest_api_id}" \
      --stage-name "${STAGING_ALIAS_NAME}" \
      --region "${REGION}" >/dev/null 2>&1; then
      continue
    fi

    proxy_resource_id="$(
      aws_cli apigateway get-resources \
        --no-cli-pager \
        --rest-api-id "${rest_api_id}" \
        --region "${REGION}" \
        --query "items[?path=='/{proxy+}'].id | [0]" \
        --output text 2>/dev/null || true
    )"
    if [[ -z "${proxy_resource_id}" || "${proxy_resource_id}" == "None" ]]; then
      continue
    fi

    integration_uri="$(
      aws_cli apigateway get-integration \
        --no-cli-pager \
        --rest-api-id "${rest_api_id}" \
        --resource-id "${proxy_resource_id}" \
        --http-method ANY \
        --region "${REGION}" \
        --query 'uri' \
        --output text 2>/dev/null || true
    )"
    if [[ "${integration_uri}" == *"${expected_fragment}"* ]]; then
      matches+=("${rest_api_id}")
    fi
  done

  if [[ "${#matches[@]}" -eq 1 ]]; then
    API_ID="${matches[0]}"
    echo "Auto-detected API_ID=${API_ID} from current ${STAGING_ALIAS_NAME} integration."
    return 0
  fi

  if [[ "${#matches[@]}" -gt 1 ]]; then
    if [[ -t 0 ]]; then
      echo "Found multiple API Gateway matches for ${SUBMITTER_FUNCTION}:${STAGING_ALIAS_NAME}: ${matches[*]}"
      read -r -p "API Gateway REST API id [${matches[0]}]: " API_ID
      API_ID="${API_ID:-${matches[0]}}"
      echo "Selected API_ID=${API_ID}."
      return 0
    fi
  fi

  return 1
}

confirm_skip_dev_check() {
  local reason="$1"

  if [[ "${ALLOW_SKIP_DEV_CHECK}" == "true" ]]; then
    echo "ALLOW_SKIP_DEV_CHECK=true, continuing despite: ${reason}"
    return 0
  fi

  echo "WARNING: ${reason}"
  if [[ -t 0 ]]; then
    local answer=""
    read -r -p "Continue with staging deploy anyway? [y/N]: " answer
    if [[ "${answer}" =~ ^[Yy]$ ]]; then
      return 0
    fi
  fi

  fail "Aborted staging deploy because dev alias is not up to date. Run scripts/dev_deploy.sh first, or set ALLOW_SKIP_DEV_CHECK=true to override."
}

confirm_local_staging_deploy() {
  local reason="$1"

  if [[ "${ALLOW_LOCAL_STAGING_DEPLOY}" == "true" ]]; then
    echo "ALLOW_LOCAL_STAGING_DEPLOY=true, continuing despite: ${reason}"
    return 0
  fi

  echo "WARNING: ${reason}"
  echo "Run scripts/dev_deploy.sh first, then retry staging deploy."
  if [[ -t 0 ]]; then
    local answer=""
    read -r -p "Continue with staging deploy anyway? [y/N]: " answer
    if [[ "${answer}" =~ ^[Yy]$ ]]; then
      return 0
    fi
  fi

  fail "Aborted staging deploy due to git state. Run scripts/dev_deploy.sh first, or set ALLOW_LOCAL_STAGING_DEPLOY=true."
}

enforce_staging_git_state() {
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
    confirm_local_staging_deploy "working tree has uncommitted changes"
  fi

  if upstream_ref="$(git rev-parse --abbrev-ref --symbolic-full-name "@{u}" 2>/dev/null)"; then
    read -r behind_count ahead_count < <(git rev-list --left-right --count "${upstream_ref}...HEAD")
    echo "Staging git status for ${branch_name} vs ${upstream_ref}: ahead=${ahead_count}, behind=${behind_count}, dirty=${dirty_tree}"
    if [[ "${ahead_count}" -gt 0 ]]; then
      confirm_local_staging_deploy "${branch_name} has ${ahead_count} unpushed commit(s)"
    fi
    if [[ "${behind_count}" -gt 0 ]]; then
      confirm_local_staging_deploy "${branch_name} is ${behind_count} commit(s) behind ${upstream_ref}"
    fi
  else
    echo "Staging git status for ${branch_name}: no upstream configured, dirty=${dirty_tree}"
    confirm_local_staging_deploy "${branch_name} has no upstream configured"
  fi
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

require_command "aws"
require_command "git"
require_command "jq"

if [[ -z "${REGION}" ]]; then
  REGION="$(aws_cli configure get region 2>/dev/null || true)"
fi
if [[ -z "${REGION}" ]]; then
  fail "AWS region is not configured. Set REGION, AWS_REGION, or AWS_DEFAULT_REGION."
fi
enforce_staging_git_state

if ! aws_cli sts get-caller-identity --no-cli-pager >/dev/null 2>&1; then
  if [[ -t 0 ]]; then
    echo "No active AWS session. Trying aws login..."
    aws_cli login
  else
    fail "No active AWS session. Run aws login (or configure credentials) and retry."
  fi
fi

if is_blank "${API_ID}"; then
  resolve_api_id_from_current_staging_integration || true
fi
prompt_required_var "API_ID" "API Gateway REST API id: "
validate_api_id "${API_ID}"

account_id="$(
  aws_cli sts get-caller-identity \
    --no-cli-pager \
    --query 'Account' \
    --output text
)"

commit_sha="$(git rev-parse --short=8 HEAD)"
timestamp="$(date +%Y%m%d-%H%M)"
tag="staging-${timestamp}-${commit_sha}"
release_description="${tag} - ${RELEASE_SUMMARY}"

if [[ "${FORCE_STAGING_DEPLOY}" != "true" ]]; then
  dev_image_uri="$(
    aws_cli lambda get-function \
      --no-cli-pager \
      --function-name "${SUBMITTER_FUNCTION}:${DEV_ALIAS_NAME}" \
      --region "${REGION}" \
      --query 'Code.ImageUri' \
      --output text 2>/dev/null || true
  )"
  if [[ -z "${dev_image_uri}" || "${dev_image_uri}" == "None" ]]; then
    confirm_skip_dev_check "could not resolve image URI for ${SUBMITTER_FUNCTION}:${DEV_ALIAS_NAME}"
  elif [[ "${dev_image_uri}" != *"${commit_sha}"* ]]; then
    confirm_skip_dev_check "${SUBMITTER_FUNCTION}:${DEV_ALIAS_NAME} image does not include commit ${commit_sha}"
  else
    echo "Dev freshness check passed: ${SUBMITTER_FUNCTION}:${DEV_ALIAS_NAME} image includes commit ${commit_sha}."
  fi
else
  echo "FORCE_STAGING_DEPLOY=true, skipping dev freshness check."
fi

echo "Deploying image tag: ${tag}"
TAG="${tag}" scripts/deploy.sh

echo "Waiting for Lambda code updates to finish..."
aws_cli lambda wait function-updated \
  --no-cli-pager \
  --function-name "${SUBMITTER_FUNCTION}" \
  --region "${REGION}"
aws_cli lambda wait function-updated \
  --no-cli-pager \
  --function-name "${WORKER_FUNCTION}" \
  --region "${REGION}"

echo "Setting S3_KEY_PREFIX=${STAGING_S3_KEY_PREFIX} on ${STAGING_ALIAS_NAME} target version..."
upsert_s3_key_prefix "${SUBMITTER_FUNCTION}" "${STAGING_S3_KEY_PREFIX}"
upsert_s3_key_prefix "${WORKER_FUNCTION}" "${STAGING_S3_KEY_PREFIX}"
aws_cli lambda wait function-updated \
  --no-cli-pager \
  --function-name "${SUBMITTER_FUNCTION}" \
  --region "${REGION}"
aws_cli lambda wait function-updated \
  --no-cli-pager \
  --function-name "${WORKER_FUNCTION}" \
  --region "${REGION}"

echo "Publishing Lambda versions..."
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

echo "Updating Lambda aliases: ${STAGING_ALIAS_NAME}"
upsert_alias "${SUBMITTER_FUNCTION}" "${STAGING_ALIAS_NAME}" "${submitter_version}" "${release_description}"
upsert_alias "${WORKER_FUNCTION}" "${STAGING_ALIAS_NAME}" "${worker_version}" "${release_description}"

statement_id="apigw-${API_ID}-${STAGING_ALIAS_NAME}"
source_arn="arn:aws:execute-api:${REGION}:${account_id}:${API_ID}/*/*/*"
set +e
aws_cli lambda add-permission \
  --no-cli-pager \
  --function-name "${SUBMITTER_FUNCTION}:${STAGING_ALIAS_NAME}" \
  --statement-id "${statement_id}" \
  --action lambda:InvokeFunction \
  --principal apigateway.amazonaws.com \
  --source-arn "${source_arn}" \
  --region "${REGION}" >/dev/null 2>/tmp/lambda_add_permission_err
permission_exit=$?
set -e
if [[ "${permission_exit}" -ne 0 ]]; then
  if grep -q "ResourceConflictException" /tmp/lambda_add_permission_err; then
    echo "Lambda invoke permission already exists for ${SUBMITTER_FUNCTION}:${STAGING_ALIAS_NAME}."
  else
    cat /tmp/lambda_add_permission_err >&2
    fail "Failed to add Lambda invoke permission for API Gateway."
  fi
fi

proxy_resource_id="$(
  aws_cli apigateway get-resources \
    --no-cli-pager \
    --rest-api-id "${API_ID}" \
    --region "${REGION}" \
    --query "items[?path=='/{proxy+}'].id | [0]" \
    --output text
)"
if [[ -z "${proxy_resource_id}" || "${proxy_resource_id}" == "None" ]]; then
  fail "Could not find API Gateway resource /{proxy+} in API_ID=${API_ID}."
fi

submitter_arn="$(
  aws_cli lambda get-function \
    --no-cli-pager \
    --function-name "${SUBMITTER_FUNCTION}" \
    --region "${REGION}" \
    --query 'Configuration.FunctionArn' \
    --output text
)"
apigw_uri="arn:aws:apigateway:${REGION}:lambda:path/2015-03-31/functions/${submitter_arn}:${STAGING_ALIAS_NAME}/invocations"

echo "Updating API Gateway integration to alias ${STAGING_ALIAS_NAME}"
aws_cli apigateway update-integration \
  --no-cli-pager \
  --rest-api-id "${API_ID}" \
  --resource-id "${proxy_resource_id}" \
  --http-method ANY \
  --region "${REGION}" \
  --patch-operations "op=replace,path=/uri,value=${apigw_uri}" >/dev/null

echo "Deploying API Gateway stage ${STAGING_ALIAS_NAME}"
aws_cli apigateway create-deployment \
  --no-cli-pager \
  --rest-api-id "${API_ID}" \
  --stage-name "${STAGING_ALIAS_NAME}" \
  --description "${release_description}" \
  --region "${REGION}" >/dev/null

echo "Staging deploy complete:"
echo "- ${SUBMITTER_FUNCTION}:${STAGING_ALIAS_NAME} -> ${submitter_version}"
echo "- ${WORKER_FUNCTION}:${STAGING_ALIAS_NAME} -> ${worker_version}"
echo "- API Gateway ${API_ID} stage ${STAGING_ALIAS_NAME} deployed (${release_description})"
