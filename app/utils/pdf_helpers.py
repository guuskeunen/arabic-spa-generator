import fitz  # pymupdf
import arabic_reshaper
from bidi.algorithm import get_display
from pathlib import Path
from typing import Dict, Any

# Defaults / constants
DEFAULT_FONT_SIZE = 12
DEFAULT_POS_COORD = 100.0
DEFAULT_BOX_WIDTH = 200.0
LINE_HEIGHT_MULTIPLIER = 1.4
ELLIPSIS_LEN = 3
HEX_CHUNK_SIZE = 2
HEX_COMPONENTS = (0, 2, 4)
VALIGN_FACTORS = {"top": 0.0, "middle": 0.5, "center": 0.5, "bottom": 1.0}
ALIGN_MAP = {
    "left": fitz.TEXT_ALIGN_LEFT,
    "center": fitz.TEXT_ALIGN_CENTER,
    "right": fitz.TEXT_ALIGN_RIGHT,
}

# Font mapping – add more as needed (bold, etc.)
FONT_MAP = {
    "Arial": {  # Treat Arial as liberation sans
        "regular": "LiberationSans-Regular",
        "bold": "LiberationSans-Bold",
        "path": str(
            Path(__file__).parent.parent.parent / "fonts" / "LiberationSans-Regular.ttf"
        ),
        "bold_path": str(
            Path(__file__).parent.parent.parent / "fonts" / "LiberationSans-Bold.ttf"
        ),
    },
    "Amiri": {
        "regular": "Amiri-Regular",
        "bold": "Amiri-Bold",
        "path": str(
            Path(__file__).parent.parent.parent / "fonts" / "Amiri-Regular.ttf"
        ),
        "bold_path": str(
            Path(__file__).parent.parent.parent / "fonts" / "Amiri-Bold.ttf"
        ),
    },
}


def reshape_arabic(text: str) -> str:
    """Properly reshape and bidi Arabic text for PDF rendering."""
    reshaped = arabic_reshaper.reshape(text.strip())
    return get_display(reshaped)


def hex_to_rgb(hex_color: str) -> tuple:
    hex_color = hex_color.lstrip("#")
    return tuple(
        int(hex_color[i : i + HEX_CHUNK_SIZE], 16) / 255.0 for i in HEX_COMPONENTS
    )


def wrap_text_to_width(font: fitz.Font, text: str, max_width: float, font_size: float):
    """Greedy wrap by word using font metrics (line height uses LINE_HEIGHT_MULTIPLIER)."""
    words = text.split()
    if not words:
        return [text]
    lines = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if font.text_length(candidate, fontsize=font_size) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def resolve_font(style: Dict[str, Any]):
    font_family = style.get("font_family", "Arial")
    font_size = style.get("font_size") or DEFAULT_FONT_SIZE
    bold = style.get("bold", False)
    color_hex = style.get("color") or "#000000"

    font_info = FONT_MAP.get(font_family, FONT_MAP["Arial"])
    font_variant = "bold" if bold else "regular"
    fontname = font_info[font_variant]
    fontfile = None
    if font_info.get("path") is not None:
        fontfile = (
            font_info.get("bold_path") if bold and font_info.get("bold_path") else None
        ) or font_info.get("path")

    return font_family, font_size, bold, color_hex, fontname, fontfile


def compute_box(pos: Dict[str, Any], font_size: float):
    y_from_top = pos.get("y", DEFAULT_POS_COORD)
    box_height = pos.get("height", font_size * LINE_HEIGHT_MULTIPLIER)
    y_top = y_from_top
    y_bottom = y_from_top + box_height

    x_left = pos.get("x", DEFAULT_POS_COORD)
    x_right = x_left + pos.get("width", DEFAULT_BOX_WIDTH)
    return x_left, x_right, y_top, y_bottom, box_height


def apply_vertical_alignment(
    y_top: float,
    box_height: float,
    fontname: str,
    fontfile: str | None,
    font_size: float,
    align_y: str | None,
):
    if not align_y:
        return y_top, y_top + box_height
    ay = str(align_y).lower()
    factor = VALIGN_FACTORS.get(ay)
    if factor is None:
        print(f"Warning: Unknown vertical alignment '{ay}'")
        return y_top, y_top + box_height
    try:
        font = fitz.Font(fontname=fontname, fontfile=fontfile)
        text_height = (font.ascender - font.descender) * font_size
        extra = box_height - text_height
        y_top = y_top + max(0.0, extra * factor)
    except Exception:
        return y_top, y_top + box_height
    return y_top, y_top + box_height


def wrap_or_truncate(
    content: str,
    fontname: str,
    fontfile: str | None,
    font_size: float,
    box_width: float,
    box_height: float,
    max_len: int | None,
    truncate_mode: str,
    wrap_enabled: bool,
    warnings: list[str],
):
    wrap_failed = False
    if wrap_enabled:
        try:
            font = fitz.Font(fontname=fontname, fontfile=fontfile)
            line_height = font_size * LINE_HEIGHT_MULTIPLIER
            lines = wrap_text_to_width(font, content, box_width, font_size)
            if line_height * len(lines) <= box_height:
                content = "\n".join(lines)
            else:
                wrap_failed = True
                warnings.append(
                    f"Text too large for box; will truncate if needed: '{content}'"
                )
        except Exception:
            pass

    if max_len and len(content) > max_len:
        content = (
            content[: max_len - ELLIPSIS_LEN] + "..."
            if truncate_mode == "ellipsis"
            else content[:max_len]
        )
        if wrap_enabled and wrap_failed:
            try:
                font = fitz.Font(fontname=fontname, fontfile=fontfile)
                line_height = font_size * LINE_HEIGHT_MULTIPLIER
                lines = wrap_text_to_width(font, content, box_width, font_size)
                if line_height * len(lines) <= box_height:
                    content = "\n".join(lines)
            except Exception:
                pass
    return content


def resolve_alignment(style: Dict[str, Any], lang: str):
    align_obj = style.get("align") or {}
    align_x = align_obj.get("x") or ("right" if lang == "ar" else "left")
    align_y = align_obj.get("y")
    align_str = align_x.lower()
    align = ALIGN_MAP.get(align_str, fitz.TEXT_ALIGN_LEFT)
    return align, align_y


def warn_bounds(
    x_left: float,
    x_right: float,
    y_top: float,
    y_bottom: float,
    box_width: float,
    box_height: float,
    page_width: float,
    page_height: float,
    warnings: list[str],
    strict: bool,
):
    start_len = len(warnings)
    if x_left < 0 or x_left > page_width:
        warnings.append(f"x out of bounds: {x_left} (page width {page_width})")
    if x_right < 0 or x_right > page_width:
        warnings.append(f"x_right out of bounds: {x_right} (page width {page_width})")
    if y_top < 0 or y_top > page_height:
        warnings.append(f"y out of bounds: {y_top} (page height {page_height})")
    if y_bottom < 0 or y_bottom > page_height:
        warnings.append(f"y_bottom out of bounds: {y_bottom} (page height {page_height})")
    if box_width <= 0:
        warnings.append(f"width invalid: {box_width}")
    if box_height <= 0:
        warnings.append(f"height invalid: {box_height}")
    if strict and len(warnings) > start_len:
        raise ValueError("; ".join(warnings))


def insert_text(
    page: fitz.Page,
    rect: fitz.Rect,
    content: str,
    font_size: float,
    fontname: str,
    fontfile: str | None,
    color_hex: str,
    align: int,
    warnings: list[str],
    strict: bool,
):
    try:
        chars_rendered = page.insert_textbox(
            rect,
            content,
            fontsize=font_size,
            fontname=fontname,
            fontfile=fontfile,
            color=hex_to_rgb(color_hex),
            align=align,
            overlay=True,
        )
        if chars_rendered < 0:
            warnings.append(
                f"Text may have been clipped or not rendered fully: '{content}'"
            )
    except Exception as e:
        warnings.append(f"insert_textbox error: {e}")
        if strict:
            raise
