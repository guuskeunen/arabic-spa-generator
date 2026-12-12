# TODO

## High priority

* JWT auth (only on prod?)
* move back to Dubai
* Automate API key creation + usage plan + dynamoDB link
* onboarding endpoint API init
* SalesForce app exchange security review prep
* key life cycle issue/expire/rotate/revoke
* CVE scan
* generic error codes and not full error string for prod + doc for frontend
* auditing/storage of logs in AWS
* API path versioning -> API Gateway -> Resource -> v1 -> proxy+
    API version v1 ; app version 1.2.3, release notes API v1 compatible
    Only update API version for breaking changes, not for new endpoints
* Logging and Monitoring: Log authentication failures, unauthorized access
attempts, and high-risk actions to detect anomalies.
* Switch Generated Files from AWS KMS to SSE-S3 to save on KMS costs.
* segment tag per folder structure

## Low priority

* More font support (maybe full google fonts API support)
* Italic and bolditalic
* Local testing with S3 and ECR mock
* Automated tests
* CI/CD
* Template/file compression
* After JWT rollout:
    Remove Salesforce-specific inbound IP allowlist from WAF.
    Keep internal dev office/VPN egress IP allowlist if still desired.
* Webhook or SSE notifications for S3 template validation notification
* File structure analysis for template upload verification
* Scan uploaded files for malware (quarantine)
* Separate S3 buckets per env
* AWS billing profile
* Clean up S3 old structure
* Move back to AWS WAF.
