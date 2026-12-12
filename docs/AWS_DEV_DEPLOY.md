# AWS Dev Deploy (CLI)

This describes how to push the current repo to AWS for development using the CLI.
Run from the repo root.

## Prereqs

- AWS CLI configured (SSO or access keys).
- Docker with buildx enabled.
- Access to the ECR repo and Lambda functions.

## Deploy Steps

1. Run the dev deploy script (handles login, build/push, and Lambda updates).
   - Uses a tag like `dev-YYYYMMDD-HHMM-<commit_sha>`.
   - Sets `S3_KEY_PREFIX=dev` by default.
   - Publishes new Lambda versions and points `dev` aliases to those versions.

   ```bash
   REGION=me-south-1 \
   scripts/dev_deploy.sh
   ```

2. Verify the dev API responds:

   ```bash
   API_BASE_URL="https://<api-id>.execute-api.<region>.amazonaws.com"
   curl -X POST "${API_BASE_URL}/dev/generate-spa" \
     -H "x-api-key: <YOUR_API_KEY>" \
     -H "Content-Type: application/json" \
     -d @request.json
   ```

## Promote To Staging

When dev is ready for frontend validation, deploy staging:

```bash
REGION=me-south-1 \
scripts/staging_deploy.sh
```

By default, this sets `S3_KEY_PREFIX=staging`. Override with
`STAGING_S3_KEY_PREFIX=<value>` when needed.

If omitted, `API_ID` is auto-detected from the current `staging` API Gateway
integration that points to `generate-spa:staging`.

By default, staging deploy validates dev freshness:

- It checks whether `generate-spa:dev` image URI includes current commit SHA.
- If mismatched, interactive runs prompt for confirmation.
- Non-interactive runs fail unless `ALLOW_SKIP_DEV_CHECK=true`.
- `FORCE_STAGING_DEPLOY=true` skips the dev freshness check entirely.

Example override:

```bash
REGION=me-south-1 \
API_ID=<api-id> \
ALLOW_SKIP_DEV_CHECK=true \
scripts/staging_deploy.sh
```

Then verify staging:

```bash
API_BASE_URL="https://<api-id>.execute-api.<region>.amazonaws.com"
curl -X POST "${API_BASE_URL}/staging/generate-spa" \
  -H "x-api-key: <YOUR_API_KEY>" \
  -H "Content-Type: application/json" \
  -d @request.json
```

## Notes

- Worker Lambda must use image command override `app.worker.sqs_handler`.
- SQS batch size should be 1 and visibility timeout should exceed worker runtime.
- API Gateway uses a `{proxy+}` root resource for all stages (`dev`, `staging`,
and `prod`). Staging deploys update the same `{proxy+}` integration and deploy
the `staging` stage snapshot.
- Each Lambda uses three aliases: `dev`, `staging`, and `prod`.
