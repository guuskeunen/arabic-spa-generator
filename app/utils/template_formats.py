from typing import Optional


PDF_TEMPLATE_EXTENSION = "pdf"
DOCX_TEMPLATE_EXTENSION = "docx"
HTML_TEMPLATE_EXTENSION = "html"
SUPPORTED_TEMPLATE_EXTENSIONS = (
    PDF_TEMPLATE_EXTENSION,
    DOCX_TEMPLATE_EXTENSION,
    HTML_TEMPLATE_EXTENSION,
)

PDF_CONTENT_TYPE = "application/pdf"
DOCX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
HTML_CONTENT_TYPE = "text/html"

_CONTENT_TYPE_BY_EXTENSION = {
    PDF_TEMPLATE_EXTENSION: PDF_CONTENT_TYPE,
    DOCX_TEMPLATE_EXTENSION: DOCX_CONTENT_TYPE,
    HTML_TEMPLATE_EXTENSION: HTML_CONTENT_TYPE,
}


def get_template_extension(filename: str) -> Optional[str]:
    if "." not in filename:
        return None
    extension = filename.rsplit(".", 1)[-1].lower().strip()
    if not extension:
        return None
    return extension


def is_supported_template_extension(extension: Optional[str]) -> bool:
    if extension is None:
        return False
    return extension in SUPPORTED_TEMPLATE_EXTENSIONS


def get_template_content_type(filename: str) -> Optional[str]:
    extension = get_template_extension(filename)
    if not extension:
        return None
    return _CONTENT_TYPE_BY_EXTENSION.get(extension)


def get_template_upload_headers(filename: str) -> Optional[dict[str, str]]:
    content_type = get_template_content_type(filename)
    if not content_type:
        return None
    return {"Content-Type": content_type}


def is_pdf_template(filename: str) -> bool:
    return get_template_extension(filename) == PDF_TEMPLATE_EXTENSION
