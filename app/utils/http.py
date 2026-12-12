from fastapi.responses import JSONResponse

from app.constants_http import HTTP_STATUS_SERVER_ERROR, HTTP_STATUS_UNPROCESSABLE_ENTITY
from app.services.s3 import get_s3_bucket_and_region
from app.utils.filenames import validate_template_id_format_or_error
from app.utils.salesforce import normalize_salesforce_customer_id


def error_response(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content={"status": "failed", "error": message}
    )


def normalize_customer_id_or_error(customer_id: str) -> tuple[str | None, str | None]:
    try:
        return normalize_salesforce_customer_id(customer_id), None
    except ValueError as exc:
        return None, str(exc)


def validate_template_id(template_id: str) -> str | None:
    return validate_template_id_format_or_error(template_id)


def get_s3_or_error() -> tuple[tuple[str, str] | None, str | None]:
    try:
        return get_s3_bucket_and_region(), None
    except RuntimeError as exc:
        return None, str(exc)
