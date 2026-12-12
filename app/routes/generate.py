import os
import json
from uuid import uuid4
import boto3
from fastapi import APIRouter, Depends, HTTPException

from app.constants_http import (
    HTTP_STATUS_FORBIDDEN,
    HTTP_STATUS_SERVER_ERROR,
    HTTP_STATUS_UNAUTHORIZED,
    HTTP_STATUS_UNPROCESSABLE_ENTITY,
)
from app.models import GenerateQueuedResponse, GenerateRequest
from app.services.aws import get_aws_region
from app.services.authz import authorize_api_key_request
from app.utils.callbacks import is_valid_callback_url
from app.utils.http import validate_template_id
from app.utils.salesforce import normalize_salesforce_customer_id
from app.utils.template_formats import is_pdf_template


router = APIRouter(dependencies=[Depends(authorize_api_key_request)])


@router.post(
    "/generate-spa",
    response_model=GenerateQueuedResponse,
    summary="Queue SPA generation job",
    description=(
        "Validates input and enqueues an async PDF generation job to SQS. "
        "segment_tag is not accepted in this request; it is inferred from "
        "the template's storage path/metadata."
    ),
    responses={
        HTTP_STATUS_UNAUTHORIZED: {"description": "Missing or invalid API key"},
        HTTP_STATUS_FORBIDDEN: {"description": "API key not authorized for env/path/customer"},
        HTTP_STATUS_UNPROCESSABLE_ENTITY: {"description": "Invalid request payload"},
        HTTP_STATUS_SERVER_ERROR: {"description": "Server configuration/runtime error"},
    },
)
async def generate_spa(payload: GenerateRequest):
    data_dict = payload.model_dump()
    try:
        data_dict["customer_id"] = normalize_salesforce_customer_id(
            data_dict.get("customer_id", "")
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    template_id = data_dict.get("template_id")
    if not template_id:
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail="template_id is required",
        )
    template_error = validate_template_id(template_id)
    if template_error:
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail=template_error,
        )
    if not is_pdf_template(template_id):
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail="generation currently supports .pdf templates only",
        )
    callback_url = data_dict.get("options", {}).get("callback_url")
    if callback_url and not is_valid_callback_url(callback_url):
        raise HTTPException(
            status_code=HTTP_STATUS_UNPROCESSABLE_ENTITY,
            detail="options.callback_url must be a valid https URL allowed by callback policy",
        )

    sqs_url = os.getenv("SQS_QUEUE_URL")
    if not sqs_url:
        raise HTTPException(
            status_code=HTTP_STATUS_SERVER_ERROR,
            detail="SQS_QUEUE_URL is not configured",
        )
    try:
        region = get_aws_region()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=HTTP_STATUS_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    job_id = str(uuid4())
    sqs = boto3.client("sqs", region_name=region)
    sqs.send_message(
        QueueUrl=sqs_url,
        MessageBody=json.dumps(
            {"job_id": job_id, "payload": data_dict, "callback_url": callback_url}
        ),
    )

    return {"status": "queued", "job_id": job_id}
