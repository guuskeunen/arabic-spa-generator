import fitz  # pymupdf
from pathlib import Path
from typing import Dict, Any

from app.utils.pdf_helpers import (
    apply_vertical_alignment,
    compute_box,
    insert_text,
    resolve_alignment,
    resolve_font,
    reshape_arabic,
    warn_bounds,
    wrap_or_truncate,
)


def _render_pdf(template_path: Path | str, request_data: Dict[str, Any]):
    """Render text onto a PDF template and return (doc, warnings, options)."""
    doc = fitz.open(template_path)
    page = doc[0]
    options = request_data.get("options", {})
    strict = options.get("strict_validation", False)
    warnings: list[str] = []

    for text_item in request_data.get("texts", []):
        page_num = text_item["position"].get("page", 1) - 1
        if page_num < 0 or page_num >= len(doc):
            msg = f"Invalid page number {page_num+1} (doc has {len(doc)} pages)"
            warnings.append(msg)
            if strict:
                raise ValueError(msg)
            continue

        page = doc[page_num]

        # ── Get real page dimensions every time (modular & safe) ────────────────
        page_rect = page.rect
        page_width = page_rect.width  # e.g. 612.0
        page_height = page_rect.height  # e.g. 792.0

        # Optional: clean page to avoid geometry surprises
        page.clean_contents()

        content = text_item["content"]
        lang = text_item.get("language", "en").lower()
        style = text_item.get("style", {})
        pos = text_item["position"]

        _font_family, font_size, _bold, color_hex, fontname, fontfile = resolve_font(
            style
        )

        # Positioning
        x_left, x_right, y_top, y_bottom, box_height = compute_box(pos, font_size)
        box_width = x_right - x_left

        warn_bounds(
            x_left,
            x_right,
            y_top,
            y_bottom,
            box_width,
            box_height,
            page_width,
            page_height,
            warnings,
            strict,
        )

        align, align_y = resolve_alignment(style, lang)
        y_top, y_bottom = apply_vertical_alignment(
            y_top, box_height, fontname, fontfile, font_size, align_y
        )

        # Reshape Arabic
        if lang == "ar":
            content = reshape_arabic(content)

        # Wrapping/truncation
        max_len = text_item.get("max_length")
        truncate_mode = text_item.get("truncate_mode", "ellipsis")
        wrap_enabled = style.get("wrap", True)
        content = wrap_or_truncate(
            content,
            fontname,
            fontfile,
            font_size,
            box_width,
            box_height,
            max_len,
            truncate_mode,
            wrap_enabled,
            warnings,
        )

        rect = fitz.Rect(x_left, y_top, x_right, y_bottom)
        insert_text(
            page,
            rect,
            content,
            font_size,
            fontname,
            fontfile,
            color_hex,
            align,
            warnings,
            strict,
        )

    return doc, warnings, options


def generate_spa_pdf(
    template_path: Path | str, output_path: Path | str, request_data: Dict[str, Any]
):
    """Render text onto a PDF template and write to disk."""
    doc, warnings, options = _render_pdf(template_path, request_data)
    if options.get("flatten", False):
        for pg in doc:
            pg.clean_contents()
    doc.save(output_path, garbage=4, deflate=True, clean=True)
    doc.close()
    return warnings


def generate_spa_pdf_bytes(
    template_path: Path | str, request_data: Dict[str, Any]
):
    """Render text onto a PDF template and return bytes + warnings."""
    doc, warnings, options = _render_pdf(template_path, request_data)
    if options.get("flatten", False):
        for pg in doc:
            pg.clean_contents()
    pdf_bytes = doc.tobytes(garbage=4, deflate=True, clean=True)
    doc.close()
    return pdf_bytes, warnings
