#!/usr/bin/env bash
set -Eeuo pipefail

REGION="${REGION:-${AWS_REGION:-${AWS_DEFAULT_REGION:-}}}"
API_ID="${API_ID:-}"
IMAGE_TAG="${IMAGE_TAG:-}"
IMAGE_NAME="${IMAGE_NAME:-arabic-spa-generator}"
ACCOUNT_ID="${ACCOUNT_ID:-}"
ECR_REGISTRY="${ECR_REGISTRY:-}"
SUBMITTER_FUNCTION="${SUBMITTER_FUNCTION:-generate-spa}"
WORKER_FUNCTION="${WORKER_FUNCTION:-generate-spa-worker}"
PROD_ALIAS_NAME="${PROD_ALIAS_NAME:-prod}"
PROD_S3_KEY_PREFIX="${PROD_S3_KEY_PREFIX:-${PROD_ALIAS_NAME}}"

PREV_SUBMITTER_ALIAS_VERSION=""
PREV_WORKER_ALIAS_VERSION=""
SUBMITTER_VERSION=""
WORKER_VERSION=""
CURRENT_STEP="initialization"

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

require_command() {
  local command_name="$1"
  command -v "${command_name}" >/dev/null 2>&1 || fail "Missing required command: ${command_name}"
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

upsert_s3_key_prefix() {
  local function_name="$1"
  local prefix="$2"
  local current_env_json=""
  local merged_vars_json=""
  local environment_payload=""

  current_env_json="$(
    aws lambda get-function-configuration \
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

  aws lambda update-function-configuration \
    --no-cli-pager \
    --function-name "${function_name}" \
    --region "${REGION}" \
    --environment "${environment_payload}" >/dev/null
}

on_error() {
  local line="$1"
  local cmd="$2"
  local code="$3"

  echo >&2
  echo "AWS apply failed." >&2
  echo "Step: ${CURRENT_STEP}" >&2
  echo "Exit code: ${code}" >&2
  echo "Line: ${line}" >&2
  echo "Command: ${cmd}" >&2

  if [[ -n "${PREV_SUBMITTER_ALIAS_VERSION}" || -n "${PREV_WORKER_ALIAS_VERSION}" ]]; then
    echo >&2
    echo "Rollback hints (if alias changes already happened):" >&2
    if [[ -n "${PREV_SUBMITTER_ALIAS_VERSION}" ]]; then
      echo "aws lambda update-alias --function-name ${SUBMITTER_FUNCTION} --name ${PROD_ALIAS_NAME} --function-version ${PREV_SUBMITTER_ALIAS_VERSION} --region ${REGION}" >&2
    fi
    if [[ -n "${PREV_WORKER_ALIAS_VERSION}" ]]; then
      echo "aws lambda update-alias --function-name ${WORKER_FUNCTION} --name ${PROD_ALIAS_NAME} --function-version ${PREV_WORKER_ALIAS_VERSION} --region ${REGION}" >&2
    fi
  fi
}

trap 'on_error "$LINENO" "$BASH_COMMAND" "$?"' ERR

require_command "jq"

if [[ -z "${VERSION:-}" ]]; then
  fail "VERSION is required."
fi
if [[ -z "${RELEASE_DESCRIPTION:-}" ]]; then
  fail "RELEASE_DESCRIPTION is required."
fi
if [[ -z "${IMAGE_TAG}" ]]; then
  fail "IMAGE_TAG is required."
fi
if [[ -z "${REGION}" ]]; then
  REGION="$(aws configure get region 2>/dev/null || true)"
fi
if [[ -z "${REGION}" ]]; then
  fail "AWS region is not configured. Set REGION, AWS_REGION, or AWS_DEFAULT_REGION."
fi
if [[ -z "${API_ID}" ]]; then
  fail "API_ID is required."
fi
validate_api_id "${API_ID}"
if [[ -z "${ACCOUNT_ID}" ]]; then
  ACCOUNT_ID="$(aws sts get-caller-identity --no-cli-pager --query Account --output text 2>/dev/null || true)"
fi
if [[ -z "${ACCOUNT_ID}" || "${ACCOUNT_ID}" == "None" ]]; then
  fail "ACCOUNT_ID is not set and could not be resolved via STS."
fi
if [[ -z "${ECR_REGISTRY}" ]]; then
  ECR_REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"
fi
IMAGE_URI="${ECR_REGISTRY}/${IMAGE_NAME}:${IMAGE_TAG}"

CURRENT_STEP="capture current alias versions"
PREV_SUBMITTER_ALIAS_VERSION="$(
  aws lambda get-alias \
    --no-cli-pager \
    --function-name "${SUBMITTER_FUNCTION}" \
    --name "${PROD_ALIAS_NAME}" \
    --region "${REGION}" \
    --query 'FunctionVersion' \
    --output text
)"
PREV_WORKER_ALIAS_VERSION="$(
  aws lambda get-alias \
    --no-cli-pager \
    --function-name "${WORKER_FUNCTION}" \
    --name "${PROD_ALIAS_NAME}" \
    --region "${REGION}" \
    --query 'FunctionVersion' \
    --output text
)"

CURRENT_STEP="promote existing image and update Lambda code"
aws lambda update-function-code \
  --no-cli-pager \
  --function-name "${SUBMITTER_FUNCTION}" \
  --image-uri "${IMAGE_URI}" \
  --region "${REGION}" >/dev/null
aws lambda update-function-code \
  --no-cli-pager \
  --function-name "${WORKER_FUNCTION}" \
  --image-uri "${IMAGE_URI}" \
  --region "${REGION}" >/dev/null
aws lambda wait function-updated \
  --no-cli-pager \
  --function-name "${SUBMITTER_FUNCTION}" \
  --region "${REGION}"
aws lambda wait function-updated \
  --no-cli-pager \
  --function-name "${WORKER_FUNCTION}" \
  --region "${REGION}"

CURRENT_STEP="set S3_KEY_PREFIX in Lambda configuration"
echo "Setting S3_KEY_PREFIX=${PROD_S3_KEY_PREFIX} for production release..."
upsert_s3_key_prefix "${SUBMITTER_FUNCTION}" "${PROD_S3_KEY_PREFIX}"
upsert_s3_key_prefix "${WORKER_FUNCTION}" "${PROD_S3_KEY_PREFIX}"
aws lambda wait function-updated \
  --no-cli-pager \
  --function-name "${SUBMITTER_FUNCTION}" \
  --region "${REGION}"
aws lambda wait function-updated \
  --no-cli-pager \
  --function-name "${WORKER_FUNCTION}" \
  --region "${REGION}"

CURRENT_STEP="publish Lambda versions"
SUBMITTER_VERSION="$(
  aws lambda publish-version \
    --no-cli-pager \
    --function-name "${SUBMITTER_FUNCTION}" \
    --description "${RELEASE_DESCRIPTION}" \
    --region "${REGION}" \
    --query 'Version' \
    --output text
)"
WORKER_VERSION="$(
  aws lambda publish-version \
    --no-cli-pager \
    --function-name "${WORKER_FUNCTION}" \
    --description "${RELEASE_DESCRIPTION}" \
    --region "${REGION}" \
    --query 'Version' \
    --output text
)"

CURRENT_STEP="update Lambda prod aliases"
aws lambda update-alias \
  --no-cli-pager \
  --function-name "${SUBMITTER_FUNCTION}" \
  --name "${PROD_ALIAS_NAME}" \
  --function-version "${SUBMITTER_VERSION}" \
  --description "${RELEASE_DESCRIPTION}" \
  --region "${REGION}" >/dev/null
aws lambda update-alias \
  --no-cli-pager \
  --function-name "${WORKER_FUNCTION}" \
  --name "${PROD_ALIAS_NAME}" \
  --function-version "${WORKER_VERSION}" \
  --description "${RELEASE_DESCRIPTION}" \
  --region "${REGION}" >/dev/null

CURRENT_STEP="update API Gateway integration to prod alias"
proxy_resource_id="$(
  aws apigateway get-resources \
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
  aws lambda get-function \
    --no-cli-pager \
    --function-name "${SUBMITTER_FUNCTION}" \
    --region "${REGION}" \
    --query 'Configuration.FunctionArn' \
    --output text
)"
apigw_uri="arn:aws:apigateway:${REGION}:lambda:path/2015-03-31/functions/${submitter_arn}:${PROD_ALIAS_NAME}/invocations"

aws apigateway update-integration \
  --no-cli-pager \
  --rest-api-id "${API_ID}" \
  --resource-id "${proxy_resource_id}" \
  --http-method ANY \
  --region "${REGION}" \
  --patch-operations "op=replace,path=/uri,value=${apigw_uri}" >/dev/null

CURRENT_STEP="deploy API Gateway stage"
aws apigateway create-deployment \
  --no-cli-pager \
  --rest-api-id "${API_ID}" \
  --stage-name "${PROD_ALIAS_NAME}" \
  --description "${RELEASE_DESCRIPTION}" \
  --region "${REGION}" >/dev/null

CURRENT_STEP="completed"
echo "Release deploy complete:"
echo "- image promoted: ${IMAGE_URI}"
echo "- ${SUBMITTER_FUNCTION}:${PROD_ALIAS_NAME} ${PREV_SUBMITTER_ALIAS_VERSION} -> ${SUBMITTER_VERSION}"
echo "- ${WORKER_FUNCTION}:${PROD_ALIAS_NAME} ${PREV_WORKER_ALIAS_VERSION} -> ${WORKER_VERSION}"
echo "- API Gateway ${API_ID} stage ${PROD_ALIAS_NAME} deployed (${RELEASE_DESCRIPTION})"
