# Release Procedure

This updates the container image in ECR and points both Lambdas to the new image.
Run the commands from the repo root.

## Deploy

Before release prep, update the `Unreleased` notes as needed. You do not need to
manually add a new version header.

`scripts/release/prep.sh` will ensure a release header exists for `VERSION`,
creating it when missing and stamping the current date (YYYY-MM-DD).

Use this two-step flow to avoid git-state warnings during production deploy.

- Run release prep first (this updates `APP_VERSION` and docs):

```bash
REGION=me-south-1 \
VERSION=1.2.3 \
scripts/release/prep.sh
```

- Review, commit, and push prep changes (`app/main.py`, `CHANGELOG.md`,
`docs/openapi.json`, `docs/postman/*`).

- Run production deploy with prep disabled, promoting the tested staging image:

```bash
REGION=me-south-1 \
API_ID=a1b2c3d4e5 \
VERSION=1.2.3 \
IMAGE_TAG=staging-20260323-1143-0628188f \
RELEASE_SUMMARY="templates CRUD" \
RUN_RELEASE_PREP=false \
scripts/release/deploy.sh
```

Recommended promotion flow:

1. Deploy and validate in `dev` (`scripts/dev_deploy.sh`).
2. Promote to `staging` for frontend/UAT (`scripts/staging_deploy.sh`).
3. After staging signoff, deploy `prod` using that exact staging image tag (`scripts/release/deploy.sh`).

`scripts/release/prep.sh` automates:

1. Dev freshness check and dev deploy if needed.
2. Sync `APP_VERSION` in `app/main.py` to `VERSION`.
3. Ensure `CHANGELOG.md` has `## [VERSION] - YYYY-MM-DD` (creates header when
   missing and auto-adds today's date).
4. Refresh OpenAPI docs (`docs/openapi.json`).
5. Refresh Postman assets (`docs/postman/*`).

`scripts/release/deploy.sh` automates:

1. Release prep (`scripts/release/prep.sh`) by default:
   - Dev freshness check and dev deploy if needed.
   - Sync `APP_VERSION` in `app/main.py` to `VERSION` (if needed).
   - Ensure `CHANGELOG.md` has `## [VERSION] - YYYY-MM-DD` (creates header when
     missing and auto-adds today's date).
   - Refresh OpenAPI docs (`docs/openapi.json`).
   - Refresh Postman assets (`docs/postman/*`).
2. Release git-state checks (before and after prep):
   - Warn/confirm on uncommitted changes.
   - Warn/confirm on unpushed commits.
   - Warn/confirm if branch is behind upstream.
   - Warn/confirm if no upstream is configured.
3. AWS login check.
4. Validate the target `IMAGE_TAG` exists in ECR.
5. Lambda image update for both functions using the promoted image.
6. Set `S3_KEY_PREFIX` on both functions for prod (`PROD_S3_KEY_PREFIX`, default
   `prod`) while preserving other env vars.
7. Lambda version publish + `prod` alias update for both functions.
8. API Gateway `{proxy+}` integration update to `generate-spa:prod`.
9. API Gateway `prod` stage deployment.

Inputs:

1. `REGION` is required (`me-south-1`)
2. `API_ID` is required (example: `a1b2c3d4e5`)
3. `VERSION` is required (plain semver, e.g. `1.2.3`).
4. `IMAGE_TAG` is required (existing ECR tag to promote to prod).
5. `RELEASE_SUMMARY` is required (used in AWS release descriptions).
6. `CHANGELOG.md` does not need a pre-existing release header for `VERSION`;
   prep/deploy will create `## [1.2.3] - 2026-03-04` if missing.
7. If required values are missing, the script prompts in interactive mode.

Optional:

1. Set `RUN_RELEASE_PREP=false` when prep is already committed/pushed.
2. For non-interactive runs, set `ALLOW_LOCAL_RELEASE_DEPLOY=true` to allow
   production deploy despite local git-state warnings.
3. If prep needs a dev deploy and your branch is ahead/behind remote, has no
   upstream, or has uncommitted changes, prep warns and asks for confirmation.
4. For non-interactive runs, set `ALLOW_LOCAL_DEV_DEPLOY=true` to allow such
   dev deploys.
5. Override prod S3 namespace with `PROD_S3_KEY_PREFIX=<value>` (default `prod`).

Verify staging after staging deploy:

1. Call `https://<api-id>.execute-api.<region>.amazonaws.com/staging/generate-spa`.
2. Confirm expected frontend/UAT behavior before production release.

Verify prod after deploy:

1. Call `https://<api-id>.execute-api.<region>.amazonaws.com/prod/generate-spa`.
2. Confirm expected response for your release.

## Manual Steps

After script completion:

1. Review and push changes to GitHub (for example `app/main.py`, `docs/openapi.json`,
`docs/postman/*`).
2. Create the GitHub release:
   - `Releases -> Draft a new release`
   - Tag: create `v1.2.3`
   - Title: brief summary (e.g. `templates CRUD`)
   - Description: paste the new section from `CHANGELOG.md`
3. Publish the release.

## Frontend Handoff

1. Share updated API docs (`docs/openapi.json`) and Postman assets (`docs/postman/collection.json`)
and (`docs/postman/environment_staging.json`) if any endpoints, schemas, auth
or callbacks changed.
2. Send the release `CHANGELOG.md` (or the new version section) so they can map
changes to UI work.
3. Include a short summary of behavior changes, migrations, and any breaking changes.
4. Call out any new environment variables, headers, or configuration required by
the frontend.

## Notes

- Worker Lambda must use image command override `app.worker.sqs_handler`.
- SQS batch size should be 1 and visibility timeout should exceed worker runtime.
- Operations monitoring baseline and alarm checklist:
  `docs/OPERATIONS_MONITORING.md`.
