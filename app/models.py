from pydantic import BaseModel, ConfigDict, Field
from typing import Annotated, List, Optional, Literal

from app.validation_limits import (
    CUSTOMER_ID_MAX_LEN,
    CUSTOMER_ID_MIN_LEN,
    MAX_SEGMENT_TAG_LEN,
    MAX_BOX_DIMENSION,
    MAX_CALLBACK_URL_LEN,
    MAX_COORDINATE,
    MAX_FONT_FAMILY_LEN,
    MAX_OPPORTUNITY_ID_LEN,
    MAX_PAGE_NUMBER,
    MAX_PRESIGN_EXPIRES_IN,
    MAX_TEMPLATE_FILENAME_LEN,
    MAX_TEMPLATE_ID_LEN,
    MAX_TEMPLATE_RENAME_LEN,
    MAX_TEXT_CONTENT_LEN,
    MAX_TEXT_ITEM_LENGTH,
    MAX_TEXT_ITEMS,
    MAX_TEXT_LANGUAGE_LEN,
    MIN_LANGUAGE_CODE_LEN,
    MIN_NON_EMPTY_LEN,
)


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: Annotated[
        int, Field(ge=1, le=MAX_PAGE_NUMBER, description="1-based page number")
    ]
    x: Annotated[
        int,
        Field(
            ge=0,
            le=MAX_COORDINATE,
            description="Left X coordinate (top-left origin)",
        ),
    ]
    y: Annotated[
        int,
        Field(
            ge=0,
            le=MAX_COORDINATE,
            description="Top Y coordinate (top-left origin)",
        ),
    ]
    width: Annotated[
        int, Field(gt=0, le=MAX_BOX_DIMENSION, description="Text box width")
    ]
    height: Annotated[
        int, Field(gt=0, le=MAX_BOX_DIMENSION, description="Text box height")
    ]


class Align(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: Optional[Literal["left", "center", "right"]] = Field(
        None, description="Horizontal alignment inside the text box"
    )
    y: Optional[Literal["top", "middle", "center", "bottom"]] = Field(
        None, description="Vertical alignment inside the text box"
    )


class Style(BaseModel):
    model_config = ConfigDict(extra="forbid")

    font_family: Optional[str] = Field(
        None, max_length=MAX_FONT_FAMILY_LEN, description="Font family name"
    )
    font_size: Optional[
        Annotated[int, Field(gt=0, description="Font size in points")]
    ] = None
    bold: Optional[bool] = Field(None, description="Bold text")
    color: Optional[
        Annotated[
            str,
            Field(
                pattern=r"^#[0-9A-Fa-f]{6}$", description="Hex color in #RRGGBB format"
            ),
        ]
    ] = None
    align: Optional[Align] = Field(None, description="Horizontal/vertical alignment")
    wrap: Optional[bool] = Field(None, description="Enable word-wrapping")


class TextItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(
        ...,
        min_length=MIN_NON_EMPTY_LEN,
        max_length=MAX_TEXT_CONTENT_LEN,
        description="Text content to render",
    )
    language: str = Field(
        "en",
        min_length=MIN_LANGUAGE_CODE_LEN,
        max_length=MAX_TEXT_LANGUAGE_LEN,
        description="Language code, e.g. en or ar",
    )
    position: Position = Field(..., description="Position and box size")
    style: Optional[Style] = Field(None, description="Text styling options")
    max_length: Optional[
        Annotated[
            int,
            Field(
                gt=0,
                le=MAX_TEXT_ITEM_LENGTH,
                description="Max character length before truncation",
            ),
        ]
    ] = None
    truncate_mode: Literal["ellipsis", "cut"] = Field(
        "ellipsis", description="Truncation mode when text exceeds max_length"
    )


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flatten: bool = Field(False, description="Flatten PDF content after rendering")
    callback_url: Optional[str] = Field(
        None,
        max_length=MAX_CALLBACK_URL_LEN,
        description="Webhook callback URL for async results",
    )
    opportunity_id: Optional[str] = Field(
        None,
        max_length=MAX_OPPORTUNITY_ID_LEN,
        description="External tracking ID",
    )
    strict_validation: bool = Field(
        False, description="Raise errors instead of warnings when validating"
    )
    presign_expires_in: Optional[
        Annotated[
            int,
            Field(
                gt=0,
                le=MAX_PRESIGN_EXPIRES_IN,
                description="Presigned URL expiration in seconds",
            ),
        ]
    ] = None


class GenerateRequest(BaseModel):
    customer_id: str = Field(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    )
    template_id: str = Field(
        ...,
        min_length=MIN_NON_EMPTY_LEN,
        max_length=MAX_TEMPLATE_ID_LEN,
        description="Template identifier; generation currently supports .pdf only",
    )
    texts: List[TextItem] = Field(
        ...,
        min_length=MIN_NON_EMPTY_LEN,
        max_length=MAX_TEXT_ITEMS,
        description="List of text elements to render",
    )
    options: Options = Field(default_factory=Options, description="Request options")

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "template_id": "1ca3d285-da21-4a86-9785-e0a8b32787d5_arabic_dld_template.pdf",
                    "customer_id": "00Dxx0000000000AAA",
                    "texts": [
                        {
                            "content": "John Doe",
                            "language": "en",
                            "position": {
                                "page": 1,
                                "x": 108,
                                "y": 233,
                                "width": 180,
                                "height": 25,
                            },
                            "style": {
                                "font_size": 8,
                                "bold": True,
                                "color": "#FF0000",
                                "align": {"x": "center", "y": "center"},
                                "wrap": True,
                            },
                            "max_length": 80,
                            "truncate_mode": "ellipsis",
                        },
                        {
                            "content": "جون دو",
                            "language": "ar",
                            "position": {
                                "page": 1,
                                "x": 300,
                                "y": 233,
                                "width": 180,
                                "height": 25,
                            },
                            "style": {
                                "font_family": "Amiri",
                                "font_size": 9,
                                "align": {"y": "center"},
                                "wrap": True,
                            },
                            "max_length": 80,
                            "truncate_mode": "ellipsis",
                        },
                    ],
                    "options": {
                        "flatten": False,
                        "callback_url": "https://webhook.site/your-id",
                        "opportunity_id": "006xx...",
                        "strict_validation": False,
                        "presign_expires_in": 86400,
                    },
                }
            ]
        },
    )


class GenerateQueuedResponse(BaseModel):
    status: str = Field(..., description="queued")
    job_id: str = Field(..., description="Queued job identifier")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status": "queued",
                    "job_id": "9497c4f9-8634-42a4-8a2a-ec6ffb1d8e33",
                }
            ]
        }
    }


class TemplatePresignRequest(BaseModel):
    customer_id: str = Field(
        ...,
        min_length=CUSTOMER_ID_MIN_LEN,
        max_length=CUSTOMER_ID_MAX_LEN,
        description="Salesforce account ID (15 or 18 chars)",
    )
    segment_tag: Optional[str] = Field(
        None,
        min_length=MIN_NON_EMPTY_LEN,
        max_length=MAX_SEGMENT_TAG_LEN,
        description=(
            "Optional segment label within a customer account; "
            "letters, digits, '.', '_', '-' (max 64)"
        ),
    )
    template_filename: str = Field(
        ...,
        min_length=MIN_NON_EMPTY_LEN,
        max_length=MAX_TEMPLATE_FILENAME_LEN,
        description=(
            "Original template filename including extension (used for uniqueness); "
            "supported extensions: .pdf, .docx, .html"
        ),
    )

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "customer_id": "00D000000000000",
                    "segment_tag": "sales_team_a",
                    "template_filename": "arabic_dld_template.docx",
                }
            ]
        },
    )


class TemplatePresignResponse(BaseModel):
    template_id: str = Field(..., description="Stored template identifier")
    upload_url: str = Field(..., description="Presigned S3 POST URL for pending template upload")
    upload_fields: dict[str, str] = Field(
        ..., description="Multipart form fields to send exactly as returned when uploading to S3"
    )
    expires_in: int = Field(..., description="Upload URL expiry in seconds")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "template_id": "1ca3d285-da21-4a86-9785-e0a8b32787d5_arabic_dld_template.pdf",
                    "upload_url": "https://<bucket>.s3.<region>.amazonaws.com",
                    "upload_fields": {
                        "key": "<s3_key_prefix>/templates-pending/<customer_id>/<template_id>",
                        "Content-Type": "application/pdf",
                        "x-amz-algorithm": "AWS4-HMAC-SHA256",
                    },
                    "expires_in": 900,
                }
            ]
        }
    }


class TemplateListItem(BaseModel):
    template_id: str = Field(..., description="Stored template identifier")
    template_name: str = Field(..., description="Original template filename")
    segment_tag: Optional[str] = Field(
        None, description="Optional segment label"
    )
    uploaded_at: str = Field(..., description="Upload timestamp (S3 LastModified)")
    size_bytes: int = Field(..., description="Template size in bytes")


class TemplateListResponse(BaseModel):
    status: str = Field(..., description="ok | empty | failed")
    templates: List[TemplateListItem] = Field(default_factory=list)

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status": "ok",
                    "templates": [
                        {
                            "template_id": "1ca3d285-da21-4a86-9785-e0a8b32787d5_arabic_dld_template.pdf",
                            "template_name": "arabic_dld_template.pdf",
                            "segment_tag": "sales_team_a",
                            "uploaded_at": "2026-02-22T10:12:34.567000+00:00",
                            "size_bytes": 421376,
                        }
                    ],
                },
                {"status": "empty", "templates": []},
            ]
        }
    }


class TemplateGetResponse(BaseModel):
    status: str = Field(..., description="ok | failed")
    url: str | None = Field(None, description="Presigned URL for the template")
    template_name: str | None = Field(None, description="Original template filename")
    segment_tag: Optional[str] = Field(
        None, description="Optional segment label"
    )
    uploaded_at: str | None = Field(None, description="Upload timestamp (S3 LastModified)")
    size_bytes: int | None = Field(None, description="Template size in bytes")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status": "ok",
                    "url": "https://s3.<region>.amazonaws.com/<bucket>/<s3_key_prefix>/templates/<customer_id>/<template_id>?X-Amz-...",
                    "template_name": "arabic_dld_template.pdf",
                    "segment_tag": "sales_team_a",
                    "uploaded_at": "2026-02-22T10:12:34.567000+00:00",
                    "size_bytes": 421376,
                }
            ]
        }
    }


class TemplatePreviewResponse(BaseModel):
    status: str = Field(..., description="ok | failed")
    preview_url: str | None = Field(
        None, description="Presigned URL for inline template preview"
    )
    expires_in: int | None = Field(None, description="Preview URL expiry in seconds")
    template_name: str | None = Field(None, description="Original template filename")
    segment_tag: Optional[str] = Field(
        None, description="Optional segment label"
    )
    uploaded_at: str | None = Field(None, description="Upload timestamp (S3 LastModified)")
    size_bytes: int | None = Field(None, description="Template size in bytes")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status": "ok",
                    "preview_url": "https://s3.<region>.amazonaws.com/<bucket>/<s3_key_prefix>/templates/<customer_id>/<template_id>?response-content-type=application%2Fpdf&response-content-disposition=inline%3B%20filename%3D%22arabic_dld_template.pdf%22&X-Amz-...",
                    "expires_in": 900,
                    "template_name": "arabic_dld_template.pdf",
                    "segment_tag": "sales_team_a",
                    "uploaded_at": "2026-02-22T10:12:34.567000+00:00",
                    "size_bytes": 421376,
                }
            ]
        }
    }


class TemplateRenameRequest(BaseModel):
    template_name: str = Field(
        ...,
        min_length=MIN_NON_EMPTY_LEN,
        max_length=MAX_TEMPLATE_RENAME_LEN,
        description="New template filename",
    )

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"template_name": "arabic_dld_template_v2.pdf"}]
        },
    )


class TemplateRenameResponse(BaseModel):
    status: str = Field(..., description="ok | failed")
    template_id: str | None = Field(None, description="Updated template identifier")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status": "ok",
                    "template_id": "1ca3d285-da21-4a86-9785-e0a8b32787d5_arabic_dld_template_v2.pdf",
                }
            ]
        }
    }


class TemplateDeleteResponse(BaseModel):
    status: str = Field(..., description="ok | failed")

    model_config = {
        "json_schema_extra": {"examples": [{"status": "ok"}]}
    }


class TemplateUpdateResponse(BaseModel):
    status: str = Field(..., description="ok | failed")
    upload_url: str | None = Field(None, description="Presigned S3 POST URL for pending template upload")
    upload_fields: dict[str, str] | None = Field(
        None, description="Multipart form fields to send exactly as returned when uploading to S3"
    )
    expires_in: int | None = Field(None, description="Upload URL expiry in seconds")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status": "ok",
                    "upload_url": "https://<bucket>.s3.<region>.amazonaws.com",
                    "upload_fields": {
                        "key": "<s3_key_prefix>/templates-pending/<customer_id>/<template_id>",
                        "Content-Type": "application/pdf",
                        "x-amz-algorithm": "AWS4-HMAC-SHA256",
                    },
                    "expires_in": 900,
                }
            ]
        }
    }


class TemplateStatusResponse(BaseModel):
    status: str = Field(..., description="ok | failed")
    template_id: str | None = Field(None, description="Template identifier")
    validation_status: str | None = Field(None, description="pending | accepted | rejected")
    reason_code: str | None = Field(
        None,
        description=(
            "Validation failure reason for rejected templates: "
            "file_too_large | pdf_magic_mismatch | docx_magic_mismatch | "
            "html_binary_content | html_signature_missing | unsupported_extension | validation_failed"
        ),
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status": "ok",
                    "template_id": "1ca3d285-da21-4a86-9785-e0a8b32787d5_arabic_dld_template.pdf",
                    "validation_status": "accepted",
                    "reason_code": None,
                },
                {
                    "status": "ok",
                    "template_id": "1ca3d285-da21-4a86-9785-e0a8b32787d5_arabic_dld_template.pdf",
                    "validation_status": "rejected",
                    "reason_code": "pdf_magic_mismatch",
                },
            ]
        }
    }


class GeneratedFileListItem(BaseModel):
    file_id: str = Field(..., description="Generated file identifier (S3 object basename)")
    segment_tag: Optional[str] = Field(
        None, description="Optional segment label inherited from template"
    )
    generated_at: str = Field(..., description="Generation timestamp (S3 LastModified)")
    size_bytes: int = Field(..., description="File size in bytes")


class GeneratedListResponse(BaseModel):
    status: str = Field(..., description="ok | empty | failed")
    files: List[GeneratedFileListItem] = Field(default_factory=list)

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status": "ok",
                    "files": [
                        {
                            "file_id": "9497c4f9-8634-42a4-8a2a-ec6ffb1d8e33.pdf",
                            "segment_tag": "sales_team_a",
                            "generated_at": "2026-03-24T16:27:40+00:00",
                            "size_bytes": 4264817,
                        }
                    ],
                },
                {"status": "empty", "files": []},
            ]
        }
    }


class GeneratedGetResponse(BaseModel):
    status: str = Field(..., description="ok | failed")
    url: str | None = Field(None, description="Presigned URL for the generated file")
    segment_tag: Optional[str] = Field(
        None, description="Optional segment label inherited from template"
    )
    generated_at: str | None = Field(None, description="Generation timestamp (S3 LastModified)")
    size_bytes: int | None = Field(None, description="File size in bytes")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status": "ok",
                    "url": "https://s3.<region>.amazonaws.com/<bucket>/<s3_key_prefix>/generated/<customer_id>/<file_id>?X-Amz-...",
                    "segment_tag": "sales_team_a",
                    "generated_at": "2026-03-24T16:27:40+00:00",
                    "size_bytes": 4264817,
                }
            ]
        }
    }


class GeneratedDeleteResponse(BaseModel):
    status: str = Field(..., description="ok | failed")

    model_config = {
        "json_schema_extra": {"examples": [{"status": "ok"}]}
    }
