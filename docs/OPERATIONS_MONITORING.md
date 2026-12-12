# Operations Monitoring Baseline

This document defines the minimum monitoring baseline for pilot and the
expanded baseline for production.

## Pilot Baseline (Required)

Current state: staging alarms are configured first because no official `prod`
alias release has been completed yet after migration to `eu-central-1`.

Required alarms:

1. SNS notification topic with at least one confirmed email subscription.
2. API Gateway `5XXError` alarm for the active stage (`staging` during pilot).
3. Lambda `Errors` alarm for `generate-spa`.
4. Lambda `Errors` alarm for `generate-spa-worker`.
5. SQS `ApproximateAgeOfOldestMessage` alarm for the worker queue.
6. SQS DLQ `ApproximateNumberOfMessagesVisible` alarm (threshold `>= 1`).
7. CloudTrail trail enabled for account-level management events, writing to S3
   (CloudWatch Logs integration recommended).

Optional (recommended for pilot):

1. Lambda `Throttles` alarms for submitter and worker.
2. SQS `ApproximateNumberOfMessagesVisible` backlog alarm.
3. DLQ visible-messages alarm if DLQ is configured.

## Production Baseline (After First Official Prod Release)

Repeat all pilot alarms for `prod` stage and keep `staging` alarms.

Additional production recommendations:

1. CloudWatch dashboard for API/Lambda/SQS health.
2. 4xx spike alarm to catch auth/path/customer misconfiguration.
3. Log retention policy review per log group.
4. Runbook links in alarm descriptions.

## DynamoDB Safety

For table `ApiKeyAuthorizations`:

1. Point-in-time recovery (PITR): enabled.
2. Deletion protection: enabled.

Note:

- PITR allows restoring the table to a previous point in time (for accidental
  edits/deletes).
- Deletion protection prevents accidental table deletion.

## Operational Notes

1. Keep region explicit (`eu-central-1`) in deploy and AWS console context.
2. After prod alias is released, duplicate stage-specific alarms from `staging`
   to `prod`.
3. Treat alarm coverage as release criteria, not a post-release cleanup task.
4. CloudTrail is for AWS control-plane auditability, not application debugging.
   Use Lambda/API/SQS logs and metrics for request-level troubleshooting.

## Inbound IP Allowlist Runbook (WAF)

Current implementation:

1. Create and maintain one WAF IP set (allowlist) with:
   - approved Salesforce egress CIDRs
   - approved internal office/VPN egress CIDRs
2. Create/update Web ACL rule to allow only requests matching that IP set.
3. Associate the Web ACL to API Gateway stage (or CloudFront/ALB, depending on
   ingress path).
4. Default action should block non-allowlisted source IPs for pilot.

Operational maintenance:

1. New customer onboarding (when IP allowlist model is used): add customer
   egress CIDRs to the IP set.
2. New backend engineer onboarding: no per-user allowlist changes if engineers
   use company VPN; only VPN egress CIDRs are allowlisted.
3. If Salesforce publishes CIDR changes, update IP set same day and validate.
4. Keep previous CIDR snapshots in change history for incident review.

JWT transition note:

1. Salesforce-specific inbound IP allowlist is expected to be removed after JWT
   auth rollout.
2. Internal office/VPN IP allowlist can remain as an optional defense-in-depth
   control.

## CloudTrail Baseline

1. One active trail for the workload account.
2. Management events: `Read` + `Write`.
3. Data events: off by default during pilot (enable only for specific forensic
   needs and cost-justify first).
4. Log file validation: enabled.
5. Retention policy documented for S3/CloudWatch destination.

## SQS/Lambda Guardrails

Configure these to avoid retry storms and unnecessary cost:

1. Worker source queue must have a DLQ attached.
2. Redrive `maxReceiveCount` should be low (`3` recommended for pilot).
3. Main queue alarm tuning:
   - `ApproximateAgeOfOldestMessage`
   - statistic: `Maximum`
   - period: `1 minute`
   - threshold: `>= 300`
   - datapoints: `5/5`
4. DLQ alarm tuning:
   - `ApproximateNumberOfMessagesVisible`
   - statistic: `Maximum`
   - period: `1 minute`
   - threshold: `>= 1`
   - datapoints: `1/1`
5. Leave SQS trigger maximum concurrency unset for low-traffic queues so Lambda
   can reduce idle polling. Set it only when downstream protection is needed and
   the extra idle `ReceiveMessage` calls are acceptable.
6. Reserved concurrency on worker Lambda is optional; if later enabled, keep it
   high enough for expected SQS event source concurrency and aliases.
