# API reference

Full reference for the Arabic SPA Generator API, configuration and deployment.
For the overview, see the [README](../README.md).

Generates Sales & Purchase Agreement PDFs asynchronously from templates. The API
accepts text placement instructions, renders a PDF in a worker Lambda, uploads
to S3, and delivers a presigned download URL via callback.

Template storage APIs support `.pdf`, `.docx`, and `.html` files. SPA generation
(`POST /generate-spa`) remains PDF-template only.

For template uploads/updates, always send the filename with extension and use
the returned `upload_fields` exactly when uploading to S3.

## Development Workflow

- Local: run the API with `./scripts/run.sh` and call
  `http://127.0.0.1:8000/generate-spa`.
- AWS dev: deploy with `scripts/dev_deploy.sh`, then call
  `${API_BASE_URL}/dev/generate-spa`.
- AWS staging: deploy with `scripts/staging_deploy.sh`, then call
  `${API_BASE_URL}/staging/generate-spa`.
  - Staging deploy checks that dev alias image contains current commit; override
    with `ALLOW_SKIP_DEV_CHECK=true` (warn/confirm) or
    `FORCE_STAGING_DEPLOY=true` (skip check).
  - Staging deploy also sets `S3_KEY_PREFIX=staging` by default (override with
    `STAGING_S3_KEY_PREFIX`).
- AWS prod: promote a tested image with `scripts/release/deploy.sh`
(`IMAGE_TAG=...`), then call `${API_BASE_URL}/prod/generate-spa`.
  - Prod deploy sets `S3_KEY_PREFIX=prod` by default (override with
    `PROD_S3_KEY_PREFIX`).
- AWS dev deploy sets `S3_KEY_PREFIX=dev` by default (override with
  `DEV_S3_KEY_PREFIX`).
- For AWS dev/staging/prod, use the `x-api-key` header from Lambda env settings.
- Disaster recovery runbook: `docs/DISASTER_RECOVERY.md`.

## API Key

- Send API keys in the `x-api-key` header.
- Isolation is enforced in-app per customer/path policy:
  - `generate-spa` and all `/templates` endpoints require `x-api-key`.
  - The key must be authorized for the requested `customer_id`.
- Production setup (recommended): configure DynamoDB-backed key policies.
- Local fallback: set `API_KEY` in `.env` to allow one static key.
  - Fallback is disabled for AWS `staging`/`prod` stage requests; configure
    DynamoDB key policies there.
- Internal operations runbook: `docs/OPERATIONS_API_KEYS.md` (key lifecycle,
rotation, revocation, troubleshooting).

### DynamoDB API Key Policy

Set these submitter Lambda env vars:

- `API_KEY_DDB_TABLE`: DynamoDB table name for key policies.
- `API_KEY_DDB_PARTITION_KEY`: partition key attribute (default: `api_key`).
- `API_KEY_DDB_KEY_MODE`: `raw` or `sha256` (default: `raw`).

Expected item attributes:

- `env`: `dev`, `staging`, or `prod` (required for stage routes; may be `*` for
shared keys).
- `status`: `active` to allow the key.
- `allowed_customer_ids`: list/set/csv of Salesforce customer IDs, or `*`.
- `allowed_paths`: list/set/csv of endpoint prefixes, or `*`.

Example item:

```json
{
  "api_key": "k_live_customer_x",
  "env": "prod",
  "status": "active",
  "allowed_customer_ids": ["00D000000000000EAA"],
  "allowed_paths": ["/generate-spa", "/templates"]
}
```

### Environment-Bound Keys (`dev` vs `staging` vs `prod`)

- Calls routed through `/dev/...` only accept keys with `env=dev` (or `env=*`).
- Calls routed through `/staging/...` only accept keys with `env=staging` (or `env=*`).
- Calls routed through `/prod/...` only accept keys with `env=prod` (or `env=*`).
- If a valid key is used on the wrong stage, the API returns `403`.
- If a key is not found/inactive, the API returns `401`.

## Local URLs

- API base: `http://127.0.0.1:8000`
- Swagger UI: `http://127.0.0.1:8000/docs`

## AWS URLs

- Base: `https://<api-id>.execute-api.<region>.amazonaws.com`
- Prod: `${API_BASE_URL}/prod/generate-spa`
- Staging: `${API_BASE_URL}/staging/generate-spa`
- Dev: `${API_BASE_URL}/dev/generate-spa`

## API Docs (OpenAPI)

Docs are not exposed via the API. Generate the OpenAPI spec locally and share
the file with frontend devs:

```bash
bash scripts/export_openapi.sh
```

This writes `docs/openapi.json`, which can be opened in Swagger Editor or Stoplight.

## Postman Collection

For frontend/testing flows, import:

- `docs/postman/collection.json` (auto-generated from `docs/openapi.json`)
- `docs/postman/environment_dev.json` (dev base URL + dev API key slot)
- `docs/postman/environment_staging.json` (staging base URL + staging API key slot)

Regenerate Postman assets any time with:

```bash
bash scripts/export_postman.sh
```

After importing, select either the Dev or Staging environment in Postman, fill
`api_key`, then run the `Templates` flow (`POST /templates` -> S3 upload ->
list/get/preview/rename/update/delete), then `POST /generate-spa`, and finally
the `Generated Files` requests.

Note: the Postman VS Code extension has shown unstable behavior in this repo
(import/tab navigation issues). Use the Postman Desktop app for collection/env
import and request execution.

## Scripts

- `scripts/run.sh`: local dev server
- `scripts/export_openapi.sh`: export OpenAPI spec to `docs/openapi.json`
- `scripts/export_postman.sh`: generate `docs/postman/*` from `docs/openapi.json`
- `scripts/test_generate.py`: local test helper
- `scripts/dev_deploy.sh`: deploy to dev (timestamp + commit SHA tag)
- `scripts/staging_deploy.sh`: deploy to staging (timestamp + commit SHA tag
and alias/stage deployment)
- `scripts/release/prep.sh`: automated release prep (dev freshness + version/
changelog/docs checks)
- `scripts/release/deploy.sh`: release deploy (promote an existing ECR image tag
to prod)
- `scripts/release/aws_preflight.sh`: AWS resource validation before release apply
- `scripts/release/aws_apply.sh`: release image/lambda/api deployment actions

## Async Flow (SQS + Worker Lambda)

- `POST /generate-spa` enqueues a job and returns `{status: "queued", job_id: "..."}`
- The worker Lambda (SQS trigger) renders the PDF, uploads to S3, and POSTs the
result to `options.callback_url`

Callback payload (success):

```json
{
  "status": "done",
  "job_id": "...",
  "download_url": "https://<bucket>.s3.<region>.amazonaws.com/<key>",
  "expires_in": 86400,
  "segment_tag": "sales_team_a",
  "warnings": []
}
```

Callback payload (error):

```json
{
  "status": "failed",
  "job_id": "...",
  "error": "..."
}
```

## Quick Examples

Queue generation locally:

```bash
curl -X POST "http://127.0.0.1:8000/generate-spa" \
  -H "x-api-key: <YOUR_API_KEY>" \
  -H "Content-Type: application/json" \
  -d @request.json
```

Queue generation in AWS dev:

```bash
API_BASE_URL="https://<api-id>.execute-api.<region>.amazonaws.com"
curl -X POST "${API_BASE_URL}/dev/generate-spa" \
  -H "x-api-key: <YOUR_API_KEY>" \
  -H "Content-Type: application/json" \
  -d @request.json
```

List generated files for a customer:

```bash
API_BASE_URL="https://<api-id>.execute-api.<region>.amazonaws.com"
curl -X GET "${API_BASE_URL}/dev/generated?customer_id=00Dxx0000000000AAA" \
  -H "x-api-key: <YOUR_API_KEY>"
```

Use `docs/openapi.json` as the complete API reference.

## Request Format (High Level)

- `customer_id`: Salesforce account ID (15 or 18 chars). 15-char IDs are
normalized to 18-char.
- `template_id`: template identifier returned by the presign call (format: `uuid_filename.ext`)
  - Supported template extensions: `.pdf`, `.docx`, `.html`
  - `POST /generate-spa` currently requires `.pdf`
- `segment_tag` (optional for `POST /templates`): segment label
  scoped within a customer account. Allowed chars: letters, digits, `.`, `_`, `-`.
  This tag is stored on the template and automatically propagated to generated
  outputs.
- `POST /generate-spa` does not accept `segment_tag`; segment is inferred from
  the selected template path/metadata.

## Template Upload Rules

- `template_filename` must include a supported extension (`.pdf`, `.docx`, `.html`).
- `segment_tag` is optional; when provided, template filename uniqueness is
  enforced within the same `(customer_id, segment_tag)` scope.
- Storage layout:
  - pending uploads: `<s3_key_prefix>/templates-pending/<customer_id>/<segment_tag>/<template_id>`
    (or no segment folder)
  - with segment: `<s3_key_prefix>/templates/<customer_id>/<segment_tag>/<template_id>`
  - without segment: `<s3_key_prefix>/templates/<customer_id>/<template_id>`
  - if no `S3_KEY_PREFIX` is configured, keys are unprefixed.
- `POST /templates` and `PUT /templates/{customer_id}/{template_id}` return
  `upload_fields`.
- After S3 upload, check `GET /templates/{customer_id}/{template_id}/status`.
  - `pending`: upload exists, validation not completed yet
  - `accepted`: validation passed and template was promoted to active `templates/`
  - `rejected`: validation failed; check `reason_code`
  - `reason_code` values:
    - `file_too_large`
    - `pdf_magic_mismatch`
    - `docx_magic_mismatch`
    - `html_binary_content`
    - `html_signature_missing`
    - `unsupported_extension`
    - `validation_failed`
- S3 lifecycle recommendations:
  - `<s3_key_prefix>/templates-pending/`: expire stale uploads after `1 day`
  - `<s3_key_prefix>/templates-quarantine/`: expire rejected uploads after `14 days`
  (or your security retention window)
- If `upload_fields` includes `x-amz-meta-segment-tag`, include it unchanged
  in the S3 upload form.
- Presigned upload URLs expire after `900` seconds.
- `texts`: list of text items
  - `content`, `language`
  - `position`: `page`, `x`, `y`, `width`, `height` (top-left coordinates)
  - `style`: `font_family`, `font_size`, `bold`, `color`, `align`, `wrap`
  - `max_length`, `truncate_mode`
- `options`: `flatten`, `callback_url`, `opportunity_id`, `strict_validation`, `presign_expires_in`

## Alignment

- Horizontal: `style.align.x` = `left|center|right`
- Vertical: `style.align.y` = `top|middle|center|bottom`

## Wrapping / Truncation

- Wrapping is on by default (word wrap).
- If text cannot fit, it warns and truncates based on `max_length`.
- Opt out: `style.wrap: false`

## Warnings / Strict Mode

- Warnings are returned in the callback payload (async flow).
- Set `options.strict_validation: true` to raise on invalid input.

## Segment Filtering

- `GET /templates` accepts optional `segment_tag` query param.
- `GET /generated` accepts optional `segment_tag` query param.
- Template and generated list/get responses include `segment_tag` when present.
- `GET /generated/{customer_id}/{file_id}` does not require `segment_tag`.
- `DELETE /generated/{customer_id}/{file_id}` does not require `segment_tag`.
- Generated output storage follows the same pattern:
  - with segment: `<s3_key_prefix>/generated/<customer_id>/<segment_tag>/<file_id>`
  - without segment: `<s3_key_prefix>/generated/<customer_id>/<file_id>`
  - if no `S3_KEY_PREFIX` is configured, keys are unprefixed.

## S3 Configuration

Submitter Lambda (API entrypoint):

- `API_KEY`
- `API_KEY_DDB_TABLE` (recommended for per-customer isolation)
- `API_KEY_DDB_PARTITION_KEY` (optional, default `api_key`)
- `API_KEY_DDB_KEY_MODE` (optional, `raw` or `sha256`)
- `SQS_QUEUE_URL`
- `CALLBACK_URL_ALLOWED_HOSTS` (optional, comma-separated callback host allowlist;
  supports exact hosts and `*.example.com` patterns)

Worker Lambda (SQS trigger):

- `S3_BUCKET`
- `S3_BUCKET_REGION` (recommended)
- `S3_KEY_PREFIX` (optional, prepended before `templates*` and `generated/`)
- `CALLBACK_URL_ALLOWED_HOSTS` (optional; should match submitter setting)
- `AWS_REGION` or `AWS_DEFAULT_REGION` (required when `S3_BUCKET_REGION` is not
set).

Presigned URLs should look like:
`https://<bucket>.s3.<region>.amazonaws.com/<key>`

Deploy scripts set `S3_KEY_PREFIX` automatically by environment:

- `scripts/dev_deploy.sh` -> `DEV_S3_KEY_PREFIX` (default `dev`)
- `scripts/staging_deploy.sh` -> `STAGING_S3_KEY_PREFIX` (default `staging`)
- `scripts/release/deploy.sh` -> `PROD_S3_KEY_PREFIX` (default `prod`)

## Lambda Handlers (Container Image)

- Submitter: `app.main.handler`
- Worker: `app.worker.sqs_handler` (set via Image configuration -> Command)
