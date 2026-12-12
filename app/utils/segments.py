import re


_SEGMENT_TAG_ALLOWED_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SEGMENT_TAG_VALID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SEGMENT_TAG_METADATA_KEY = "segment-tag"


def normalize_segment_tag_or_error(value: str | None) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    tag = value.strip()
    if not tag:
        return None, None

    if _SEGMENT_TAG_ALLOWED_RE.search(tag):
        return (
            None,
            "segment_tag contains invalid characters; use only letters, digits, '.', '_' and '-'",
        )
    if not _SEGMENT_TAG_VALID_RE.fullmatch(tag):
        return (
            None,
            "segment_tag must be 1-64 chars, start with a letter/digit, "
            "and only contain letters, digits, '.', '_', '-'",
        )
    return tag, None


def get_segment_tag_from_s3_metadata(metadata: dict | None) -> str | None:
    if not isinstance(metadata, dict):
        return None
    value = metadata.get(SEGMENT_TAG_METADATA_KEY)
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None
