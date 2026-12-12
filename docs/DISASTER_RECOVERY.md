# Disaster Recovery Runbook

This runbook covers rapid region cutover for the Arabic SPA Generator stack.
Use it when the current region is unavailable or unstable.

## Targets

- RTO: restore API service in backup region as fast as possible.
- RPO: no strict data continuity assumed unless data replication is configured.

## Stack Inventory (Per Region)

- API Gateway REST API (`/<stage>/...` routes)
- Lambda submitter function: `generate-spa`
- Lambda worker function: `generate-spa-worker`
- Lambda aliases: `dev`, `staging`, `prod`
- ECR repository: `arabic-spa-generator`
- SQS queue: worker queue used by submitter (`SQS_QUEUE_URL`)
- S3 bucket for templates/generated PDFs
- DynamoDB table for API key policies: `ApiKeyAuthorizations`
- IAM roles for submitter/worker Lambdas

## Preconditions

- AWS credentials with permissions for ECR, Lambda, API Gateway, SQS, S3,
DynamoDB, IAM read.
- Docker buildx available locally.
- Region chosen and exported:

```bash
export AWS_PROFILE=deploy
export AWS_REGION=<target-region>
export AWS_DEFAULT_REGION=<target-region>
```

## Cutover Steps

1. Push application image to target region ECR.

```bash
TAG=dr-$(date +%Y%m%d-%H%M)-$(git rev-parse --short=8 HEAD)
docker buildx build --platform linux/amd64 -f Dockerfile.lambda \
  -t <account>.dkr.ecr.${AWS_REGION}.amazonaws.com/arabic-spa-generator:${TAG} \
  --push --provenance=false --sbom=false .
```

1. Update Lambda code to the target image.

```bash
IMAGE_URI=<account>.dkr.ecr.${AWS_REGION}.amazonaws.com/arabic-spa-generator:${TAG}
aws lambda update-function-code --function-name generate-spa --image-uri "${IMAGE_URI}" --region "${AWS_REGION}"
aws lambda update-function-code --function-name generate-spa-worker --image-uri "${IMAGE_URI}" --region "${AWS_REGION}"
aws lambda wait function-updated --function-name generate-spa --region "${AWS_REGION}"
aws lambda wait function-updated --function-name generate-spa-worker --region "${AWS_REGION}"
```

1. Ensure worker command override is correct.

```bash
aws lambda update-function-configuration \
  --function-name generate-spa-worker \
  --image-config '{"Command":["app.worker.sqs_handler"]}' \
  --region "${AWS_REGION}"
```

1. Set submitter environment variables.

Required:

- `SQS_QUEUE_URL`
- `S3_BUCKET`
- `S3_BUCKET_REGION`
- `API_KEY_DDB_TABLE`

Optional:

- `API_KEY_DDB_PARTITION_KEY` (default `api_key`)
- `API_KEY_DDB_KEY_MODE` (`raw` or `sha256`)
- `S3_KEY_PREFIX`

1. Set worker environment variables.

Required:

- `S3_BUCKET`
- `S3_BUCKET_REGION`

Optional:

- `S3_KEY_PREFIX`
- `S3_PUT_MAX_ATTEMPTS`
- `S3_PUT_RETRY_BASE_DELAY_SECONDS`
- `AWS_RETRY_MODE`
- `AWS_MAX_ATTEMPTS`
- `S3_ENDPOINT_URL`

1. Ensure SQS event source mapping exists and is enabled for `generate-spa-worker`.

2. Ensure API Gateway stage integrations point to the correct alias
(`dev`, `staging`, `prod`) and deploy stages.

3. Ensure Lambda invoke permissions allow API Gateway stage invocation for each
used alias.

4. Verify DynamoDB API key table in target region contains expected key policies
for active clients and stages.

5. Optional DNS cutover: switch client base URL routing to target region API endpoint.

## Verification Checklist

1. Health endpoint:

```bash
curl -X GET "https://<api-id>.execute-api.${AWS_REGION}.amazonaws.com/dev/health"
```

1. Template presign:

```bash
curl -X POST "https://<api-id>.execute-api.${AWS_REGION}.amazonaws.com/dev/templates" \
  -H "x-api-key: <key>" \
  -H "Content-Type: application/json" \
  -d '{"customer_id":"<customer_id>","template_filename":"dr-test.pdf"}'
```

1. Generate:

```bash
curl -X POST "https://<api-id>.execute-api.${AWS_REGION}.amazonaws.com/dev/generate-spa" \
  -H "x-api-key: <key>" \
  -H "Content-Type: application/json" \
  -d @request.json
```

1. Confirm worker invocation in CloudWatch:

- `/aws/lambda/generate-spa`
- `/aws/lambda/generate-spa-worker`

1. Confirm output object exists in S3 `generated/<customer_id>/...`.
   With env prefixes, this is usually `<s3_key_prefix>/generated/<customer_id>/...`
   (for example `dev/generated/...`, `staging/generated/...`, `prod/generated/...`).

## Common Failure Modes

- Region mismatch between ECR, Lambda, API Gateway, SQS, or DynamoDB.
- Wrong AWS profile (unexpected account/root user).
- `generate-spa-worker` missing command override `app.worker.sqs_handler`.
- Missing submitter env var `S3_BUCKET` causing `/templates` failures.
- Mismatched `S3_KEY_PREFIX` between submitter and worker causing template lookup
  and generation failures across paths.
- Missing/mis-scoped API key records in DynamoDB for the requested stage.
- Missing IAM permissions on deploy user:
  - `apigateway:GET/PATCH/POST`
  - `sqs:GetQueueAttributes`
  - `dynamodb:DescribeTable/PutItem/GetItem` (if managing keys)

## Rollback

1. Keep previous known-good image tag and Lambda version references.
2. Repoint aliases to previous versions if new deployment is unstable.
3. Redeploy API Gateway stage after alias/integration rollback.
4. Confirm health, queue consumption, and S3 output again.

## Operational Notes

- Treat this document as source of truth for emergency cutovers.
- Update it after every migration or major deployment pipeline change.
