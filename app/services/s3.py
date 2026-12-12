import os
import boto3
from botocore.exceptions import ClientError
from botocore.config import Config

from app.services.aws import get_aws_region


def get_s3_bucket_and_region() -> tuple[str, str]:
    bucket = os.getenv("S3_BUCKET")
    region = os.getenv("S3_BUCKET_REGION") or get_aws_region()
    if not bucket:
        raise RuntimeError("S3_BUCKET is not configured")
    return bucket, region


def get_s3_client(region: str):
    retry_mode = os.getenv("AWS_RETRY_MODE", "adaptive")
    max_attempts = int(os.getenv("AWS_MAX_ATTEMPTS", "10"))
    endpoint_url = os.getenv("S3_ENDPOINT_URL") or f"https://s3.{region}.amazonaws.com"
    return boto3.client(
        "s3",
        region_name=region,
        endpoint_url=endpoint_url,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
            retries={"mode": retry_mode, "max_attempts": max_attempts},
            connect_timeout=5,
            read_timeout=30,
        ),
    )


def _get_customer_collection_prefix(collection: str, customer_id: str) -> str:
    base_prefix = os.getenv("S3_KEY_PREFIX", "").strip("/")
    key_parts = [base_prefix, collection, customer_id]
    return "/".join(part for part in key_parts if part)


def get_template_prefix(customer_id: str, segment_tag: str | None = None) -> str:
    key_parts = [_get_customer_collection_prefix("templates", customer_id), segment_tag]
    return "/".join(part for part in key_parts if part)


def get_pending_template_prefix(customer_id: str, segment_tag: str | None = None) -> str:
    key_parts = [_get_customer_collection_prefix("templates-pending", customer_id), segment_tag]
    return "/".join(part for part in key_parts if part)


def get_quarantine_template_prefix(customer_id: str, segment_tag: str | None = None) -> str:
    key_parts = [_get_customer_collection_prefix("templates-quarantine", customer_id), segment_tag]
    return "/".join(part for part in key_parts if part)


def get_generated_prefix(customer_id: str, segment_tag: str | None = None) -> str:
    key_parts = [_get_customer_collection_prefix("generated", customer_id), segment_tag]
    return "/".join(part for part in key_parts if part)


def get_template_s3_key(
    customer_id: str, template_id: str, segment_tag: str | None = None
) -> str:
    if "/" in template_id:
        raise ValueError("template_id must not contain '/'")
    key_parts = [get_template_prefix(customer_id, segment_tag), template_id]
    return "/".join(part for part in key_parts if part)


def get_generated_s3_key(
    customer_id: str, file_id: str, segment_tag: str | None = None
) -> str:
    if "/" in file_id:
        raise ValueError("file_id must not contain '/'")
    key_parts = [get_generated_prefix(customer_id, segment_tag), file_id]
    return "/".join(part for part in key_parts if part)


def extract_segment_tag_from_s3_key(
    key: str, collection: str, customer_id: str
) -> str | None:
    customer_prefix = _get_customer_collection_prefix(collection, customer_id)
    prefix = f"{customer_prefix}/"
    if not key.startswith(prefix):
        return None
    relative = key[len(prefix) :]
    if "/" not in relative:
        return None
    return relative.split("/", 1)[0] or None


def _resolve_customer_file_key(
    s3,
    bucket: str,
    collection: str,
    customer_id: str,
    basename: str,
    segment_tag: str | None = None,
) -> str | None:
    if "/" in basename:
        raise ValueError("basename must not contain '/'")

    if segment_tag:
        key = "/".join([_get_customer_collection_prefix(collection, customer_id), segment_tag, basename])
        try:
            s3.head_object(Bucket=bucket, Key=key)
            return key
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise

    root_key = "/".join([_get_customer_collection_prefix(collection, customer_id), basename])
    try:
        s3.head_object(Bucket=bucket, Key=root_key)
        return root_key
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in {"404", "NoSuchKey", "NotFound"}:
            raise

    customer_prefix = _get_customer_collection_prefix(collection, customer_id)
    continuation_token = None
    while True:
        list_kwargs = {"Bucket": bucket, "Prefix": f"{customer_prefix}/"}
        if continuation_token:
            list_kwargs["ContinuationToken"] = continuation_token
        page = s3.list_objects_v2(**list_kwargs)
        for obj in page.get("Contents", []):
            key = obj.get("Key", "")
            if key.rsplit("/", 1)[-1] == basename:
                return key
        if not page.get("IsTruncated"):
            break
        continuation_token = page.get("NextContinuationToken")

    return None


def resolve_template_s3_key(
    s3, bucket: str, customer_id: str, template_id: str, segment_tag: str | None = None
) -> str | None:
    return _resolve_customer_file_key(
        s3=s3,
        bucket=bucket,
        collection="templates",
        customer_id=customer_id,
        basename=template_id,
        segment_tag=segment_tag,
    )


def resolve_pending_template_s3_key(
    s3, bucket: str, customer_id: str, template_id: str, segment_tag: str | None = None
) -> str | None:
    return _resolve_customer_file_key(
        s3=s3,
        bucket=bucket,
        collection="templates-pending",
        customer_id=customer_id,
        basename=template_id,
        segment_tag=segment_tag,
    )


def resolve_quarantine_template_s3_key(
    s3, bucket: str, customer_id: str, template_id: str, segment_tag: str | None = None
) -> str | None:
    return _resolve_customer_file_key(
        s3=s3,
        bucket=bucket,
        collection="templates-quarantine",
        customer_id=customer_id,
        basename=template_id,
        segment_tag=segment_tag,
    )


def resolve_generated_s3_key(
    s3, bucket: str, customer_id: str, file_id: str, segment_tag: str | None = None
) -> str | None:
    return _resolve_customer_file_key(
        s3=s3,
        bucket=bucket,
        collection="generated",
        customer_id=customer_id,
        basename=file_id,
        segment_tag=segment_tag,
    )
