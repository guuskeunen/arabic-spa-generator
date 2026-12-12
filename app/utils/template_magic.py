from app.utils.template_formats import (
    DOCX_TEMPLATE_EXTENSION,
    HTML_TEMPLATE_EXTENSION,
    PDF_TEMPLATE_EXTENSION,
    get_template_extension,
)


_PDF_MAGIC = b"%PDF-"
_ZIP_MAGIC = b"PK\x03\x04"
TEMPLATE_SIGNATURE_PROBE_BYTES = 4096
MAGIC_ERROR_PDF_MISMATCH = "pdf_magic_mismatch"
MAGIC_ERROR_DOCX_MISMATCH = "docx_magic_mismatch"
MAGIC_ERROR_HTML_BINARY_CONTENT = "html_binary_content"
MAGIC_ERROR_HTML_SIGNATURE_MISSING = "html_signature_missing"
MAGIC_ERROR_UNSUPPORTED_EXTENSION = "unsupported_extension"


def _looks_like_html(data: bytes) -> bool:
    # HTML has no fixed magic number; use conservative text sniffing.
    if not data:
        return False
    text = data.decode("utf-8", errors="ignore").lstrip("\ufeff").lstrip().lower()
    if text.startswith("<!doctype html") or text.startswith("<html"):
        return True
    return "<html" in text


def get_magic_error_code(magic_error: str) -> str:
    if not magic_error:
        return ""
    return magic_error.split(":", 1)[0].strip()


def validate_template_magic_bytes_or_error(template_id: str, data: bytes) -> str | None:
    extension = get_template_extension(template_id)
    if extension == PDF_TEMPLATE_EXTENSION:
        if data.startswith(_PDF_MAGIC):
            return None
        return (
            f"{MAGIC_ERROR_PDF_MISMATCH}: template content does not match .pdf magic bytes "
            "(expected file signature to start with %PDF-)"
        )
    if extension == DOCX_TEMPLATE_EXTENSION:
        if data.startswith(_ZIP_MAGIC):
            return None
        return (
            f"{MAGIC_ERROR_DOCX_MISMATCH}: template content does not match .docx magic bytes "
            "(expected ZIP signature PK\\x03\\x04)"
        )
    if extension == HTML_TEMPLATE_EXTENSION:
        if b"\x00" in data:
            return (
                f"{MAGIC_ERROR_HTML_BINARY_CONTENT}: template appears to be binary content or "
                "UTF-16 encoded text; expected UTF-8/ASCII HTML text"
            )
        if _looks_like_html(data):
            return None
        return (
            f"{MAGIC_ERROR_HTML_SIGNATURE_MISSING}: template content does not contain "
            "<!doctype html> or <html in the first 4096 bytes"
        )
    return f"{MAGIC_ERROR_UNSUPPORTED_EXTENSION}: template extension is unsupported for magic-byte inspection"
