# API Key Operations (DynamoDB)

This runbook is for backend/internal operations. It documents how API keys are
stored and managed in DynamoDB for stage/path/customer isolation.

## Scope

- API keys are validated from `x-api-key`.
- Key policy is loaded from DynamoDB table defined by submitter Lambda env vars:
  - `API_KEY_DDB_TABLE`
  - `API_KEY_DDB_PARTITION_KEY` (default: `api_key`)
  - `API_KEY_DDB_KEY_MODE` (`raw` or `sha256`)

## DynamoDB Item Model

Required fields for each key item:

- `api_key`: key value (or SHA256 digest when `API_KEY_DDB_KEY_MODE=sha256`)
- `env`: `dev`, `staging`, `prod`, or `*`
- `status`: `active` or `inactive`
- `allowed_customer_ids`: list/set/csv or `*`
- `allowed_paths`: list/set/csv endpoint prefixes or `*`

Example:

```json
{
  "api_key": "k_live_customer_x",
  "env": "staging",
  "status": "active",
  "allowed_customer_ids": ["00D000000000000EAA"],
  "allowed_paths": ["/generate-spa", "/templates"]
}
```

## Behavior Reference

- `401` when key missing/invalid/inactive.
- `403` when key is valid but not authorized for stage/path/customer.
- Stage matching:
  - `/dev/...` -> `env=dev` or `*`
  - `/staging/...` -> `env=staging` or `*`
  - `/prod/...` -> `env=prod` or `*`

## Operational Flows

### Create Key

1. Generate a strong random key.
2. Insert DynamoDB item with least privilege:
   - exact `env` for intended stage
   - only needed `allowed_paths`
   - only needed `allowed_customer_ids`
3. Share key securely with consumer.
4. Validate with a stage-specific API call.

Suggested metadata fields in the item:

- `key_id`: human-friendly identifier (for example `pilot_acme_staging_20260327`)
- `owner`: internal owner/team or customer label
- `notes`: optional operational notes

This allows operator lookup without exposing raw key material in logs/docs.

### Rotate Key

1. Create a new active key item with same permissions.
2. Distribute new key and confirm traffic works.
3. Mark old key `inactive`.
4. Remove old key item after retention window.

### Revoke Key Immediately

1. Set `status=inactive` for the key item.
2. Verify requests now return `401`.
3. Audit downstream clients using that key.

## Safety Rules

- Never use `env=*` unless explicitly required.
- Prefer customer-scoped keys over global keys.
- Prefer path-scoped keys over `allowed_paths=*`.
- Keep prod keys separate from dev/staging keys.
- Do not expose key management endpoints to untrusted clients.

## Provisioning Model (Pilot vs Production)

### Pilot (Current)

- Manual key provisioning by internal operators is acceptable.
- Keep issuance/revocation steps documented and repeatable.
- Prefer using DynamoDB policy store over static `API_KEY`.

### Production Target

- Use an admin-only provisioning path (internal UI/job) for create/rotate/revoke.
- Do not provide public frontend self-service key issuance unless strong admin
  authentication and authorization exists.
- Hash keys at rest (`API_KEY_DDB_KEY_MODE=sha256`) for production.

JWT note:

- JWT does not replace API key lifecycle by itself.
- JWT can authenticate users/sessions; API keys remain appropriate for
  server-to-server tenant-scoped access.

## Troubleshooting

- Requests unexpectedly return `401`:
  - confirm item exists with correct partition key format (`raw` vs `sha256`)
  - confirm `status=active`
- Requests unexpectedly return `403`:
  - verify `env` matches stage
  - verify requested path is under `allowed_paths`
  - verify `customer_id` is in `allowed_customer_ids`
