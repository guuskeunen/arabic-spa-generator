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

require_command "aws"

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
if [[ -z "${IMAGE_TAG}" ]]; then
  fail "IMAGE_TAG is required."
fi

if ! aws sts get-caller-identity --no-cli-pager >/dev/null 2>&1; then
  if [[ -t 0 ]]; then
    echo "No active AWS session. Trying aws login..."
    aws login
  else
    fail "No active AWS session. Run aws login (or configure credentials) and retry."
  fi
fi

if [[ -z "${ACCOUNT_ID}" ]]; then
  ACCOUNT_ID="$(aws sts get-caller-identity --no-cli-pager --query Account --output text 2>/dev/null || true)"
fi
if [[ -z "${ACCOUNT_ID}" || "${ACCOUNT_ID}" == "None" ]]; then
  fail "ACCOUNT_ID is not set and could not be resolved via STS."
fi
if [[ -z "${ECR_REGISTRY}" ]]; then
  ECR_REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"
fi

aws lambda get-function --no-cli-pager --function-name "${SUBMITTER_FUNCTION}" --region "${REGION}" >/dev/null
aws lambda get-function --no-cli-pager --function-name "${WORKER_FUNCTION}" --region "${REGION}" >/dev/null
aws lambda get-alias --no-cli-pager --function-name "${SUBMITTER_FUNCTION}" --name "${PROD_ALIAS_NAME}" --region "${REGION}" >/dev/null
aws lambda get-alias --no-cli-pager --function-name "${WORKER_FUNCTION}" --name "${PROD_ALIAS_NAME}" --region "${REGION}" >/dev/null

image_digest="$(
  aws ecr describe-images \
    --no-cli-pager \
    --repository-name "${IMAGE_NAME}" \
    --image-ids "imageTag=${IMAGE_TAG}" \
    --region "${REGION}" \
    --query 'imageDetails[0].imageDigest' \
    --output text 2>/dev/null || true
)"
if [[ -z "${image_digest}" || "${image_digest}" == "None" ]]; then
  fail "Image tag not found in ECR: ${ECR_REGISTRY}/${IMAGE_NAME}:${IMAGE_TAG}"
fi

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

aws apigateway get-integration \
  --no-cli-pager \
  --rest-api-id "${API_ID}" \
  --resource-id "${proxy_resource_id}" \
  --http-method ANY \
  --region "${REGION}" >/dev/null

echo "AWS preflight passed."
