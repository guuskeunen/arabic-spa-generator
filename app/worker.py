import json
import os
import random
import time
from pathlib import Path
from botocore.exceptions import BotoCoreError, ClientError

from app.services.s3 import (
    extract_segment_tag_from_s3_key,
    get_generated_prefix,
    get_s3_bucket_and_region,
    get_s3_client,
    resolve_template_s3_key,
)
from app.utils.segments import (
    SEGMENT_TAG_METADATA_KEY,
    get_segment_tag_from_s3_metadata,
)
from app.utils.callbacks import (
    CallbackPermanentError,
    CallbackTransientError,
    post_callback,
)
from app.utils.salesforce import normalize_salesforce_customer_id
from app.utils.template_magic import (
    TEMPLATE_SIGNATURE_PROBE_BYTES,
    validate_template_magic_bytes_or_error,
)
from app.utils.template_limits import validate_template_size_or_error
from app.utils.pdf import generate_spa_pdf_bytes
from app.utils.template_formats import is_pdf_template


_RETRYABLE_S3_CODES = {
    "InternalError",
    "SlowDown",
    "RequestTimeout",
    "RequestTimeoutException",
    "ServiceUnavailable",
    "Throttling",
    "ThrottlingException",
    "TooManyRequestsException",
}


_RETRYABLE_AWS_CODES = _RETRYABLE_S3_CODES | {
    "RequestLimitExceeded",
    "PriorRequestNotComplete",
}


def _is_retryable_put_error(exc: Exception) -> bool:
    if isinstance(exc, BotoCoreError):
        return True
    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {})
        code = err.get("Code", "")
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        return code in _RETRYABLE_S3_CODES or (isinstance(status, int) and status >= 500)
    return False


def _format_s3_error(exc: Exception) -> str:
    if not isinstance(exc, ClientError):
        return str(exc)
    err = exc.response.get("Error", {})
    meta = exc.response.get("ResponseMetadata", {})
    parts = []
    if err.get("Code"):
        parts.append(f"code={err['Code']}")
    if err.get("Message"):
        parts.append(f"message={err['Message']}")
    if meta.get("HTTPStatusCode"):
        parts.append(f"http_status={meta['HTTPStatusCode']}")
    if meta.get("RequestId"):
        parts.append(f"request_id={meta['RequestId']}")
    if meta.get("HostId"):
        parts.append(f"host_id={meta['HostId']}")
    return ", ".join(parts) or str(exc)


def _is_retryable_aws_error(exc: Exception) -> bool:
    if isinstance(exc, BotoCoreError):
        return True
    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {})
        code = err.get("Code", "")
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        return code in _RETRYABLE_AWS_CODES or status == 429 or (
            isinstance(status, int) and status >= 500
        )
    return False


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, CallbackTransientError):
        return True
    return _is_retryable_aws_error(exc)


def _is_permanent_error(exc: Exception) -> bool:
    if isinstance(
        exc,
        (
            ValueError,
            TypeError,
            json.JSONDecodeError,
            CallbackPermanentError,
        ),
    ):
        return True
    if isinstance(exc, RuntimeError) and "not configured" in str(exc).lower():
        return True
    if isinstance(exc, ClientError):
        return not _is_retryable_aws_error(exc)
    return False


def _post_failed_callback(callback_url: str | None, job_id: str | None, error: str) -> None:
    if not callback_url:
        return
    post_callback(
        callback_url,
        {"status": "failed", "job_id": job_id, "error": error},
        raise_on_error=False,
    )


def _put_object_with_retry(
    s3, bucket: str, key: str, body: bytes, **extra_put_kwargs
) -> None:
    max_attempts = max(1, int(os.getenv("S3_PUT_MAX_ATTEMPTS", "8")))
    base_delay = max(0.1, float(os.getenv("S3_PUT_RETRY_BASE_DELAY_SECONDS", "0.5")))

    for attempt in range(1, max_attempts + 1):
        try:
            s3.put_object(
                Bucket=bucket,
                Key=key,
                Body=body,
                ContentType="application/pdf",
                ContentDisposition="attachment",
                **extra_put_kwargs,
            )
            return
        except Exception as exc:
            if attempt >= max_attempts or not _is_retryable_put_error(exc):
                print(
                    f"S3 PutObject failed for s3://{bucket}/{key} after {attempt} attempt(s): "
                    f"{_format_s3_error(exc)}"
                )
                raise
            delay = min(8.0, base_delay * (2 ** (attempt - 1))) + random.uniform(0.0, 0.3)
            print(
                f"retrying S3 PutObject for s3://{bucket}/{key} "
                f"(attempt {attempt}/{max_attempts}) after error: {_format_s3_error(exc)}"
            )
            time.sleep(delay)


def sqs_handler(event, context):
    for record in event.get("Records", []):
        job_id = None
        callback_url = None
        try:
            body = json.loads(record.get("body", "{}"))
            job_id = body.get("job_id")
            callback_url = body.get("callback_url")
            data_dict = body.get("payload")
            if not job_id:
                print("worker skipping record: missing job_id")
                continue
            if not isinstance(data_dict, dict):
                _post_failed_callback(callback_url, job_id, "invalid payload: payload must be an object")
                continue
            customer_id = data_dict.get("customer_id")
            template_id = data_dict.get("template_id")
            if not customer_id or not template_id:
                _post_failed_callback(
                    callback_url, job_id, "customer_id and template_id are required"
                )
                continue
            if not is_pdf_template(template_id):
                _post_failed_callback(
                    callback_url, job_id, "generation currently supports .pdf templates only"
                )
                continue

            bucket, region = get_s3_bucket_and_region()
            s3 = get_s3_client(region)
            customer_id = normalize_salesforce_customer_id(customer_id)
            template_key = resolve_template_s3_key(
                s3=s3, bucket=bucket, customer_id=customer_id, template_id=template_id
            )
            if not template_key:
                _post_failed_callback(
                    callback_url, job_id, "template_id not found for customer_id"
                )
                continue
            try:
                obj = s3.get_object(Bucket=bucket, Key=template_key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") == "NoSuchKey":
                    _post_failed_callback(
                        callback_url, job_id, "template_id not found for customer_id"
                    )
                    continue
                raise
            template_size = int(obj.get("ContentLength", 0))
            template_size_error = validate_template_size_or_error(template_size)
            if template_size_error:
                _post_failed_callback(callback_url, job_id, template_size_error)
                continue

            template_path = Path(f"/tmp/template_{job_id}.pdf")
            template_bytes = obj["Body"].read()
            magic_error = validate_template_magic_bytes_or_error(
                template_id, template_bytes[:TEMPLATE_SIGNATURE_PROBE_BYTES]
            )
            if magic_error:
                _post_failed_callback(callback_url, job_id, magic_error)
                continue
            segment_tag = (
                extract_segment_tag_from_s3_key(
                    template_key, collection="templates", customer_id=customer_id
                )
                or get_segment_tag_from_s3_metadata(obj.get("Metadata"))
            )
            template_path.write_bytes(template_bytes)
            pdf_bytes, warnings = generate_spa_pdf_bytes(template_path, data_dict)

            key = f"{get_generated_prefix(customer_id, segment_tag)}/{job_id}.pdf"
            put_kwargs = {}
            if segment_tag:
                put_kwargs["Metadata"] = {SEGMENT_TAG_METADATA_KEY: segment_tag}
            _put_object_with_retry(s3, bucket, key, pdf_bytes, **put_kwargs)
            expires_in = data_dict.get("options", {}).get("presign_expires_in") or 86400
            download_url = s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": bucket, "Key": key},
                ExpiresIn=expires_in,
            )
            if callback_url:
                post_callback(
                    callback_url,
                    {
                        "status": "done",
                        "job_id": job_id,
                        "download_url": download_url,
                        "expires_in": int(expires_in),
                        "segment_tag": segment_tag,
                        "warnings": warnings,
                    },
                    raise_on_error=True,
                )
        except Exception as exc:
            _post_failed_callback(callback_url, job_id, str(exc))
            if _is_permanent_error(exc):
                print(f"worker permanent failure job_id={job_id}: {exc}")
                continue
            if _is_transient_error(exc):
                print(f"worker transient failure job_id={job_id}: {exc}")
                raise
            print(f"worker unknown failure (treated as transient) job_id={job_id}: {exc}")
            raise
