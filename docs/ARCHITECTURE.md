# Architecture Overview

This document explains how the system works end-to-end, with emphasis on the AWS
components and data flow.

## High-Level Flow

1. Client sends `POST /generate-spa` to the API (API Gateway -> submitter Lambda).
2. Submitter validates the API key and enqueues a job in SQS.
3. Worker Lambda (SQS trigger) consumes the job, generates the PDF, and uploads
to S3.
4. Worker posts a callback to `options.callback_url` with the presigned download
URL.

## AWS Components

## API Gateway

- Receives `POST /generate-spa`.
- Also serves template-management endpoints (`/templates`).
- Integrates with the **submitter Lambda**.
- Returns quickly with `{status: "queued", job_id: "..."}`.
- Stages: `dev`, `staging`, and `prod` (same `{proxy+}` resource routes to the Lambda).
- The `{proxy+}` resource does not choose the alias. Alias mapping is done in the
  API Gateway integration/route configuration per stage.

## Inbound Source IP Allowlist

- Current posture: inbound source IP allowlist is enforced at AWS WAF in front
  of API Gateway.
- Purpose:
  - allow Salesforce org egress CIDRs during pilot
  - allow internal engineering access via office/VPN egress CIDRs
- Callback host allowlist (`CALLBACK_URL_ALLOWED_HOSTS`) is a separate
  application-level control and does not replace WAF source-IP controls.
- Planned transition:
  - Salesforce-specific source IP allowlist is expected to be removed after JWT
    auth rollout.
  - Internal office/VPN egress CIDR allowlist may remain as an operational
    guardrail for backend engineering access.

## Submitter Lambda (API entrypoint)

- Handler: `app.main.handler` (container image default).
- Responsibility: validate API key, enqueue SQS message.
- Environment variables:

  - `API_KEY`
  - `API_KEY_DDB_TABLE` (recommended)
  - `API_KEY_DDB_PARTITION_KEY` (optional, default `api_key`)
  - `API_KEY_DDB_KEY_MODE` (`raw` or `sha256`)
  - `CALLBACK_URL_ALLOWED_HOSTS` (optional callback host allowlist)
  - `SQS_QUEUE_URL`
  - `S3_BUCKET`
  - `S3_BUCKET_REGION` (recommended)
  - `S3_KEY_PREFIX` (optional, prepended before `templates*` and `generated/`)
- Authorization model:
  - API keys are checked from `x-api-key`.
  - Each DynamoDB key policy includes `env` (`dev`, `staging`, or `prod`) and
must match the API Gateway stage.
  - Per-key allowlists enforce `allowed_customer_ids` and `allowed_paths`.
  - `API_KEY` fallback is only for local/dev workflows; it is disabled for
    `staging`/`prod` stage requests.
  - Operational procedures (create/rotate/revoke): `docs/OPERATIONS_API_KEYS.md`.
  - Monitoring and alert baseline: `docs/OPERATIONS_MONITORING.md`.
  - Error behavior:
    - `401` for missing/invalid/inactive key
    - `403` for wrong environment, unauthorized path, or unauthorized customer

## SQS Queue

- Holds job messages from the submitter.
- Message payload contains:

  - `job_id`
  - full request payload
  - `callback_url`

## Worker Lambda (SQS trigger)

- Handler: `app.worker.sqs_handler` (set via Image configuration -> Command).
- Responsibility:

  - Generate the PDF using the template + text instructions.
  - Upload to S3.
  - Create a presigned URL.
  - POST callback with the result.
  - Note: generation currently supports `.pdf` templates only.
- Environment variables:

  - `S3_BUCKET`
  - `S3_BUCKET_REGION` (recommended)
  - `S3_KEY_PREFIX` (optional, prepended before `templates*` and `generated/`)
  - `CALLBACK_URL_ALLOWED_HOSTS` (optional callback host allowlist)

## S3 Bucket

- Stores pending uploads under `<s3_key_prefix>/templates-pending/` first.
- `GET /templates/{customer_id}/{template_id}/status` validates pending uploads
  (magic bytes/content signature) and promotes valid uploads into
  `<s3_key_prefix>/templates/`.
- Rejected uploads are moved into `<s3_key_prefix>/templates-quarantine/` with
rejection reason metadata for status reporting.
- Lifecycle policy recommendations:
  - expire `<s3_key_prefix>/templates-pending/` objects after `1 day`
  (cleanup abandoned uploads)
  - expire `<s3_key_prefix>/templates-quarantine/` objects after `14 days`
- Stores generated PDFs under `<s3_key_prefix>/generated/`.
- If no `S3_KEY_PREFIX` is configured, keys are unprefixed.
- Presigned URLs are returned to clients via the callback.
- URL format:

  - `https://<bucket>.s3.<region>.amazonaws.com/<key>`
- Auto deletes generated PDFs after 1 day by default

## CloudTrail (AWS Audit Plane)

- CloudTrail records AWS API activity for this stack (for example: IAM changes,
Lambda updates, S3 policy edits).
- It is not the primary source for business flow debugging (job payload,
callback content, PDF generation behavior).
- CloudTrail logs are delivered to S3 and optionally to CloudWatch Logs for
operational search/alerting.
- Recommended for pilot:
  - management events enabled (`Read` + `Write`)
  - data events disabled unless explicitly needed (cost control)

## Callback (Client Webhook)

- The worker posts to `options.callback_url`.
- Callback URL policy:
  - HTTPS only (`http` is rejected)
  - localhost and private/link-local/reserved IP targets are rejected
  - optional host allowlist via `CALLBACK_URL_ALLOWED_HOSTS`
- Success payload:

  ```json
  {
    "status": "done",
    "job_id": "...",
    "download_url": "https://<bucket>.s3.<region>.amazonaws.com/<key>",
    "expires_in": 86400,
    "warnings": []
  }
  ```

- Error payload:

  ```json
  {
    "status": "failed",
    "job_id": "...",
    "error": "..."
  }
  ```

## Why Async?

API Gateway has a hard ~29s timeout. Large PDFs can exceed this. The async
pipeline avoids that by returning quickly and finishing work in the worker.

## IAM Permissions (Minimum)

Submitter Lambda role:

- `sqs:SendMessage` on the queue.

Worker Lambda role:

- `sqs:ReceiveMessage`, `sqs:DeleteMessage` (managed by the SQS trigger)
- `s3:PutObject`, `s3:GetObject` on `arn:aws:s3:::<bucket>/*`

## Local Development

- Local server runs only the submitter API (`POST /generate-spa`).
- For local testing, set `SQS_QUEUE_URL` in `.env`.
- The worker runs in AWS (SQS trigger).

## Troubleshooting

- No callback received:

  - Check worker Lambda logs (CloudWatch).
  - Ensure SQS trigger is attached and enabled.
  - Ensure `callback_url` is public HTTPS.
  - Confirm worker has `S3_BUCKET` and `S3_BUCKET_REGION`.

- S3 region errors:

  - Set `S3_BUCKET_REGION` explicitly.
