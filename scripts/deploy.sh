#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'USAGE'
Usage:
  TAG=dev scripts/deploy.sh
  TAG=1.2.3 scripts/deploy.sh --release

Optional env vars:
  REGION              AWS region (defaults to REGION/AWS_REGION/AWS_DEFAULT_REGION/profile region)
  ACCOUNT_ID          AWS account id for ECR registry derivation
  ECR_REGISTRY        Full ECR registry host (default: <account>.dkr.ecr.<region>.amazonaws.com)
  IMAGE_NAME          ECR image repo name (default: arabic-spa-generator)
  SUBMITTER_FUNCTION  Submitter Lambda function name (default: generate-spa)
  WORKER_FUNCTION     Worker Lambda function name (default: generate-spa-worker)
  WORKER_HANDLER      Worker image command handler (default: app.worker.sqs_handler)
USAGE
  exit 0
fi

if [[ -z "${TAG:-}" ]]; then
  echo "ERROR: TAG is required (e.g. TAG=1.2.3 or TAG=dev)." >&2
  exit 1
fi

RELEASE_MODE="false"
for arg in "$@"; do
  if [[ "${arg}" == "--release" ]]; then
    RELEASE_MODE="true"
  fi
done

if [[ "${TAG}" == "prod" || "${TAG}" == "latest" ]]; then
  echo "ERROR: TAG=${TAG} is not allowed for a release. Use a semantic version tag (e.g. 1.2.3)." >&2
  exit 1
fi

if [[ "${RELEASE_MODE}" == "true" ]]; then
  if [[ ! "${TAG}" =~ ^v?[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "ERROR: Release tag must be semantic version (e.g. 1.2.3)." >&2
    exit 1
  fi
fi

IMAGE_NAME="${IMAGE_NAME:-arabic-spa-generator}"
SUBMITTER_FUNCTION="${SUBMITTER_FUNCTION:-generate-spa}"
WORKER_FUNCTION="${WORKER_FUNCTION:-generate-spa-worker}"
WORKER_HANDLER="${WORKER_HANDLER:-app.worker.sqs_handler}"

AWS_PAGER=""
export AWS_PAGER

AWS_PROFILE_NAME="${AWS_PROFILE:-deploy}"
AWS_PROFILE_ARGS=(--profile "${AWS_PROFILE_NAME}")
echo "Using AWS profile: ${AWS_PROFILE_NAME}"

aws_cli() {
  aws "${AWS_PROFILE_ARGS[@]}" "$@"
}

retry_update_function_code() {
  local function_name="$1"
  local image_uri="$2"
  local attempts=3
  local attempt=1
  local sleep_seconds=5
  local err_file

  err_file="$(mktemp)"
  while (( attempt <= attempts )); do
    if aws_cli lambda update-function-code \
      --no-cli-pager \
      --function-name "${function_name}" \
      --image-uri "${image_uri}" \
      --region "${REGION}" >/dev/null 2>"${err_file}"; then
      rm -f "${err_file}"
      return 0
    fi

    echo "update-function-code failed for ${function_name} (attempt ${attempt}/${attempts})."
    cat "${err_file}" >&2

    if (( attempt == attempts )); then
      rm -f "${err_file}"
      return 1
    fi

    echo "Retrying in ${sleep_seconds}s..."
    sleep "${sleep_seconds}"
    attempt=$((attempt + 1))
    sleep_seconds=$((sleep_seconds * 2))
  done

  rm -f "${err_file}"
  return 1
}

resolve_region() {
  if [[ -n "${REGION:-}" ]]; then
    echo "${REGION}"
    return 0
  fi
  if [[ -n "${AWS_REGION:-}" ]]; then
    echo "${AWS_REGION}"
    return 0
  fi
  if [[ -n "${AWS_DEFAULT_REGION:-}" ]]; then
    echo "${AWS_DEFAULT_REGION}"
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

REGION="$(resolve_region)"
ACCOUNT_ID="${ACCOUNT_ID:-$(aws_cli sts get-caller-identity --no-cli-pager --query Account --output text 2>/dev/null || true)}"
if [[ -z "${ACCOUNT_ID}" || "${ACCOUNT_ID}" == "None" ]]; then
  echo "ERROR: ACCOUNT_ID is not set and could not be resolved via STS." >&2
  exit 1
fi
ECR_REGISTRY="${ECR_REGISTRY:-${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com}"

caller_arn="$(aws_cli sts get-caller-identity --no-cli-pager --query Arn --output text 2>/dev/null || true)"
if [[ -n "${caller_arn}" ]]; then
  echo "AWS caller ARN: ${caller_arn}"
fi
if [[ -n "${caller_arn}" && "${caller_arn}" =~ ^arn:aws:iam::[0-9]{12}:root$ ]]; then
  if [[ "${ALLOW_ROOT_DEPLOY:-false}" != "true" ]]; then
    echo "ERROR: Deploying as AWS root is blocked. Use an IAM user/role (for example AWS_PROFILE=deploy)." >&2
    echo "Set ALLOW_ROOT_DEPLOY=true only if you intentionally need a one-off root deploy." >&2
    exit 1
  fi
fi

if ! aws_cli sts get-caller-identity --no-cli-pager >/dev/null 2>&1; then
  echo "Logging in to AWS..."
  aws_cli login
else
  echo "AWS session already active."
fi

echo "Logging Docker into ECR..."
set +e
ecr_password="$(aws_cli ecr get-login-password --region "${REGION}" --no-cli-pager 2> /tmp/ecr_login_err)"
status=$?
set -e
if [[ $status -ne 0 ]]; then
  echo "ERROR: Failed to fetch ECR login token. AWS CLI error:" >&2
  cat /tmp/ecr_login_err >&2
  exit 1
fi
echo "${ecr_password}" | docker login --username AWS --password-stdin "${ECR_REGISTRY}"

IMAGE_URI="${ECR_REGISTRY}/${IMAGE_NAME}:${TAG}"
echo "Target image: ${IMAGE_URI}"

echo "Building and pushing Lambda image (${TAG})..."
docker buildx build --platform linux/amd64 -f Dockerfile.lambda -t "${IMAGE_URI}" --push --provenance=false --sbom=false .

echo "Updating Lambdas to new image..."
retry_update_function_code "${SUBMITTER_FUNCTION}" "${IMAGE_URI}"
retry_update_function_code "${WORKER_FUNCTION}" "${IMAGE_URI}"

echo "Done."
