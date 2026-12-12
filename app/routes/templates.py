from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Path as ApiPath, Query
from fastapi.responses import JSONResponse
from botocore.exceptions import ClientError

from app.constants_http import (
    HTTP_STATUS_FORBIDDEN,
    HTTP_STATUS_SERVER_ERROR,
    HTTP_STATUS_UNAUTHORIZED,
    HTTP_STATUS_UNPROCESSABLE_ENTITY,
)
from app.models import (
    TemplatePresignRequest,
    TemplatePresignResponse,
    TemplateListResponse,
    TemplateGetResponse,
    TemplatePreviewResponse,
    TemplateRenameRequest,
    TemplateRenameResponse,
    TemplateDeleteResponse,
    TemplateUpdateResponse,
    TemplateStatusResponse,
)
from app.services.authz import authorize_api_key_request
from app.services.s3 import (
    extract_segment_tag_from_s3_key,
    get_pending_template_prefix,
    get_quarantine_template_prefix,
    get_s3_client,
    get_template_prefix,
    resolve_pending_template_s3_key,
    resolve_quarantine_template_s3_key,
    resolve_template_s3_key,
)
from app.utils.segments import (
    get_segment_tag_from_s3_metadata,
    normalize_segment_tag_or_error,
)
from app.utils.filenames import (
    extract_template_name,
    extract_template_uuid,
    validate_template_filename_or_error,
    validate_template_name_or_error,
)
from app.utils.http import error_response, get_s3_or_error, normalize_customer_id_or_error, validate_template_id
from app.utils.salesforce import normalize_salesforce_customer_id
from app.utils.template_magic import (
    MAGIC_ERROR_DOCX_MISMATCH,
    MAGIC_ERROR_HTML_BINARY_CONTENT,
    MAGIC_ERROR_HTML_SIGNATURE_MISSING,
    MAGIC_ERROR_PDF_MISMATCH,
    MAGIC_ERROR_UNSUPPORTED_EXTENSION,
    TEMPLATE_SIGNATURE_PROBE_BYTES,
    get_magic_error_code,
    validate_template_magic_bytes_or_error,
)
from app.utils.template_limits import (
    get_template_max_upload_bytes,
    validate_template_size_or_error,
)
from app.utils.template_formats import (
    SUPPORTED_TEMPLATE_EXTENSIONS,
    get_template_content_type,
    get_template_extension,
    is_supported_template_extension,
)
from app.validation_limits import (
    CUSTOMER_ID_MAX_LEN,
    CUSTOMER_ID_MIN_LEN,
    MAX_SEGMENT_TAG_LEN,
    MAX_TEMPLATE_ID_LEN,
    MIN_NON_EMPTY_LEN,
    PRESIGN_EXPIRES_IN_SECONDS,
)



router = APIRouter(dependencies=[Depends(authorize_api_key_request)])


def _active_template_key_from_pending_key(pending_key: str, customer_id: str) -> str | None:
    pending_prefix = get_pending_template_prefix(customer_id)
    active_prefix = get_template_prefix(customer_id)
    pending_prefix_with_slash = f"{pending_prefix}/"
    if not pending_key.startswith(pending_prefix_with_slash):
        return None
    relative = pending_key[len(pending_prefix_with_slash) :]
    return f"{active_prefix}/{relative}"


def _quarantine_template_key_from_pending_key(pending_key: str, customer_id: str) -> str | None:
    pending_prefix = get_pending_template_prefix(customer_id)
    quarantine_prefix = get_quarantine_template_prefix(customer_id)
    pending_prefix_with_slash = f"{pending_prefix}/"
    if not pending_key.startswith(pending_prefix_with_slash):
        return None
    relative = pending_key[len(pending_prefix_with_slash) :]
    return f"{quarantine_prefix}/{relative}"


def _map_magic_error_to_reason_code(magic_error: str) -> str:
    code = get_magic_error_code(magic_error)
    if code in {
        MAGIC_ERROR_PDF_MISMATCH,
        MAGIC_ERROR_DOCX_MISMATCH,
        MAGIC_ERROR_HTML_BINARY_CONTENT,
        MAGIC_ERROR_HTML_SIGNATURE_MISSING,
    }:
        return code
    if code == MAGIC_ERROR_UNSUPPORTED_EXTENSION:
        return "unsupported_extension"
    return "validation_failed"


def _quarantine_pending_template(
    s3,
    bucket: str,
    *,
    pending_key: str,
    quarantine_key: str,
    metadata: dict | None,
    reason_code: str,
) -> None:
    quarantine_metadata = dict(metadata or {})
    quarantine_metadata["validation-status"] = "rejected"
    quarantine_metadata["validation-reason"] = reason_code
    s3.copy_object(
        Bucket=bucket,
        CopySource={"Bucket": bucket, "Key": pending_key},
        Key=quarantine_key,
        MetadataDirective="REPLACE",
        Metadata=quarantine_metadata,
    )
    s3.delete_object(Bucket=bucket, Key=pending_key)


@router.post(
    "/templates",
    response_model=TemplatePresignResponse,
    summary="Create template upload URL",
    description=(
        "Returns a presigned S3 POST payload to upload a template (.pdf, .docx, .html). "
        "template_filename must include extension; upload must use multipart form fields."
    ),
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        409: {"description": "Template filename already exists for this customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid request payload"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def presign_template_upload(payload: TemplatePresignRequest):
    try:
        customer_id = normalize_salesforce_customer_id(payload.customer_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    sanitized, filename_error = validate_template_filename_or_error(
        payload.template_filename
    )
    if filename_error:
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail=filename_error,
        )

    extension = get_template_extension(sanitized)
    if extension is None:
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail=(
                "template_filename must include a file extension: "
                + ", ".join(f".{ext}" for ext in SUPPORTED_TEMPLATE_EXTENSIONS)
            ),
        )
    if not is_supported_template_extension(extension):
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail=(
                "template_filename must end with one of: "
                + ", ".join(f".{ext}" for ext in SUPPORTED_TEMPLATE_EXTENSIONS)
            ),
        )
    content_type = get_template_content_type(sanitized)
    if not content_type:
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail="template_filename extension is unsupported",
        )
    segment_tag, segment_err = normalize_segment_tag_or_error(payload.segment_tag)
    if segment_err:
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail=segment_err,
        )

    s3_info, err = get_s3_or_error()
    if err:
        raise HTTPException(
            status_code=HTTP_STATUS_SERVER_ERROR,
            detail=err,
        )
    bucket, region = s3_info
    s3 = get_s3_client(region)

    template_prefix = get_template_prefix(customer_id, segment_tag)

    continuation_token = None
    while True:
        list_kwargs = {"Bucket": bucket, "Prefix": f"{template_prefix}/"}
        if continuation_token:
            list_kwargs["ContinuationToken"] = continuation_token
        existing = s3.list_objects_v2(**list_kwargs)
        for obj in existing.get("Contents", []):
            key = obj.get("Key", "")
            if key.endswith(f"_{sanitized}"):
                raise HTTPException(
                    status_code=409,
                    detail="template filename already exists for this customer",
                )
        if not existing.get("IsTruncated"):
            break
        continuation_token = existing.get("NextContinuationToken")

    template_id = str(uuid4())
    stored_name = f"{template_id}_{sanitized}"
    key = f"{get_pending_template_prefix(customer_id, segment_tag)}/{stored_name}"

    upload_fields = {"Content-Type": content_type}
    post_conditions = [{"Content-Type": content_type}]
    post_conditions.append(["content-length-range", 1, get_template_max_upload_bytes()])
    if segment_tag:
        upload_fields["x-amz-meta-segment-tag"] = segment_tag
        post_conditions.append({"x-amz-meta-segment-tag": segment_tag})

    presigned_post = s3.generate_presigned_post(
        Bucket=bucket,
        Key=key,
        Fields=upload_fields,
        Conditions=post_conditions,
        ExpiresIn=PRESIGN_EXPIRES_IN_SECONDS,
    )
    return {
        "template_id": stored_name,
        "upload_url": presigned_post["url"],
        "upload_fields": presigned_post["fields"],
        "expires_in": PRESIGN_EXPIRES_IN_SECONDS,
    }


@router.get(
    "/templates",
    response_model=TemplateListResponse,
    summary="List templates for a customer",
    description="Lists uploaded templates for a specific customer account.",
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def list_templates(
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
        return JSONResponse(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            content={"status": "failed", "templates": [], "error": err},
        )

    s3_info, err = get_s3_or_error()
    if err:
        return JSONResponse(
            status_code=HTTP_STATUS_SERVER_ERROR,
            content={"status": "failed", "templates": [], "error": err},
        )
    bucket, region = s3_info
    s3 = get_s3_client(region)
    segment_filter, segment_err = normalize_segment_tag_or_error(segment_tag)
    if segment_err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, segment_err)

    template_prefix = get_template_prefix(customer_id)

    templates = []
    continuation_token = None
    while True:
        list_kwargs = {"Bucket": bucket, "Prefix": f"{template_prefix}/"}
        if continuation_token:
            list_kwargs["ContinuationToken"] = continuation_token
        page = s3.list_objects_v2(**list_kwargs)
        for obj in page.get("Contents", []):
            key = obj.get("Key", "")
            template_id = key.rsplit("/", 1)[-1]
            item_segment = extract_segment_tag_from_s3_key(
                key, collection="templates", customer_id=customer_id
            )
            if item_segment is None:
                head = s3.head_object(Bucket=bucket, Key=key)
                item_segment = get_segment_tag_from_s3_metadata(head.get("Metadata"))
            if segment_filter and item_segment != segment_filter:
                continue
            templates.append(
                {
                    "template_id": template_id,
                    "template_name": extract_template_name(template_id),
                    "segment_tag": item_segment,
                    "uploaded_at": obj["LastModified"].isoformat(),
                    "size_bytes": int(obj.get("Size", 0)),
                }
            )
        if not page.get("IsTruncated"):
            break
        continuation_token = page.get("NextContinuationToken")

    status = "empty" if not templates else "ok"
    return {"status": status, "templates": templates}


@router.get(
    "/templates/{customer_id}/{template_id}/status",
    response_model=TemplateStatusResponse,
    summary="Get template validation status",
    description=(
        "Returns validation status for a template upload. "
        "If the template is still pending, this endpoint runs validation and "
        "promotes valid templates into active storage."
    ),
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        404: {"description": "Template not found for customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id or template_id"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def get_template_status(
    customer_id: str = ApiPath(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    ),
    template_id: str = ApiPath(
        ..., min_length=MIN_NON_EMPTY_LEN, max_length=MAX_TEMPLATE_ID_LEN, description="Template identifier returned on upload"
    ),
):
    customer_id, err = normalize_customer_id_or_error(customer_id)
    if err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, err)

    template_error = validate_template_id(template_id)
    if template_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, template_error)

    s3_info, err = get_s3_or_error()
    if err:
        return error_response(HTTP_STATUS_SERVER_ERROR, err)
    bucket, region = s3_info
    s3 = get_s3_client(region)

    active_key = resolve_template_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, template_id=template_id
    )
    if active_key:
        return {
            "status": "ok",
            "template_id": template_id,
            "validation_status": "accepted",
            "reason_code": None,
        }

    pending_key = resolve_pending_template_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, template_id=template_id
    )
    if pending_key:
        quarantine_key = _quarantine_template_key_from_pending_key(pending_key, customer_id)
        active_key = _active_template_key_from_pending_key(pending_key, customer_id)
        if not quarantine_key or not active_key:
            return error_response(HTTP_STATUS_SERVER_ERROR, "failed to resolve template keys")
        try:
            head = s3.head_object(Bucket=bucket, Key=pending_key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return {
                    "status": "ok",
                    "template_id": template_id,
                    "validation_status": "pending",
                    "reason_code": None,
                }
            return error_response(HTTP_STATUS_SERVER_ERROR, "failed to read pending template")

        template_size = int(head.get("ContentLength", 0))
        template_size_error = validate_template_size_or_error(template_size)
        if template_size_error:
            try:
                _quarantine_pending_template(
                    s3,
                    bucket,
                    pending_key=pending_key,
                    quarantine_key=quarantine_key,
                    metadata=head.get("Metadata"),
                    reason_code="file_too_large",
                )
            except ClientError:
                return error_response(HTTP_STATUS_SERVER_ERROR, "failed to quarantine template")
            return {
                "status": "ok",
                "template_id": template_id,
                "validation_status": "rejected",
                "reason_code": "file_too_large",
            }

        try:
            probe = s3.get_object(
                Bucket=bucket,
                Key=pending_key,
                Range=f"bytes=0-{TEMPLATE_SIGNATURE_PROBE_BYTES - 1}",
            )
            probe_bytes = probe["Body"].read()
        except ClientError:
            return error_response(HTTP_STATUS_SERVER_ERROR, "failed to inspect template signature")

        magic_error = validate_template_magic_bytes_or_error(template_id, probe_bytes)
        if magic_error:
            reason_code = _map_magic_error_to_reason_code(magic_error)
            try:
                _quarantine_pending_template(
                    s3,
                    bucket,
                    pending_key=pending_key,
                    quarantine_key=quarantine_key,
                    metadata=head.get("Metadata"),
                    reason_code=reason_code,
                )
            except ClientError:
                return error_response(HTTP_STATUS_SERVER_ERROR, "failed to quarantine template")
            return {
                "status": "ok",
                "template_id": template_id,
                "validation_status": "rejected",
                "reason_code": reason_code,
            }

        try:
            s3.copy_object(
                Bucket=bucket,
                CopySource={"Bucket": bucket, "Key": pending_key},
                Key=active_key,
                MetadataDirective="COPY",
            )
            s3.delete_object(Bucket=bucket, Key=pending_key)
        except ClientError:
            return error_response(HTTP_STATUS_SERVER_ERROR, "failed to finalize template")
        return {
            "status": "ok",
            "template_id": template_id,
            "validation_status": "accepted",
            "reason_code": None,
        }

    quarantine_key = resolve_quarantine_template_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, template_id=template_id
    )
    if quarantine_key:
        try:
            head = s3.head_object(Bucket=bucket, Key=quarantine_key)
            reason_code = (head.get("Metadata") or {}).get("validation-reason") or "validation_failed"
        except ClientError:
            reason_code = "validation_failed"
        return {
            "status": "ok",
            "template_id": template_id,
            "validation_status": "rejected",
            "reason_code": reason_code,
        }

    return error_response(404, "template_id not found for customer_id")


@router.get(
    "/templates/{customer_id}/{template_id}",
    response_model=TemplateGetResponse,
    summary="Get a template download URL",
    description="Returns a presigned URL and metadata for a specific template.",
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        404: {"description": "Template not found for customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id or template_id"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def get_template(
    customer_id: str = ApiPath(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    ),
    template_id: str = ApiPath(
        ..., min_length=MIN_NON_EMPTY_LEN, max_length=MAX_TEMPLATE_ID_LEN, description="Template identifier returned on upload"
    ),
):
    customer_id, err = normalize_customer_id_or_error(customer_id)
    if err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, err)

    template_error = validate_template_id(template_id)
    if template_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, template_error)

    s3_info, err = get_s3_or_error()
    if err:
        return error_response(HTTP_STATUS_SERVER_ERROR, err)
    bucket, region = s3_info
    s3 = get_s3_client(region)

    key = resolve_template_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, template_id=template_id
    )
    if not key:
        return JSONResponse(
            status_code=404,
            content={"status": "failed", "error": "template_id not found for customer_id"},
        )
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "404":
            return JSONResponse(
                status_code=404,
                content={"status": "failed", "error": "template_id not found for customer_id"},
            )
        raise
    template_size = int(head.get("ContentLength", 0))
    template_size_error = validate_template_size_or_error(template_size)
    if template_size_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, template_size_error)

    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket, "Key": key},
        ExpiresIn=PRESIGN_EXPIRES_IN_SECONDS,
    )

    return {
        "status": "ok",
        "url": url,
        "template_name": extract_template_name(template_id),
        "segment_tag": (
            extract_segment_tag_from_s3_key(key, collection="templates", customer_id=customer_id)
            or get_segment_tag_from_s3_metadata(head.get("Metadata"))
        ),
        "uploaded_at": head["LastModified"].isoformat(),
        "size_bytes": template_size,
    }


@router.get(
    "/templates/{customer_id}/{template_id}/preview",
    response_model=TemplatePreviewResponse,
    summary="Get a template preview URL",
    description="Returns an inline-ready presigned URL and metadata for a specific template.",
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        404: {"description": "Template not found for customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id or template_id"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def get_template_preview(
    customer_id: str = ApiPath(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    ),
    template_id: str = ApiPath(
        ..., min_length=MIN_NON_EMPTY_LEN, max_length=MAX_TEMPLATE_ID_LEN, description="Template identifier returned on upload"
    ),
):
    customer_id, err = normalize_customer_id_or_error(customer_id)
    if err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, err)

    template_error = validate_template_id(template_id)
    if template_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, template_error)

    s3_info, err = get_s3_or_error()
    if err:
        return error_response(HTTP_STATUS_SERVER_ERROR, err)
    bucket, region = s3_info
    s3 = get_s3_client(region)

    key = resolve_template_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, template_id=template_id
    )
    if not key:
        return JSONResponse(
            status_code=404,
            content={"status": "failed", "error": "template_id not found for customer_id"},
        )
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "404":
            return JSONResponse(
                status_code=404,
                content={"status": "failed", "error": "template_id not found for customer_id"},
            )
        raise
    template_size = int(head.get("ContentLength", 0))
    template_size_error = validate_template_size_or_error(template_size)
    if template_size_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, template_size_error)

    template_name = extract_template_name(template_id)
    preview_content_type = (
        get_template_content_type(template_id)
        or head.get("ContentType")
        or "application/octet-stream"
    )
    preview_url = s3.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": bucket,
            "Key": key,
            "ResponseContentType": preview_content_type,
            "ResponseContentDisposition": f'inline; filename="{template_name}"',
        },
        ExpiresIn=PRESIGN_EXPIRES_IN_SECONDS,
    )

    return {
        "status": "ok",
        "preview_url": preview_url,
        "expires_in": PRESIGN_EXPIRES_IN_SECONDS,
        "template_name": template_name,
        "segment_tag": (
            extract_segment_tag_from_s3_key(key, collection="templates", customer_id=customer_id)
            or get_segment_tag_from_s3_metadata(head.get("Metadata"))
        ),
        "uploaded_at": head["LastModified"].isoformat(),
        "size_bytes": template_size,
    }


@router.patch(
    "/templates/{customer_id}/{template_id}",
    response_model=TemplateRenameResponse,
    summary="Rename a template",
    description="Renames the template while keeping the same UUID.",
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        409: {"description": "Template filename already exists for this customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id, template_id, or template_name"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def rename_template(
    payload: TemplateRenameRequest,
    customer_id: str = ApiPath(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    ),
    template_id: str = ApiPath(
        ..., min_length=MIN_NON_EMPTY_LEN, max_length=MAX_TEMPLATE_ID_LEN, description="Template identifier to rename"
    ),
):
    customer_id, err = normalize_customer_id_or_error(customer_id)
    if err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, err)

    template_error = validate_template_id(template_id)
    if template_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, template_error)

    sanitized, template_name_error = validate_template_name_or_error(
        payload.template_name
    )
    if template_name_error:
        return JSONResponse(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            content={"status": "failed", "error": template_name_error},
        )
    existing_extension = get_template_extension(template_id)
    extension = get_template_extension(sanitized)
    if extension is None:
        return JSONResponse(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            content={
                "status": "failed",
                "error": (
                    "template_name must include a file extension: "
                    + ", ".join(f".{ext}" for ext in SUPPORTED_TEMPLATE_EXTENSIONS)
                ),
            },
        )
    if not is_supported_template_extension(extension):
        return JSONResponse(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            content={
                "status": "failed",
                "error": (
                    "template_name must end with one of: "
                    + ", ".join(f".{ext}" for ext in SUPPORTED_TEMPLATE_EXTENSIONS)
                ),
            },
        )
    if (
        is_supported_template_extension(existing_extension)
        and existing_extension != extension
    ):
        return JSONResponse(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            content={
                "status": "failed",
                "error": "template_name extension must match existing template format",
            },
        )

    s3_info, err = get_s3_or_error()
    if err:
        return error_response(HTTP_STATUS_SERVER_ERROR, err)
    bucket, region = s3_info
    s3 = get_s3_client(region)
    old_key = resolve_template_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, template_id=template_id
    )
    if not old_key:
        return error_response(404, "template_id not found for customer_id")
    try:
        existing_template_head = s3.head_object(Bucket=bucket, Key=old_key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "404":
            return error_response(404, "template_id not found for customer_id")
        return error_response(HTTP_STATUS_SERVER_ERROR, "failed to fetch template")
    existing_segment = get_segment_tag_from_s3_metadata(
        existing_template_head.get("Metadata")
    )

    key_segment = extract_segment_tag_from_s3_key(
        old_key, collection="templates", customer_id=customer_id
    )
    if key_segment is not None:
        existing_segment = key_segment

    template_prefix = get_template_prefix(customer_id, existing_segment)

    continuation_token = None
    while True:
        list_kwargs = {"Bucket": bucket, "Prefix": f"{template_prefix}/"}
        if continuation_token:
            list_kwargs["ContinuationToken"] = continuation_token
        existing = s3.list_objects_v2(**list_kwargs)
        for obj in existing.get("Contents", []):
            key = obj.get("Key", "")
            if key.endswith(f"_{sanitized}"):
                existing_head = s3.head_object(Bucket=bucket, Key=key)
                listed_segment = get_segment_tag_from_s3_metadata(
                    existing_head.get("Metadata")
                )
                if listed_segment != existing_segment:
                    continue
                return JSONResponse(
                    status_code=409,
                    content={
                        "status": "failed",
                        "error": "template filename already exists for this customer",
                    },
                )
        if not existing.get("IsTruncated"):
            break
        continuation_token = existing.get("NextContinuationToken")

    try:
        template_uuid = extract_template_uuid(template_id)
    except ValueError as exc:
        return JSONResponse(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            content={"status": "failed", "error": str(exc)},
        )

    new_template_id = f"{template_uuid}_{sanitized}"
    new_key = f"{template_prefix}/{new_template_id}"

    try:
        s3.copy_object(
            Bucket=bucket,
            CopySource={"Bucket": bucket, "Key": old_key},
            Key=new_key,
            MetadataDirective="COPY",
        )
        s3.delete_object(Bucket=bucket, Key=old_key)
    except ClientError:
        return JSONResponse(
            status_code=HTTP_STATUS_SERVER_ERROR,
            content={"status": "failed", "error": "failed to rename template"},
        )

    return {"status": "ok", "template_id": new_template_id}


@router.delete(
    "/templates/{customer_id}/{template_id}",
    response_model=TemplateDeleteResponse,
    summary="Delete a template",
    description="Deletes a template object for the provided customer and template_id.",
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        404: {"description": "Template not found for customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id or template_id"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def delete_template(
    customer_id: str = ApiPath(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    ),
    template_id: str = ApiPath(
        ..., min_length=MIN_NON_EMPTY_LEN, max_length=MAX_TEMPLATE_ID_LEN, description="Template identifier to delete"
    ),
):
    customer_id, err = normalize_customer_id_or_error(customer_id)
    if err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, err)

    template_error = validate_template_id(template_id)
    if template_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, template_error)

    s3_info, err = get_s3_or_error()
    if err:
        return error_response(HTTP_STATUS_SERVER_ERROR, err)
    bucket, region = s3_info
    s3 = get_s3_client(region)

    key = resolve_template_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, template_id=template_id
    )
    if not key:
        return error_response(404, "template_id not found for customer_id")
    try:
        s3.head_object(Bucket=bucket, Key=key)
        s3.delete_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "404":
            return error_response(404, "template_id not found for customer_id")
        return error_response(HTTP_STATUS_SERVER_ERROR, "failed to delete template")

    return {"status": "ok"}


@router.put(
    "/templates/{customer_id}/{template_id}",
    response_model=TemplateUpdateResponse,
    summary="Update template content",
    description=(
        "Returns a presigned S3 POST payload to replace template content. "
        "Upload must use multipart form fields."
    ),
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        404: {"description": "Template not found for customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid customer_id or template_id"},
        HTTP_STATUS_SERVER_ERROR: {"description": "S3 configuration/runtime error"},
    },
)
async def update_template(
    customer_id: str = ApiPath(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    ),
    template_id: str = ApiPath(
        ..., min_length=MIN_NON_EMPTY_LEN, max_length=MAX_TEMPLATE_ID_LEN, description="Template identifier to replace"
    ),
):
    customer_id, err = normalize_customer_id_or_error(customer_id)
    if err:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, err)

    template_error = validate_template_id(template_id)
    if template_error:
        return error_response(HTTP_STATUS_UNPROCESSABLE_ENTITY, template_error)
    extension = get_template_extension(template_id)
    if not is_supported_template_extension(extension):
        return error_response(
            HTTP_STATUS_UNPROCESSABLE_ENTITY,
            "template_id must end with one of: "
            + ", ".join(f".{ext}" for ext in SUPPORTED_TEMPLATE_EXTENSIONS),
        )

    s3_info, err = get_s3_or_error()
    if err:
        return error_response(HTTP_STATUS_SERVER_ERROR, err)
    bucket, region = s3_info
    s3 = get_s3_client(region)

    key = resolve_template_s3_key(
        s3=s3, bucket=bucket, customer_id=customer_id, template_id=template_id
    )
    if not key:
        return error_response(404, "template_id not found for customer_id")
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "404":
            return error_response(404, "template_id not found for customer_id")
        return error_response(HTTP_STATUS_SERVER_ERROR, "failed to update template")

    content_type = get_template_content_type(template_id) or "application/octet-stream"
    key_segment = extract_segment_tag_from_s3_key(
        key, collection="templates", customer_id=customer_id
    )
    existing_segment = key_segment or get_segment_tag_from_s3_metadata(head.get("Metadata"))
    upload_fields = {"Content-Type": content_type}
    post_conditions = [{"Content-Type": content_type}]
    post_conditions.append(["content-length-range", 1, get_template_max_upload_bytes()])
    if existing_segment:
        upload_fields["x-amz-meta-segment-tag"] = existing_segment
        post_conditions.append({"x-amz-meta-segment-tag": existing_segment})
    pending_key = f"{get_pending_template_prefix(customer_id, existing_segment)}/{template_id}"

    presigned_post = s3.generate_presigned_post(
        Bucket=bucket,
        Key=pending_key,
        Fields=upload_fields,
        Conditions=post_conditions,
        ExpiresIn=PRESIGN_EXPIRES_IN_SECONDS,
    )

    return {
        "status": "ok",
        "upload_url": presigned_post["url"],
        "upload_fields": presigned_post["fields"],
        "expires_in": PRESIGN_EXPIRES_IN_SECONDS,
    }
