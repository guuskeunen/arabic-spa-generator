import os

from app.validation_limits import MAX_TEMPLATE_UPLOAD_BYTES


def get_template_max_upload_bytes() -> int:
    raw = os.getenv("TEMPLATE_MAX_UPLOAD_BYTES", str(MAX_TEMPLATE_UPLOAD_BYTES)).strip()
    try:
        value = int(raw)
    except ValueError:
        return MAX_TEMPLATE_UPLOAD_BYTES
    return value if value > 0 else MAX_TEMPLATE_UPLOAD_BYTES


def template_size_error(size_bytes: int, *, field_name: str = "template") -> str:
    max_bytes = get_template_max_upload_bytes()
    return (
        f"{field_name} exceeds max upload size: {size_bytes} bytes; "
        f"limit is {max_bytes} bytes"
    )


def validate_template_size_or_error(size_bytes: int, *, field_name: str = "template") -> str | None:
    if size_bytes > get_template_max_upload_bytes():
        return template_size_error(size_bytes, field_name=field_name)
    return None
