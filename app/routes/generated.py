from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, Path as ApiPath, Query

from app.constants_http import (
    HTTP_STATUS_FORBIDDEN,
    HTTP_STATUS_SERVER_ERROR,
    HTTP_STATUS_UNAUTHORIZED,
    HTTP_STATUS_UNPROCESSABLE_ENTITY,
)
from app.models import GeneratedDeleteResponse, GeneratedGetResponse, GeneratedListResponse
from app.services.authz import authorize_api_key_request
from app.services.s3 import (
    extract_segment_tag_from_s3_key,
    get_generated_prefix,
    get_s3_client,
    resolve_generated_s3_key,
)
from app.utils.filenames import is_safe_basename
from app.utils.segments import (
    get_segment_tag_from_s3_metadata,
    normalize_segment_tag_or_error,
)
from app.utils.http import error_response, get_s3_or_error, normalize_customer_id_or_error
from app.validation_limits import (
    CUSTOMER_ID_MAX_LEN,
    CUSTOMER_ID_MIN_LEN,
    MAX_FILE_ID_LEN,
    MAX_SEGMENT_TAG_LEN,
    MIN_NON_EMPTY_LEN,
    PRESIGN_EXPIRES_IN_SECONDS,
)


router = APIRouter(dependencies=[Depends(authorize_api_key_request)])


def _validate_file_id(file_id: str) -> str | None:
    if not file_id:
        return "file_id is required"
    if not is_safe_basename(file_id):
        return (
            "file_id contains invalid characters; use only letters, digits, '.', '_' and '-'"
        )
    return None


@router.get(
    "/generated",
    response_model=GeneratedListResponse,
    summary="List generated files for a customer",
    description="Lists generated PDF outputs for a specific customer account.",
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def list_generated_files(
    customer_id: str = Query(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    ),
    segment_tag: str | None = Query(
        None,
        min_length=MIN_NON_EMPTY_LEN,
        max_length=MAX_SEGMENT_TAG_LEN,
        description="Optional segment label filter",
    ),
):
    customer_id, err = normalize_customer_id_or_error(customer_id)
    if err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, err)

    s3_info, err = get_s3_or_error()
    if err:
        return error_response(HTTP_STATUS_SERVER_ERROR, err)
    bucket, region = s3_info
    s3 = get_s3_client(region)
    segment_filter, segment_err = normalize_segment_tag_or_error(segment_tag)
    if segment_err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, segment_err)

    generated_prefix = get_generated_prefix(customer_id)

    files = []
    continuation_token = None
    while True:
        list_kwargs = {"Bucket": bucket, "Prefix": f"{generated_prefix}/"}
        if continuation_token:
            list_kwargs["ContinuationToken"] = continuation_token
        page = s3.list_objects_v2(**list_kwargs)
        for obj in page.get("Contents", []):
            key = obj.get("Key", "")
            file_id = key.rsplit("/", 1)[-1]
            item_segment = extract_segment_tag_from_s3_key(
                key, collection="generated", customer_id=customer_id
            )
            if item_segment is None:
                head = s3.head_object(Bucket=bucket, Key=key)
                item_segment = get_segment_tag_from_s3_metadata(head.get("Metadata"))
            if segment_filter and item_segment != segment_filter:
                continue
            files.append(
                {
                    "file_id": file_id,
                    "segment_tag": item_segment,
                    "generated_at": obj["LastModified"].isoformat(),
                    "size_bytes": int(obj.get("Size", 0)),
                }
            )
        if not page.get("IsTruncated"):
            break
        continuation_token = page.get("NextContinuationToken")

    status = "empty" if not files else "ok"
    return {"status": status, "files": files}


@router.get(
    "/generated/{customer_id}/{file_id}",
    response_model=GeneratedGetResponse,
    summary="Get a generated file download URL",
    description=(
        "Returns a presigned URL and metadata for a specific generated file. "
        "segment_tag is not required in this endpoint."
    ),
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        404: {"description": "Generated file not found for customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id or file_id"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def get_generated_file(
    customer_id: str = ApiPath(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    ),
    file_id: str = ApiPath(
        ..., min_length=MIN_NON_EMPTY_LEN, max_length=MAX_FILE_ID_LEN, description="Generated file identifier"
    ),
):
    customer_id, err = normalize_customer_id_or_error(customer_id)
    if err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, err)

    file_error = _validate_file_id(file_id)
    if file_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, file_error)

    s3_info, err = get_s3_or_error()
    if err:
        return error_response(HTTP_STATUS_SERVER_ERROR, err)
    bucket, region = s3_info
    s3 = get_s3_client(region)

    key = resolve_generated_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, file_id=file_id
    )
    if not key:
        return error_response(404, "file_id not found for customer_id")
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "404":
            return error_response(404, "file_id not found for customer_id")
        return error_response(HTTP_STATUS_SERVER_ERROR, "failed to fetch generated file")

    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket, "Key": key},
        ExpiresIn=PRESIGN_EXPIRES_IN_SECONDS,
    )

    return {
        "status": "ok",
        "url": url,
        "segment_tag": (
            extract_segment_tag_from_s3_key(key, collection="generated", customer_id=customer_id)
            or get_segment_tag_from_s3_metadata(head.get("Metadata"))
        ),
        "generated_at": head["LastModified"].isoformat(),
        "size_bytes": int(head.get("ContentLength", 0)),
    }


@router.delete(
    "/generated/{customer_id}/{file_id}",
    response_model=GeneratedDeleteResponse,
    summary="Delete a generated file",
    description=(
        "Deletes a generated output file for the provided customer and file_id. "
        "segment_tag is not required in this endpoint."
    ),
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        404: {"description": "Generated file not found for customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id or file_id"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def delete_generated_file(
    customer_id: str = ApiPath(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    ),
    file_id: str = ApiPath(
        ..., min_length=MIN_NON_EMPTY_LEN, max_length=MAX_FILE_ID_LEN, description="Generated file identifier"
    ),
):
    customer_id, err = normalize_customer_id_or_error(customer_id)
    if err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, err)

    file_error = _validate_file_id(file_id)
    if file_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, file_error)

    s3_info, err = get_s3_or_error()
    if err:
        return error_response(HTTP_STATUS_SERVER_ERROR, err)
    bucket, region = s3_info
    s3 = get_s3_client(region)

    key = resolve_generated_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, file_id=file_id
    )
    if not key:
        return error_response(404, "file_id not found for customer_id")
    try:
        s3.head_object(Bucket=bucket, Key=key)
        s3.delete_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "404":
            return error_response(404, "file_id not found for customer_id")
        return error_response(HTTP_STATUS_SERVER_ERROR, "failed to delete generated file")

    return {"status": "ok"}
