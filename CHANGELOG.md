# Changelog

All notable changes to this project will be documented in this file.

The format is based on Keep a Changelog, and this project adheres to Semantic
Versioning.

## [Unreleased]

## Added

- Product README with before/after visuals; the previous README is now
`docs/API_REFERENCE.md`.
- `scripts/demo_before_after.py`: builds a fictional two-page bilingual
agreement and fills it with and without Arabic shaping.
- Example PDFs in `examples/pdfs/`: template, request, filled and unshaped
result.
- README visuals: hero banner, filling animation and before/after comparison,
built by `scripts/make_readme_media.py`.
- `examples/requests.http` reads the API URL, key and customer from a local
`examples/*.env` file instead of hardcoded values.
- Multi-tenant isolation. Customer X cannot access generated data or templates
from customer Y.
- Explicit `staging` stage for frontend development and testing.
- Get functionality for generated files.
- Template preview URL for iframes.
- Template storage support for `.docx` and `.html` in `/templates`
upload/update/preview flows.
- Callback URL allowlist.
- Inbound SalesForce IP allowlist.

## Changed

- Server region changed from `me-south-1` to `eu-central-1`.
API ID and keys have also been changed hereby.
- API keys are now specific per stage.
Keys only work on their respective stage: dev, staging or prod.
- Errors are now split into permanent and transient errors. Permanent errors are
handled and not raised (retried). Transient errors are raised, so the application
retries.
- API keys in database are now hashed using SHA256 for security.
- Callback URL is now `https` only.
- Clients now get generic `500` error on API key error.
- `POST /generate-spa` now validates `template_id` extension and rejects
non-PDF templates with `422`.
- `POST /templates` now requires `template_filename` to include extension
(`.pdf`, `.docx`, `.html`).
- `POST /templates` and `PUT /templates/{customer_id}/{template_id}` now return
presigned S3 POST payloads (`upload_url` + `upload_fields`) instead of
presigned PUT headers.
- S3 object layout now supports customer segment folders:
  - `templates/<customer_id>/<segment_tag>/<template_id>` (or no segment folder)
  - `generated/<customer_id>/<segment_tag>/<file_id>` (or no segment folder)
- Template/generated segmentation now uses `segment_tag`.
- Unknown JSON fields are now rejected in request-layer models.
- Request validation now enforces max lengths/sizes for key inputs.
- Filenames now have strict validators to ensure valid filenames.
- Template filenames now enforce exactly one file extension (`name.ext`);
  multi-extension names like `name.png.pdf` are rejected.
- Template uploads now enforce immediate size rejection > `25 MB` via S3 POST
  `content-length-range` policy, and oversized templates are also rejected
  server-side when accessed or processed.
- Template uploads now use pending storage (`templates-pending/...`) with
  status endpoint driven validation/promotion flow.
- `GET /templates/{customer_id}/{template_id}/status` now validates pending
  uploads (size + magic-byte/content signature), promotes valid templates to
  active `templates/...`, and quarantines rejected files under
  `templates-quarantine/...`.
- Template signature validation rejections now return granular `reason_code`
  values per format/cause (`pdf_magic_mismatch`, `docx_magic_mismatch`,
  `html_binary_content`, `html_signature_missing`) instead of a single generic
  magic-byte mismatch code.
- `GET /templates` and `GET /templates/.../preview` now read only accepted
  templates.

## Fixed

- S3 storage structure was incompatible with new storage architecture. S3 key examples/docs
now explicitly include optional `<s3_key_prefix>/...` paths for `templates*`
and `generated` objects.

## [1.2.0] - 2026-03-19

### Added

- Application can now run in different regions

### Changes

- Improved reliability

## [1.1.0] - 2026-02-25

### Added

- `CHANGELOG.md`
- Template functionality: upload, get, rename, delete, update.

### Changed

- API check moved to AWS.

### Fixed

- `x-api-key` naming to follow AWS conventions.

## [1.0.0] - 2026-01-24

### Added

- Async generation flow: API enqueues jobs to SQS and worker Lambda generates
PDFs and posts callback results.
- S3 upload + presigned URL delivery, with regional endpoint enforcement to
  avoid location errors.
- Idempotent S3 keys using `job_id` to prevent duplicate uploads on retries.
- Local-only docs with OpenAPI export script for frontend handoff.
- `POST /generate-spa` returns `{status:"queued", job_id}` (no direct download
  URL).
- Results are delivered via `options.callback_url` only.
- Docs are not exposed via API Gateway; use local `/docs` or `openapi.json`.
- Worker handler `app.main.sqs_handler` (set via Lambda image command override).
- OpenAPI export script `export_openapi.sh` outputs `openapi.json`.
- Added `ARCHITECTURE.md` and updated `RELEASE_PROCEDURE.md` with SQS/Lambda
  notes.
