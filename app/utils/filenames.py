import re
from uuid import UUID

SAFE_BASENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def is_safe_basename(value: str) -> bool:
    if not value or "/" in value or ".." in value:
        return False
    return bool(SAFE_BASENAME_RE.fullmatch(value))


def has_single_extension(value: str) -> bool:
    return value.count(".") == 1


def validate_template_filename_or_error(value: str) -> tuple[str | None, str | None]:
    filename = value.strip()
    if not filename:
        return None, "template_filename is required"
    if not is_safe_basename(filename):
        return (
            None,
            "template_filename contains invalid characters; use only letters, digits, '.', '_' and '-'",
        )
    if not has_single_extension(filename):
        return None, "template_filename can contain only one '.' character (the extension separator), for example: contract.pdf"
    return filename, None


def validate_template_name_or_error(value: str) -> tuple[str | None, str | None]:
    filename = value.strip()
    if not filename:
        return None, "template_name is required"
    if not is_safe_basename(filename):
        return (
            None,
            "template_name contains invalid characters; use only letters, digits, '.', '_' and '-'",
        )
    if not has_single_extension(filename):
        return None, "template_name can contain only one '.' character (the extension separator), for example: contract.pdf"
    return filename, None


def validate_template_id_format_or_error(template_id: str) -> str | None:
    if not template_id:
        return "template_id is required"
    if "/" in template_id or ".." in template_id:
        return "template_id contains invalid path characters"
    if "_" not in template_id:
        return "template_id is invalid"

    uuid_part, filename_part = template_id.split("_", 1)
    try:
        UUID(uuid_part)
    except ValueError:
        return "template_id is invalid"

    if not is_safe_basename(filename_part):
        return (
            "template_id is invalid: filename part must use only letters, digits, '.', '_' and '-'"
        )
    return None


def extract_template_name(template_id: str) -> str:
    if "_" not in template_id:
        return template_id
    return template_id.split("_", 1)[1]


def extract_template_uuid(template_id: str) -> str:
    if "_" not in template_id:
        raise ValueError("template_id is invalid")
    return template_id.split("_", 1)[0]
